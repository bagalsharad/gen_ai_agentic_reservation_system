"""
Booking Service — ACID reservation management.

Endpoints:
  POST   /reservations              → create reservation          [requires auth]
  GET    /reservations/{id}         → fetch by ID
  GET    /reservations?confirmation_number=...
  PATCH  /reservations/{id}         → modify reservation          [requires auth]
  DELETE /reservations/{id}         → cancel reservation          [requires auth]
  GET    /health/live               → liveness probe
  GET    /health/ready              → readiness probe
  GET    /metrics                   → Prometheus metrics
"""
import html
import os
import random
import string
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Optional
from uuid import UUID, uuid4

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware
from prometheus_fastapi_instrumentator import Instrumentator
from pydantic import BaseModel, Field, field_validator
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from sqlalchemy import Column, DateTime, Integer, Numeric, String, text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from starlette.middleware.base import BaseHTTPMiddleware
from tenacity import retry, stop_after_attempt, wait_exponential

import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from shared.logging.config import RequestLoggingMiddleware, configure_logging, get_logger
from shared.metrics.prometheus import RESERVATION_CANCELLED, RESERVATION_CREATED
from shared.security.auth import require_auth

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

SERVICE_NAME = "booking-service"
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/reservations",
)
INVENTORY_SERVICE_URL = os.getenv("INVENTORY_SERVICE_URL", "http://localhost:8001")
ALLOWED_ORIGINS = os.getenv("ALLOWED_ORIGINS", "http://localhost:3000").split(",")

configure_logging(SERVICE_NAME, LOG_LEVEL)
log = get_logger(__name__)

# ---------------------------------------------------------------------------
# DB setup
# ---------------------------------------------------------------------------

engine = create_async_engine(
    DATABASE_URL,
    echo=False,
    pool_size=int(os.getenv("DB_POOL_SIZE", "20")),
    max_overflow=int(os.getenv("DB_MAX_OVERFLOW", "40")),
    pool_timeout=int(os.getenv("DB_POOL_TIMEOUT", "30")),
    pool_recycle=int(os.getenv("DB_POOL_RECYCLE", "1800")),
)
AsyncSessionLocal = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class ReservationRow(Base):
    __tablename__ = "reservations"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    confirmation_number = Column(String(30), unique=True, nullable=False, index=True)
    property_id = Column(PGUUID(as_uuid=True), nullable=False, index=True)
    room_id = Column(PGUUID(as_uuid=True), nullable=True)
    room_type = Column(String(50), nullable=False)
    rate_plan_id = Column(PGUUID(as_uuid=True), nullable=False)
    guest_id = Column(PGUUID(as_uuid=True), nullable=False, index=True)
    check_in = Column(String(10), nullable=False)
    check_out = Column(String(10), nullable=False)
    adults = Column(Integer, default=1)
    children = Column(Integer, default=0)
    status = Column(String(20), default="confirmed")
    channel = Column(String(30), default="direct")
    rate_per_night = Column(Numeric(10, 2), nullable=False)
    total_amount = Column(Numeric(10, 2), nullable=False)
    currency_code = Column(String(3), default="USD")
    special_requests = Column(String(500), default="")
    hold_id = Column(String(100), nullable=True)
    external_id = Column(String(100), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if os.getenv("AUTO_MIGRATE", "false").lower() == "true":
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    log.info("startup_complete", inventory_url=INVENTORY_SERVICE_URL)
    yield
    await engine.dispose()
    log.info("shutdown_complete")


# ---------------------------------------------------------------------------
# Rate limiter
# ---------------------------------------------------------------------------

limiter = Limiter(key_func=get_remote_address)

# ---------------------------------------------------------------------------
# App + Middleware
# ---------------------------------------------------------------------------

app = FastAPI(title="Booking Service", version="2.0.0", lifespan=lifespan)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)
app.add_middleware(RequestLoggingMiddleware)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        response.headers["Content-Security-Policy"] = "default-src 'none'"
        return response


