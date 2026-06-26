"""
Guest Service — guest profile and loyalty management.

Endpoints:
  POST   /guests                       → create guest profile          [requires auth]
  GET    /guests/{id}                  → fetch by UUID
  GET    /guests?email=...             → search by email
  PATCH  /guests/{id}                  → update profile fields          [requires auth]
  PATCH  /guests/{id}/loyalty          → add loyalty points             [requires auth]
  GET    /health/live                  → liveness probe
  GET    /health/ready                 → readiness probe
  GET    /health                       → legacy health check
  GET    /metrics                      → Prometheus metrics
"""
import html
import os
import re
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Optional
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware
from prometheus_fastapi_instrumentator import Instrumentator
from pydantic import BaseModel, Field, field_validator
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from sqlalchemy import Column, DateTime, Integer, String, text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from starlette.middleware.base import BaseHTTPMiddleware

import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from shared.logging.config import RequestLoggingMiddleware, configure_logging, get_logger
from shared.security.auth import require_auth

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

SERVICE_NAME = "guest-service"
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/guests",
)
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


class GuestRow(Base):
    __tablename__ = "guests"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    email = Column(String(255), unique=True, nullable=False, index=True)
    first_name = Column(String(200), nullable=False)
    last_name = Column(String(200), nullable=False)
    phone = Column(String(50), nullable=True)
    nationality = Column(String(100), nullable=True)
    preferences = Column(String, default="{}")
    loyalty_tier = Column(String(30), default="member")
    loyalty_points = Column(Integer, default=0)
    total_stays = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if os.getenv("AUTO_MIGRATE", "false").lower() == "true":
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    log.info("startup_complete")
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

app = FastAPI(title="Guest Service", version="2.0.0", lifespan=lifespan)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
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

_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _sanitize(value: str, max_len: int = 200) -> str:
    """Strip HTML tags and unescape entities, cap at max_len chars."""
    return html.unescape(_HTML_TAG_RE.sub("", value))[:max_len]


def _calculate_loyalty_tier(points: int) -> str:
    """Recalculate loyalty tier based on total lifetime points."""
    if points >= 200000:
        return "ambassador"
    elif points >= 100000:
        return "titanium"
    elif points >= 50000:
        return "platinum"
    elif points >= 25000:
        return "gold"
    elif points >= 10000:
        return "silver"
    else:
        return "member"


class CreateGuestRequest(BaseModel):
    email: str
    first_name: str
    last_name: str
    phone: Optional[str] = None
    nationality: Optional[str] = None
    preferences: dict = {}

    @field_validator("first_name", "last_name", mode="before")
    @classmethod
    def sanitize_name(cls, v: str) -> str:
        return _sanitize(v, max_len=200)

    @field_validator("email", mode="before")
    @classmethod
    def sanitize_email(cls, v: str) -> str:
        return _sanitize(v, max_len=255)


class UpdateGuestRequest(BaseModel):
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    phone: Optional[str] = None
    nationality: Optional[str] = None
    preferences: Optional[dict] = None

    @field_validator("first_name", "last_name", mode="before")
    @classmethod
    def sanitize_name(cls, v: Optional[str]) -> Optional[str]:
        return _sanitize(v, max_len=200) if v else v


class LoyaltyUpdateRequest(BaseModel):
    points_delta: int = Field(..., ge=-100000, le=100000, description="Points to add (positive) or subtract (negative)")
    add_stay: bool = Field(default=False, description="Increment total_stays if true")


class GuestResponse(BaseModel):
    id: str
    email: str
    first_name: str
    last_name: str
    phone: Optional[str]
    nationality: Optional[str]
    preferences: dict
    loyalty_tier: str
    loyalty_points: int
    total_stays: int
    created_at: str
    updated_at: str


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

import json as _json


def _row_to_response(row: GuestRow) -> GuestResponse:
    try:
        prefs = _json.loads(row.preferences) if row.preferences else {}
    except Exception:
        prefs = {}
    return GuestResponse(
        id=str(row.id),
        email=row.email,
        first_name=row.first_name,
        last_name=row.last_name,
        phone=row.phone,
        nationality=row.nationality,
        preferences=prefs,
        loyalty_tier=row.loyalty_tier or "member",
        loyalty_points=row.loyalty_points or 0,
        total_stays=row.total_stays or 0,
        created_at=row.created_at.isoformat() if row.created_at else "",
        updated_at=row.updated_at.isoformat() if row.updated_at else "",
    )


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


