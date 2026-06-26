"""
Pricing Service — dynamic pricing and rate plan management.

Endpoints:
  GET    /rates                        → compute best rate for date range
  POST   /rate-plans                   → create a rate plan              [requires auth]
  GET    /rate-plans                   → list rate plans for property
  GET    /rate-plans/{rate_plan_id}    → get specific rate plan
  POST   /rate-overrides               → create a rate override          [requires auth]
  POST   /yield-optimization           → run simple yield optimization   [requires auth]
  GET    /health/live                  → liveness probe
  GET    /health/ready                 → readiness probe
  GET    /health                       → legacy health check
"""
import json
import os
from contextlib import asynccontextmanager
from datetime import datetime
from decimal import Decimal
from typing import Optional
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware
from prometheus_fastapi_instrumentator import Instrumentator
from pydantic import BaseModel, Field
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from sqlalchemy import Boolean, Column, DateTime, Integer, Numeric, String, text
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

SERVICE_NAME = "pricing-service"
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/reservations",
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


class RatePlanRow(Base):
    __tablename__ = "rate_plans"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    property_id = Column(PGUUID(as_uuid=True), nullable=False, index=True)
    code = Column(String(50), unique=True, nullable=False)
    name = Column(String(100), nullable=False)
    description = Column(String(500), default="")
    is_refundable = Column(Boolean, default=True)
    cancellation_hours = Column(Integer, default=24)
    min_stay = Column(Integer, default=1)
    max_stay = Column(Integer, nullable=True)
    channels = Column(String(500), default="[]")
    created_at = Column(DateTime, default=datetime.utcnow)


class RateOverrideRow(Base):
    __tablename__ = "rate_overrides"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    rate_plan_id = Column(PGUUID(as_uuid=True), nullable=False, index=True)
    property_id = Column(PGUUID(as_uuid=True), nullable=False, index=True)
    room_type = Column(String(50), nullable=False)
    start_date = Column(String(10), nullable=False)
    end_date = Column(String(10), nullable=False)
    base_rate = Column(Numeric(10, 2), nullable=False)
    channel_multipliers = Column(String(1000), default="{}")
    demand_factor = Column(Numeric(4, 3), default=Decimal("1.0"))
    min_rate = Column(Numeric(10, 2), nullable=False)
    max_rate = Column(Numeric(10, 2), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)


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

app = FastAPI(title="Pricing Service", version="2.0.0", lifespan=lifespan)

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
# Pydantic models
# ---------------------------------------------------------------------------

class CreateRatePlanRequest(BaseModel):
    property_id: UUID
    code: str
    name: str
    description: str = ""
    is_refundable: bool = True
    cancellation_hours: int = 24
    min_stay: int = 1
    max_stay: Optional[int] = None
    channels: list[str] = []


class RatePlanResponse(BaseModel):
    id: str
    property_id: str
    code: str
    name: str
    description: str
    is_refundable: bool
    cancellation_hours: int
    min_stay: int
    max_stay: Optional[int]
    channels: list[str]
    created_at: str


class CreateRateOverrideRequest(BaseModel):
    rate_plan_id: UUID
    property_id: UUID
    room_type: str
    start_date: str
    end_date: str
    base_rate: float = Field(gt=0)
    channel_multipliers: dict = {}
    demand_factor: float = Field(default=1.0, ge=0.1, le=5.0)
    min_rate: float = Field(gt=0)
    max_rate: float = Field(gt=0)


class RateOverrideResponse(BaseModel):
    id: str
    rate_plan_id: str
    property_id: str
    room_type: str
    start_date: str
    end_date: str
    base_rate: float
    channel_multipliers: dict
    demand_factor: float
    min_rate: float
    max_rate: float
    created_at: str


class RateResponse(BaseModel):
    rate_plan_id: str
    rate_plan_name: str
    room_type: str
    base_rate: float
    adjusted_rate: float
    discount_pct: float
    total_amount: float
    nights: int
    channel: str
    is_refundable: bool
    cancellation_hours: int


class YieldOptimizationRequest(BaseModel):
    property_id: UUID
    room_type: str
    check_in: str
    check_out: str
    current_occupancy_pct: float = Field(ge=0, le=100)


class YieldOptimizationResponse(BaseModel):
    property_id: str
    room_type: str
    check_in: str
    check_out: str
    current_occupancy_pct: float
    demand_factor: float
    base_rate: float
    suggested_rate: float
    optimization_reason: str


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

DEFAULT_RATES = {
    "standard": 199.00,
    "deluxe": 299.00,
    "suite": 499.00,
    "junior_suite": 699.00,
    "presidential": 1499.00,
}

