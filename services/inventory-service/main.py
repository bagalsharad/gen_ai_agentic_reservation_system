"""
Inventory Service — manages room availability counts.

Endpoints:
  GET  /availability        → available rooms + rates for date range
  PATCH /inventory          → update room count delta (PMS sync) [requires auth]
  GET  /health/live         → liveness probe
  GET  /health/ready        → readiness probe (checks DB + Redis)
  GET  /metrics             → Prometheus metrics
"""
import os
from contextlib import asynccontextmanager
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional
from uuid import UUID

import redis.asyncio as aioredis
from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware
from prometheus_fastapi_instrumentator import Instrumentator
from pydantic import BaseModel, Field
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from sqlalchemy import Column, Date, Integer, Numeric, String, text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from starlette.middleware.base import BaseHTTPMiddleware

import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from shared.logging.config import RequestLoggingMiddleware, configure_logging, get_logger
from shared.metrics.prometheus import AVAILABILITY_DURATION, CACHE_HIT_RATIO
from shared.security.auth import require_auth

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

SERVICE_NAME = "inventory-service"
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/reservations",
)
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")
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


class InventoryRecord(Base):
    __tablename__ = "inventory"

    id = Column(Integer, primary_key=True, autoincrement=True)
    property_id = Column(PGUUID(as_uuid=True), nullable=False, index=True)
    room_type = Column(String(50), nullable=False)
    date = Column(Date, nullable=False, index=True)
    total_rooms = Column(Integer, default=0)
    available_rooms = Column(Integer, default=0)
    held_rooms = Column(Integer, default=0)
    occupied_rooms = Column(Integer, default=0)


class RateRecord(Base):
    __tablename__ = "rate_rules"

    id = Column(Integer, primary_key=True, autoincrement=True)
    property_id = Column(PGUUID(as_uuid=True), nullable=False)
    room_type = Column(String(50), nullable=False)
    rate_plan_id = Column(PGUUID(as_uuid=True), nullable=False)
    rate_plan_name = Column(String(100))
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    rate_per_night = Column(Numeric(10, 2), nullable=False)
    channel = Column(String(50), default="direct")


redis_client: aioredis.Redis | None = None
_cache_hits = 0
_cache_total = 0


@asynccontextmanager
async def lifespan(app: FastAPI):
    global redis_client
    # Tables are managed by Alembic; skip create_all in production.
    # Kept here only as a dev convenience when running without migrations.
    if os.getenv("AUTO_MIGRATE", "false").lower() == "true":
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    redis_client = await aioredis.from_url(REDIS_URL, decode_responses=True)
    log.info("startup_complete", redis_url=REDIS_URL)
    yield
    await redis_client.aclose()
    await engine.dispose()
    log.info("shutdown_complete")


# ---------------------------------------------------------------------------
# Rate limiter
# ---------------------------------------------------------------------------

limiter = Limiter(key_func=get_remote_address)

# ---------------------------------------------------------------------------
# App + Middleware
# ---------------------------------------------------------------------------

app = FastAPI(title="Inventory Service", version="2.0.0", lifespan=lifespan)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "PATCH", "OPTIONS"],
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


class AvailabilitySlotResponse(BaseModel):
    property_id: str
    room_type: str
    check_in: str
    check_out: str
    rooms_available: int
    rate_per_night: float
    total_rate: float
    rate_plan_id: str
    rate_plan_name: str
    nights: int


class InventoryUpdateRequest(BaseModel):
    property_id: UUID
    room_type: str
    date: date
    delta: int = Field(..., ge=-100, le=100)


class InventoryUpdateResponse(BaseModel):
    property_id: str
    room_type: str
    date: str
    available_rooms: int
    message: str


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
        if redis_client:
            await redis_client.ping()
        else:
            errors.append("redis: not initialized")
    except Exception as exc:
        errors.append(f"redis: {exc}")

    if errors:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"status": "degraded", "errors": errors},
        )
    return {"status": "ready", "service": SERVICE_NAME}