app.add_middleware(SecurityHeadersMiddleware)

Instrumentator().instrument(app).expose(app)

# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------

_HTML_TAG_RE = __import__("re").compile(r"<[^>]+>")


def _sanitize(value: str) -> str:
    """Strip HTML tags and unescape entities, cap at 500 chars."""
    return html.unescape(_HTML_TAG_RE.sub("", value))[:500]


class CreateReservationRequest(BaseModel):
    property_id: UUID
    room_type: str
    rate_plan_id: UUID
    guest_id: UUID
    check_in: date
    check_out: date
    adults: int = Field(default=1, ge=1, le=8)
    children: int = Field(default=0, ge=0, le=6)
    channel: str = "direct"
    special_requests: str = ""
    hold_id: str
    rate_per_night: Optional[float] = None

    @field_validator("special_requests", mode="before")
    @classmethod
    def sanitize_special_requests(cls, v: str) -> str:
        return _sanitize(v) if v else ""


class ModifyReservationRequest(BaseModel):
    check_in: Optional[date] = None
    check_out: Optional[date] = None
    adults: Optional[int] = Field(default=None, ge=1, le=8)
    children: Optional[int] = Field(default=None, ge=0, le=6)
    special_requests: Optional[str] = None

    @field_validator("special_requests", mode="before")
    @classmethod
    def sanitize_special_requests(cls, v: Optional[str]) -> Optional[str]:
        return _sanitize(v) if v else v


class CancelReservationRequest(BaseModel):
    reason: Optional[str] = None
    cancelled_by: str = "guest"


class ReservationResponse(BaseModel):
    id: str
    confirmation_number: str
    property_id: str
    room_type: str
    rate_plan_id: str
    guest_id: str
    check_in: str
    check_out: str
    adults: int
    children: int
    status: str
    channel: str
    rate_per_night: float
    total_amount: float
    currency_code: str
    special_requests: str
    created_at: str


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _generate_confirmation_number(check_in: date) -> str:
    suffix = "".join(random.choices(string.ascii_uppercase + string.digits, k=4))
    return f"MRS-{check_in.strftime('%Y%m%d')}-{suffix}"


def _row_to_response(row: ReservationRow) -> ReservationResponse:
    return ReservationResponse(
        id=str(row.id),
        confirmation_number=row.confirmation_number,
        property_id=str(row.property_id),
        room_type=row.room_type,
        rate_plan_id=str(row.rate_plan_id),
        guest_id=str(row.guest_id),
        check_in=row.check_in,
        check_out=row.check_out,
        adults=row.adults,
        children=row.children,
        status=row.status,
        channel=row.channel,
        rate_per_night=float(row.rate_per_night),
        total_amount=float(row.total_amount),
        currency_code=row.currency_code,
        special_requests=row.special_requests or "",
        created_at=row.created_at.isoformat() if row.created_at else "",
    )


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=0.5, min=0.5, max=4), reraise=True)
async def _release_hold(hold_id: str) -> None:
    """Release inventory hold; retries 3× on transient failures."""
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            await client.post(
                f"{INVENTORY_SERVICE_URL}/holds/release",
                json={"hold_id": hold_id},
            )
    except Exception as exc:
        log.warning("hold_release_failed", hold_id=hold_id, error=str(exc))
        raise


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=0.5, min=0.5, max=4), reraise=False)
async def _restore_inventory_night(
    client: httpx.AsyncClient, property_id: str, room_type: str, night: date
) -> None:
    await client.patch(
        f"{INVENTORY_SERVICE_URL}/inventory",
        json={
            "property_id": property_id,
            "room_type": room_type,
            "date": night.isoformat(),
            "delta": 1,
        },
    )