LOYALTY_DISCOUNTS = {
    "silver": 0.02,
    "gold": 0.05,
    "platinum": 0.08,
    "titanium": 0.12,
    "ambassador": 0.15,
}

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _row_to_rate_plan(row: RatePlanRow) -> RatePlanResponse:
    channels = json.loads(row.channels) if row.channels else []
    return RatePlanResponse(
        id=str(row.id),
        property_id=str(row.property_id),
        code=row.code,
        name=row.name,
        description=row.description or "",
        is_refundable=row.is_refundable,
        cancellation_hours=row.cancellation_hours,
        min_stay=row.min_stay,
        max_stay=row.max_stay,
        channels=channels,
        created_at=row.created_at.isoformat() if row.created_at else "",
    )


def _row_to_rate_override(row: RateOverrideRow) -> RateOverrideResponse:
    channel_multipliers = json.loads(row.channel_multipliers) if row.channel_multipliers else {}
    return RateOverrideResponse(
        id=str(row.id),
        rate_plan_id=str(row.rate_plan_id),
        property_id=str(row.property_id),
        room_type=row.room_type,
        start_date=row.start_date,
        end_date=row.end_date,
        base_rate=float(row.base_rate),
        channel_multipliers=channel_multipliers,
        demand_factor=float(row.demand_factor),
        min_rate=float(row.min_rate),
        max_rate=float(row.max_rate),
        created_at=row.created_at.isoformat() if row.created_at else "",
    )


def _compute_nights(check_in: str, check_out: str) -> int:
    from datetime import date
    ci = date.fromisoformat(check_in)
    co = date.fromisoformat(check_out)
    return (co - ci).days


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


@app.get("/rates", response_model=RateResponse)
@limiter.limit("120/minute")
async def get_rates(
    request: Request,
    property_id: UUID = Query(...),
    room_type: str = Query(...),
    check_in: str = Query(...),
    check_out: str = Query(...),
    channel: str = Query(default="direct"),
    guest_tier: Optional[str] = Query(default=None),
):
    nights = _compute_nights(check_in, check_out)
    if nights <= 0:
        raise HTTPException(status_code=400, detail="check_out must be after check_in")

    async with AsyncSessionLocal() as session:
        # Look up rate overrides for this property/room_type that cover the date range
        result = await session.execute(
            text(
                """
                SELECT ro.*, rp.name AS rate_plan_name, rp.is_refundable, rp.cancellation_hours
                FROM rate_overrides ro
                JOIN rate_plans rp ON rp.id = ro.rate_plan_id
                WHERE ro.property_id = :property_id
                  AND ro.room_type = :room_type
                  AND ro.start_date <= :check_in
                  AND ro.end_date >= :check_out
                ORDER BY ro.created_at DESC
                LIMIT 1
                """
            ),
            {
                "property_id": str(property_id),
                "room_type": room_type,
                "check_in": check_in,
                "check_out": check_out,
            },
        )
        override = result.fetchone()

    if override:
        base_rate = float(override.base_rate)
        demand_factor = float(override.demand_factor)
        channel_multipliers = json.loads(override.channel_multipliers) if override.channel_multipliers else {}
        channel_mult = channel_multipliers.get(channel, 1.0)

        adjusted_rate = base_rate * demand_factor * channel_mult
        adjusted_rate = max(float(override.min_rate), min(adjusted_rate, float(override.max_rate)))

        rate_plan_id = str(override.rate_plan_id)
        rate_plan_name = override.rate_plan_name
        is_refundable = override.is_refundable
        cancellation_hours = override.cancellation_hours
    else:
        # Default rates when no override found
        base_rate = DEFAULT_RATES.get(room_type, 199.00)
        adjusted_rate = base_rate
        rate_plan_id = "default"
        rate_plan_name = "Standard Rate"
        is_refundable = True
        cancellation_hours = 24

    # Apply loyalty discount
    discount_pct = 0.0
    if guest_tier and guest_tier.lower() in LOYALTY_DISCOUNTS:
        discount_pct = LOYALTY_DISCOUNTS[guest_tier.lower()] * 100
        adjusted_rate = adjusted_rate * (1 - LOYALTY_DISCOUNTS[guest_tier.lower()])

    adjusted_rate = round(adjusted_rate, 2)
    total_amount = round(adjusted_rate * nights, 2)

    log.info(
        "rates_computed",
        property_id=str(property_id),
        room_type=room_type,
        check_in=check_in,
        check_out=check_out,
        nights=nights,
        base_rate=base_rate,
        adjusted_rate=adjusted_rate,
        discount_pct=discount_pct,
    )

    return RateResponse(
        rate_plan_id=rate_plan_id,
        rate_plan_name=rate_plan_name,
        room_type=room_type,
        base_rate=base_rate,
        adjusted_rate=adjusted_rate,
        discount_pct=discount_pct,
        total_amount=total_amount,
        nights=nights,
        channel=channel,
        is_refundable=is_refundable,
        cancellation_hours=cancellation_hours,
    )