@app.post("/guests", response_model=GuestResponse, status_code=201)
@limiter.limit("30/minute")
async def create_guest(
    request: Request,
    req: CreateGuestRequest,
    _auth: dict = Depends(require_auth),
):
    guest_id = uuid4()
    now = datetime.utcnow()

    async with AsyncSessionLocal() as session:
        # Check for duplicate email
        existing = await session.execute(
            text("SELECT id FROM guests WHERE email = :email"),
            {"email": req.email},
        )
        if existing.fetchone():
            raise HTTPException(status_code=409, detail="Guest with this email already exists")

        row = GuestRow(
            id=guest_id,
            email=req.email,
            first_name=req.first_name,
            last_name=req.last_name,
            phone=req.phone,
            nationality=req.nationality,
            preferences=_json.dumps(req.preferences),
            loyalty_tier="member",
            loyalty_points=0,
            total_stays=0,
            created_at=now,
            updated_at=now,
        )
        session.add(row)
        await session.commit()
        await session.refresh(row)

    log.info(
        "guest_created",
        guest_id=str(guest_id),
        email=req.email,
    )
    return _row_to_response(row)


@app.get("/guests/{guest_id}", response_model=GuestResponse)
async def get_guest(guest_id: UUID):
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("SELECT * FROM guests WHERE id = :id"),
            {"id": str(guest_id)},
        )
        row = result.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Guest not found")
        return _row_to_response(GuestRow(**dict(row._mapping)))


@app.get("/guests", response_model=list[GuestResponse])
async def search_guests(
    email: Optional[str] = Query(default=None),
):
    if not email:
        raise HTTPException(status_code=400, detail="Provide email query parameter")

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("SELECT * FROM guests WHERE email = :email"),
            {"email": email},
        )
        rows = result.fetchall()
        return [_row_to_response(GuestRow(**dict(r._mapping))) for r in rows]


@app.patch("/guests/{guest_id}", response_model=GuestResponse)
@limiter.limit("30/minute")
async def update_guest(
    request: Request,
    guest_id: UUID,
    req: UpdateGuestRequest,
    _auth: dict = Depends(require_auth),
):
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("SELECT * FROM guests WHERE id = :id FOR UPDATE"),
            {"id": str(guest_id)},
        )
        row = result.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Guest not found")

        updates: dict = {"updated_at": datetime.utcnow()}
        if req.first_name is not None:
            updates["first_name"] = req.first_name
        if req.last_name is not None:
            updates["last_name"] = req.last_name
        if req.phone is not None:
            updates["phone"] = req.phone
        if req.nationality is not None:
            updates["nationality"] = req.nationality
        if req.preferences is not None:
            updates["preferences"] = _json.dumps(req.preferences)

        set_clause = ", ".join(f"{k} = :{k}" for k in updates)
        await session.execute(
            text(f"UPDATE guests SET {set_clause} WHERE id = :id"),
            {**updates, "id": str(guest_id)},
        )
        await session.commit()

        refreshed = (await session.execute(
            text("SELECT * FROM guests WHERE id = :id"),
            {"id": str(guest_id)},
        )).fetchone()

        log.info("guest_updated", guest_id=str(guest_id), fields=list(updates.keys()))
        return _row_to_response(GuestRow(**dict(refreshed._mapping)))


@app.patch("/guests/{guest_id}/loyalty", response_model=GuestResponse)
async def update_loyalty(
    guest_id: UUID,
    req: LoyaltyUpdateRequest,
    _auth: dict = Depends(require_auth),
):
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("SELECT * FROM guests WHERE id = :id FOR UPDATE"),
            {"id": str(guest_id)},
        )
        row = result.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Guest not found")

        new_points = max(0, (row.loyalty_points or 0) + req.points_delta)
        new_stays = (row.total_stays or 0) + (1 if req.add_stay else 0)
        new_tier = _calculate_loyalty_tier(new_points)
        now = datetime.utcnow()

        await session.execute(
            text(
                "UPDATE guests SET loyalty_points = :pts, loyalty_tier = :tier, "
                "total_stays = :stays, updated_at = :now WHERE id = :id"
            ),
            {
                "pts": new_points,
                "tier": new_tier,
                "stays": new_stays,
                "now": now,
                "id": str(guest_id),
            },
        )
        await session.commit()

        refreshed = (await session.execute(
            text("SELECT * FROM guests WHERE id = :id"),
            {"id": str(guest_id)},
        )).fetchone()

        log.info(
            "loyalty_updated",
            guest_id=str(guest_id),
            points_delta=req.points_delta,
            new_points=new_points,
            new_tier=new_tier,
            add_stay=req.add_stay,
        )
        return _row_to_response(GuestRow(**dict(refreshed._mapping)))

# Run with: uvicorn main:app --host 0.0.0.0 --port 8004