async def _restore_inventory(property_id: str, room_type: str, check_in: date, check_out: date) -> None:
    async with httpx.AsyncClient(timeout=10.0) as client:
        current = check_in
        while current < check_out:
            try:
                await _restore_inventory_night(client, property_id, room_type, current)
            except Exception as exc:
                log.error(
                    "inventory_restore_failed",
                    property_id=property_id,
                    room_type=room_type,
                    date=current.isoformat(),
                    error=str(exc),
                )
            current += timedelta(days=1)


# ---------------------------------------------------------------------------
# Health endpoints
# ---------------------------------------------------------------------------


@app.get("/health/live", tags=["health"])
async def liveness():
    return {"status": "ok", "service": SERVICE_NAME}


@app.get("/health/ready", tags=["health"])
async def readiness():
    errors: list[str] = []

    try:
        async with AsyncSessionLocal() as session:
            await session.execute(text("SELECT 1"))
    except Exception as exc:
        errors.append(f"db: {exc}")

    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            resp = await client.get(f"{INVENTORY_SERVICE_URL}/health/live")
            if resp.status_code >= 500:
                errors.append(f"inventory-service: HTTP {resp.status_code}")
    except Exception as exc:
        errors.append(f"inventory-service: {exc}")

    if errors:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"status": "degraded", "errors": errors},
        )
    return {"status": "ready", "service": SERVICE_NAME}


@app.get("/health", tags=["health"])
async def health_legacy():
    return {"status": "ok", "service": SERVICE_NAME}


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@app.post("/reservations", response_model=ReservationResponse, status_code=201)
@limiter.limit("20/minute")
async def create_reservation(
    request: Request,
    req: CreateReservationRequest,
    _auth: dict = Depends(require_auth),
):
    nights = (req.check_out - req.check_in).days
    if nights <= 0:
        raise HTTPException(status_code=400, detail="check_out must be after check_in")

    rate_per_night = req.rate_per_night
    if rate_per_night is None:
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.get(
                    f"{INVENTORY_SERVICE_URL}/availability",
                    params={
                        "property_id": str(req.property_id),
                        "check_in": req.check_in.isoformat(),
                        "check_out": req.check_out.isoformat(),
                        "room_type": req.room_type,
                        "channel": req.channel,
                    },
                )
                slots = resp.json()
                if slots:
                    rate_per_night = slots[0]["rate_per_night"]
                else:
                    raise HTTPException(status_code=409, detail="Room no longer available")
        except httpx.HTTPError as exc:
            log.error("inventory_fetch_failed", error=str(exc))
            raise HTTPException(status_code=503, detail="Inventory service unavailable")

    total_amount = round(float(rate_per_night) * nights, 2)
    confirmation_number = _generate_confirmation_number(req.check_in)
    reservation_id = uuid4()

    async with AsyncSessionLocal() as session:
        row = ReservationRow(
            id=reservation_id,
            confirmation_number=confirmation_number,
            property_id=req.property_id,
            room_type=req.room_type,
            rate_plan_id=req.rate_plan_id,
            guest_id=req.guest_id,
            check_in=req.check_in.isoformat(),
            check_out=req.check_out.isoformat(),
            adults=req.adults,
            children=req.children,
            status="confirmed",
            channel=req.channel,
            rate_per_night=Decimal(str(rate_per_night)),
            total_amount=Decimal(str(total_amount)),
            special_requests=req.special_requests,
            hold_id=req.hold_id,
        )
        session.add(row)
        await session.commit()
        await session.refresh(row)

    RESERVATION_CREATED.labels(room_type=req.room_type, channel=req.channel).inc()
    log.info(
        "reservation_created",
        reservation_id=str(reservation_id),
        confirmation_number=confirmation_number,
        room_type=req.room_type,
        nights=nights,
        total_amount=total_amount,
    )

    try:
        await _release_hold(req.hold_id)
    except Exception as exc:
        log.warning("hold_release_exhausted", hold_id=req.hold_id, error=str(exc))

    return _row_to_response(row)


@app.get("/reservations/{reservation_id}", response_model=ReservationResponse)
async def get_reservation(reservation_id: UUID):
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("SELECT * FROM reservations WHERE id = :id"),
            {"id": str(reservation_id)},
        )
        row = result.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Reservation not found")
        return _row_to_response(ReservationRow(**dict(row._mapping)))