# Legacy probe path (keep for backward compat with older k8s manifests)
@app.get("/health", tags=["health"])
async def health_legacy():
    return {"status": "ok", "service": SERVICE_NAME}


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@app.get("/availability", response_model=list[AvailabilitySlotResponse])
@limiter.limit("120/minute")
async def check_availability(
    request: Request,
    property_id: UUID = Query(...),
    check_in: date = Query(...),
    check_out: date = Query(...),
    adults: int = Query(default=1, ge=1, le=8),
    children: int = Query(default=0, ge=0, le=6),
    room_type: Optional[str] = Query(default=None),
    channel: str = Query(default="direct"),
):
    global _cache_hits, _cache_total

    if check_out <= check_in:
        raise HTTPException(status_code=400, detail="check_out must be after check_in")

    nights = (check_out - check_in).days
    results: list[AvailabilitySlotResponse] = []

    with AVAILABILITY_DURATION.time():
        async with AsyncSessionLocal() as session:
            current = check_in
            availability_by_type: dict[str, list[int]] = {}

            while current < check_out:
                cache_key = f"avail:{property_id}:{current.isoformat()}"
                _cache_total += 1

                cached = await redis_client.hgetall(cache_key) if redis_client else {}

                if cached:
                    _cache_hits += 1
                    for rt, count in cached.items():
                        if room_type and rt != room_type:
                            continue
                        availability_by_type.setdefault(rt, []).append(int(count))
                else:
                    if room_type:
                        query = text("""
                            SELECT room_type, available_rooms
                            FROM inventory
                            WHERE property_id = :pid AND date = :dt
                            AND room_type = :rt
                        """)
                        params = {"pid": str(property_id), "dt": current, "rt": room_type}
                    else:
                        query = text("""
                            SELECT room_type, available_rooms
                            FROM inventory
                            WHERE property_id = :pid AND date = :dt
                        """)
                        params = {"pid": str(property_id), "dt": current}

                    rows = await session.execute(query, params)
                    for row in rows:
                        availability_by_type.setdefault(row.room_type, []).append(row.available_rooms)
                        if redis_client:
                            await redis_client.hset(cache_key, row.room_type, row.available_rooms)
                            await redis_client.expire(cache_key, 30)

                current += timedelta(days=1)

            # Update cache hit ratio metric
            if _cache_total > 0:
                CACHE_HIT_RATIO.set(_cache_hits / _cache_total)

            for rt, counts in availability_by_type.items():
                min_available = min(counts) if counts else 0
                if min_available <= 0:
                    continue

                rate_query = text("""
                    SELECT rate_per_night, rate_plan_id, rate_plan_name
                    FROM rate_rules
                    WHERE property_id = :pid
                      AND room_type = :rt
                      AND start_date <= :check_in
                      AND end_date >= :check_out
                      AND (channel = :channel OR channel = 'direct')
                    ORDER BY rate_per_night ASC
                    LIMIT 1
                """)
                rate_row = (await session.execute(
                    rate_query,
                    {
                        "pid": str(property_id),
                        "rt": rt,
                        "check_in": check_in,
                        "check_out": check_out,
                        "channel": channel,
                    },
                )).fetchone()

                if not rate_row:
                    continue

                rate_per_night = float(rate_row.rate_per_night)
                results.append(AvailabilitySlotResponse(
                    property_id=str(property_id),
                    room_type=rt,
                    check_in=check_in.isoformat(),
                    check_out=check_out.isoformat(),
                    rooms_available=min_available,
                    rate_per_night=rate_per_night,
                    total_rate=round(rate_per_night * nights, 2),
                    rate_plan_id=str(rate_row.rate_plan_id),
                    rate_plan_name=rate_row.rate_plan_name or "Standard Rate",
                    nights=nights,
                ))

    return results


@app.patch("/inventory", response_model=InventoryUpdateResponse)
@limiter.limit("60/minute")
async def update_inventory(
    request: Request,
    req: InventoryUpdateRequest,
    _auth: dict = Depends(require_auth),
):
    async with AsyncSessionLocal() as session:
        query = text("""
            UPDATE inventory
            SET available_rooms = GREATEST(0, available_rooms + :delta),
                occupied_rooms = CASE
                    WHEN :delta < 0 THEN LEAST(total_rooms, occupied_rooms + ABS(:delta))
                    ELSE GREATEST(0, occupied_rooms - :delta)
                END
            WHERE property_id = :pid
              AND room_type = :rt
              AND date = :dt
            RETURNING available_rooms
        """)
        result = await session.execute(
            query,
            {
                "delta": req.delta,
                "pid": str(req.property_id),
                "rt": req.room_type,
                "dt": req.date,
            },
        )
        await session.commit()
        row = result.fetchone()

        if not row:
            raise HTTPException(status_code=404, detail="Inventory record not found")

        if redis_client:
            cache_key = f"avail:{req.property_id}:{req.date.isoformat()}"
            await redis_client.hdel(cache_key, req.room_type)

        log.info(
            "inventory_updated",
            property_id=str(req.property_id),
            room_type=req.room_type,
            delta=req.delta,
            available_rooms=row.available_rooms,
        )

        return InventoryUpdateResponse(
            property_id=str(req.property_id),
            room_type=req.room_type,
            date=req.date.isoformat(),
            available_rooms=row.available_rooms,
            message=f"Inventory updated by {req.delta}",
        )