@app.post("/rate-plans", response_model=RatePlanResponse, status_code=201)
@limiter.limit("30/minute")
async def create_rate_plan(
    request: Request,
    req: CreateRatePlanRequest,
    _auth: dict = Depends(require_auth),
):
    plan_id = uuid4()
    async with AsyncSessionLocal() as session:
        row = RatePlanRow(
            id=plan_id,
            property_id=req.property_id,
            code=req.code,
            name=req.name,
            description=req.description,
            is_refundable=req.is_refundable,
            cancellation_hours=req.cancellation_hours,
            min_stay=req.min_stay,
            max_stay=req.max_stay,
            channels=json.dumps(req.channels),
        )
        session.add(row)
        try:
            await session.commit()
            await session.refresh(row)
        except Exception as exc:
            await session.rollback()
            if "unique" in str(exc).lower():
                raise HTTPException(status_code=409, detail=f"Rate plan code '{req.code}' already exists")
            raise HTTPException(status_code=500, detail="Failed to create rate plan")

    log.info("rate_plan_created", plan_id=str(plan_id), code=req.code, property_id=str(req.property_id))
    return _row_to_rate_plan(row)


@app.get("/rate-plans", response_model=list[RatePlanResponse])
async def list_rate_plans(property_id: UUID = Query(...)):
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("SELECT * FROM rate_plans WHERE property_id = :property_id ORDER BY created_at DESC"),
            {"property_id": str(property_id)},
        )
        rows = result.fetchall()
        return [_row_to_rate_plan(RatePlanRow(**dict(r._mapping))) for r in rows]


@app.get("/rate-plans/{rate_plan_id}", response_model=RatePlanResponse)
async def get_rate_plan(rate_plan_id: UUID):
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("SELECT * FROM rate_plans WHERE id = :id"),
            {"id": str(rate_plan_id)},
        )
        row = result.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Rate plan not found")
        return _row_to_rate_plan(RatePlanRow(**dict(row._mapping)))


@app.post("/rate-overrides", response_model=RateOverrideResponse, status_code=201)
async def create_rate_override(
    request: Request,
    req: CreateRateOverrideRequest,
    _auth: dict = Depends(require_auth),
):
    if req.min_rate > req.max_rate:
        raise HTTPException(status_code=400, detail="min_rate must not exceed max_rate")

    override_id = uuid4()
    async with AsyncSessionLocal() as session:
        row = RateOverrideRow(
            id=override_id,
            rate_plan_id=req.rate_plan_id,
            property_id=req.property_id,
            room_type=req.room_type,
            start_date=req.start_date,
            end_date=req.end_date,
            base_rate=Decimal(str(req.base_rate)),
            channel_multipliers=json.dumps(req.channel_multipliers),
            demand_factor=Decimal(str(req.demand_factor)),
            min_rate=Decimal(str(req.min_rate)),
            max_rate=Decimal(str(req.max_rate)),
        )
        session.add(row)
        await session.commit()
        await session.refresh(row)

    log.info(
        "rate_override_created",
        override_id=str(override_id),
        property_id=str(req.property_id),
        room_type=req.room_type,
        start_date=req.start_date,
        end_date=req.end_date,
    )
    return _row_to_rate_override(row)


@app.post("/yield-optimization", response_model=YieldOptimizationResponse)
@limiter.limit("10/minute")
async def yield_optimization(
    request: Request,
    req: YieldOptimizationRequest,
    _auth: dict = Depends(require_auth),
):
    occupancy = req.current_occupancy_pct

    if occupancy > 85:
        demand_factor = 1.25
        reason = f"High demand: {occupancy:.1f}% occupancy → price increase of 25%"
    elif occupancy > 70:
        demand_factor = 1.10
        reason = f"Moderate-high demand: {occupancy:.1f}% occupancy → price increase of 10%"
    elif occupancy < 40:
        demand_factor = 0.90
        reason = f"Low demand: {occupancy:.1f}% occupancy → price decrease of 10%"
    else:
        demand_factor = 1.0
        reason = f"Normal demand: {occupancy:.1f}% occupancy → no price adjustment"

    base_rate = DEFAULT_RATES.get(req.room_type, 199.00)
    suggested_rate = round(base_rate * demand_factor, 2)

    log.info(
        "yield_optimization_run",
        property_id=str(req.property_id),
        room_type=req.room_type,
        occupancy=occupancy,
        demand_factor=demand_factor,
        suggested_rate=suggested_rate,
    )

    return YieldOptimizationResponse(
        property_id=str(req.property_id),
        room_type=req.room_type,
        check_in=req.check_in,
        check_out=req.check_out,
        current_occupancy_pct=occupancy,
        demand_factor=demand_factor,
        base_rate=base_rate,
        suggested_rate=suggested_rate,
        optimization_reason=reason,
    )