@app.get("/reservations", response_model=list[ReservationResponse])
async def search_reservations(
    confirmation_number: Optional[str] = Query(default=None),
    guest_id: Optional[UUID] = Query(default=None),
):
    async with AsyncSessionLocal() as session:
        if confirmation_number:
            result = await session.execute(
                text("SELECT * FROM reservations WHERE confirmation_number = :cn"),
                {"cn": confirmation_number},
            )
        elif guest_id:
            result = await session.execute(
                text("SELECT * FROM reservations WHERE guest_id = :gid ORDER BY created_at DESC"),
                {"gid": str(guest_id)},
            )
        else:
            raise HTTPException(status_code=400, detail="Provide confirmation_number or guest_id")

        rows = result.fetchall()
        return [_row_to_response(ReservationRow(**dict(r._mapping))) for r in rows]


@app.patch("/reservations/{reservation_id}", response_model=ReservationResponse)
@limiter.limit("30/minute")
async def modify_reservation(
    request: Request,
    reservation_id: UUID,
    req: ModifyReservationRequest,
    _auth: dict = Depends(require_auth),
):
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("SELECT * FROM reservations WHERE id = :id FOR UPDATE"),
            {"id": str(reservation_id)},
        )
        row = result.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Reservation not found")
        if row.status == "cancelled":
            raise HTTPException(status_code=409, detail="Cannot modify a cancelled reservation")

        updates: dict = {"updated_at": datetime.utcnow()}
        if req.check_in:
            updates["check_in"] = req.check_in.isoformat()
        if req.check_out:
            updates["check_out"] = req.check_out.isoformat()
        if req.adults is not None:
            updates["adults"] = req.adults
        if req.children is not None:
            updates["children"] = req.children
        if req.special_requests is not None:
            updates["special_requests"] = req.special_requests

        set_clause = ", ".join(f"{k} = :{k}" for k in updates)
        await session.execute(
            text(f"UPDATE reservations SET {set_clause} WHERE id = :id"),
            {**updates, "id": str(reservation_id)},
        )
        await session.commit()

        refreshed = (await session.execute(
            text("SELECT * FROM reservations WHERE id = :id"),
            {"id": str(reservation_id)},
        )).fetchone()

        log.info("reservation_modified", reservation_id=str(reservation_id), fields=list(updates.keys()))
        return _row_to_response(ReservationRow(**dict(refreshed._mapping)))


@app.delete("/reservations/{reservation_id}", response_model=dict)
@limiter.limit("10/minute")
async def cancel_reservation(
    request: Request,
    reservation_id: UUID,
    req: CancelReservationRequest,
    _auth: dict = Depends(require_auth),
):
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("SELECT * FROM reservations WHERE id = :id FOR UPDATE"),
            {"id": str(reservation_id)},
        )
        row = result.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Reservation not found")
        if row.status == "cancelled":
            raise HTTPException(status_code=409, detail="Already cancelled")

        await session.execute(
            text("UPDATE reservations SET status = 'cancelled', updated_at = :now WHERE id = :id"),
            {"now": datetime.utcnow(), "id": str(reservation_id)},
        )
        await session.commit()

    RESERVATION_CANCELLED.labels(room_type=row.room_type).inc()
    log.info(
        "reservation_cancelled",
        reservation_id=str(reservation_id),
        confirmation_number=row.confirmation_number,
        reason=req.reason,
    )

    check_in = date.fromisoformat(row.check_in)
    check_out = date.fromisoformat(row.check_out)
    await _restore_inventory(str(row.property_id), row.room_type, check_in, check_out)

    return {
        "success": True,
        "reservation_id": str(reservation_id),
        "confirmation_number": row.confirmation_number,
        "status": "cancelled",
        "cancelled_by": req.cancelled_by,
        "reason": req.reason,
    }
