"""
Channel Service — OTA/GDS channel distribution management.

Endpoints:
  GET    /channels                     → list active channel configs for property
  POST   /channels                     → create channel mapping          [requires auth]
  PATCH  /channels/{channel_id}        → update channel config           [requires auth]
  POST   /channels/sync                → trigger channel sync (simulated)[requires auth]
  GET    /channels/sync-log            → get sync history
  GET    /health/live                  → liveness probe
  GET    /health/ready                 → readiness probe
  GET    /health                       → legacy health
"""
import json
import os
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Optional
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware
from prometheus_fastapi_instrumentator import Instrumentator
from pydantic import BaseModel, Field
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from sqlalchemy import Boolean, Column, DateTime, Numeric, String, text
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

SERVICE_NAME = "channel-service"
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/channels",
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


class ChannelMapping(Base):
    __tablename__ = "channel_mappings"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    property_id = Column(PGUUID(as_uuid=True), nullable=False, index=True)
    channel = Column(String, nullable=False)                        # direct|gds|ota_expedia|ota_booking|voice|mobile
    external_property_id = Column(String, nullable=False)
    markup_pct = Column(Numeric(5, 2), default=0)
    is_active = Column(Boolean, default=True)
    commission_pct = Column(Numeric(5, 2), default=0)
    created_at = Column(DateTime, default=datetime.utcnow)


class ChannelSyncLog(Base):
    __tablename__ = "channel_sync_log"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    property_id = Column(PGUUID(as_uuid=True), nullable=False)
    channel = Column(String, nullable=False)
    event_type = Column(String, nullable=False)                     # availability_update|rate_update|reservation_received
    payload = Column(String, nullable=True)                         # JSON string
    status = Column(String, nullable=False)                         # success|failed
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

app = FastAPI(title="Channel Service", version="1.0.0", lifespan=lifespan)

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

VALID_CHANNELS = {"direct", "gds", "ota_expedia", "ota_booking", "voice", "mobile"}
VALID_EVENT_TYPES = {"availability_update", "rate_update", "reservation_received"}


class CreateChannelRequest(BaseModel):
    property_id: UUID
    channel: str
    external_property_id: str
    markup_pct: Optional[float] = 0.0
    commission_pct: Optional[float] = 0.0


class UpdateChannelRequest(BaseModel):
    markup_pct: Optional[float] = None
    commission_pct: Optional[float] = None
    is_active: Optional[bool] = None


class ChannelSyncRequest(BaseModel):
    property_id: UUID
    channel: str
    event_type: str
    payload: Optional[dict] = None


class ChannelMappingResponse(BaseModel):
    id: str
    property_id: str
    channel: str
    external_property_id: str
    markup_pct: float
    is_active: bool
    commission_pct: float
    created_at: str


class ChannelSyncLogResponse(BaseModel):
    id: str
    property_id: str
    channel: str
    event_type: str
    payload: Optional[str]
    status: str
    created_at: str


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _mapping_to_response(row: ChannelMapping) -> ChannelMappingResponse:
    return ChannelMappingResponse(
        id=str(row.id),
        property_id=str(row.property_id),
        channel=row.channel,
        external_property_id=row.external_property_id,
        markup_pct=float(row.markup_pct) if row.markup_pct is not None else 0.0,
        is_active=bool(row.is_active),
        commission_pct=float(row.commission_pct) if row.commission_pct is not None else 0.0,
        created_at=row.created_at.isoformat() if row.created_at else "",
    )


def _sync_log_to_response(row: ChannelSyncLog) -> ChannelSyncLogResponse:
    return ChannelSyncLogResponse(
        id=str(row.id),
        property_id=str(row.property_id),
        channel=row.channel,
        event_type=row.event_type,
        payload=row.payload,
        status=row.status,
        created_at=row.created_at.isoformat() if row.created_at else "",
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


@app.get("/channels", response_model=list[ChannelMappingResponse])
async def list_channels(
    property_id: Optional[UUID] = Query(default=None),
):
    async with AsyncSessionLocal() as session:
        if property_id:
            result = await session.execute(
                text(
                    "SELECT * FROM channel_mappings "
                    "WHERE property_id = :pid AND is_active = true "
                    "ORDER BY created_at DESC"
                ),
                {"pid": str(property_id)},
            )
        else:
            result = await session.execute(
                text(
                    "SELECT * FROM channel_mappings WHERE is_active = true "
                    "ORDER BY created_at DESC"
                )
            )
        rows = result.fetchall()
        return [_mapping_to_response(ChannelMapping(**dict(r._mapping))) for r in rows]


@app.post("/channels", response_model=ChannelMappingResponse, status_code=201)
async def create_channel(
    request: Request,
    req: CreateChannelRequest,
    _auth: dict = Depends(require_auth),
):
    if req.channel not in VALID_CHANNELS:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid channel. Must be one of: {', '.join(sorted(VALID_CHANNELS))}",
        )

    row = ChannelMapping(
        id=uuid4(),
        property_id=req.property_id,
        channel=req.channel,
        external_property_id=req.external_property_id,
        markup_pct=req.markup_pct or 0.0,
        commission_pct=req.commission_pct or 0.0,
        is_active=True,
        created_at=datetime.utcnow(),
    )
    async with AsyncSessionLocal() as session:
        session.add(row)
        await session.commit()
        await session.refresh(row)

    log.info(
        "channel_mapping_created",
        channel_id=str(row.id),
        property_id=str(req.property_id),
        channel=req.channel,
    )
    return _mapping_to_response(row)


@app.patch("/channels/{channel_id}", response_model=ChannelMappingResponse)
async def update_channel(
    request: Request,
    channel_id: UUID,
    req: UpdateChannelRequest,
    _auth: dict = Depends(require_auth),
):
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("SELECT * FROM channel_mappings WHERE id = :id"),
            {"id": str(channel_id)},
        )
        row = result.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Channel mapping not found")

        updates: dict = {}
        if req.markup_pct is not None:
            updates["markup_pct"] = req.markup_pct
        if req.commission_pct is not None:
            updates["commission_pct"] = req.commission_pct
        if req.is_active is not None:
            updates["is_active"] = req.is_active

        if not updates:
            raise HTTPException(status_code=400, detail="No fields to update")

        set_clause = ", ".join(f"{k} = :{k}" for k in updates)
        await session.execute(
            text(f"UPDATE channel_mappings SET {set_clause} WHERE id = :id"),
            {**updates, "id": str(channel_id)},
        )
        await session.commit()

        refreshed = (await session.execute(
            text("SELECT * FROM channel_mappings WHERE id = :id"),
            {"id": str(channel_id)},
        )).fetchone()

        log.info("channel_mapping_updated", channel_id=str(channel_id), fields=list(updates.keys()))
        return _mapping_to_response(ChannelMapping(**dict(refreshed._mapping)))


@app.post("/channels/sync", status_code=201)
@limiter.limit("10/minute")
async def sync_channel(
    request: Request,
    req: ChannelSyncRequest,
    _auth: dict = Depends(require_auth),
):
    if req.channel not in VALID_CHANNELS:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid channel. Must be one of: {', '.join(sorted(VALID_CHANNELS))}",
        )
    if req.event_type not in VALID_EVENT_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid event_type. Must be one of: {', '.join(sorted(VALID_EVENT_TYPES))}",
        )

    sync_id = uuid4()
    payload_str = json.dumps(req.payload) if req.payload else None

    row = ChannelSyncLog(
        id=sync_id,
        property_id=req.property_id,
        channel=req.channel,
        event_type=req.event_type,
        payload=payload_str,
        status="success",
        created_at=datetime.utcnow(),
    )
    async with AsyncSessionLocal() as session:
        session.add(row)
        await session.commit()

    log.info(
        "channel_sync_triggered",
        sync_id=str(sync_id),
        property_id=str(req.property_id),
        channel=req.channel,
        event_type=req.event_type,
    )
    return {
        "success": True,
        "sync_id": str(sync_id),
        "channel": req.channel,
        "status": "queued",
    }


@app.get("/channels/sync-log", response_model=list[ChannelSyncLogResponse])
async def get_sync_log(
    property_id: Optional[UUID] = Query(default=None),
    channel: Optional[str] = Query(default=None),
):
    if not property_id:
        raise HTTPException(status_code=400, detail="Provide property_id")

    async with AsyncSessionLocal() as session:
        if channel:
            result = await session.execute(
                text(
                    "SELECT * FROM channel_sync_log "
                    "WHERE property_id = :pid AND channel = :ch "
                    "ORDER BY created_at DESC"
                ),
                {"pid": str(property_id), "ch": channel},
            )
        else:
            result = await session.execute(
                text(
                    "SELECT * FROM channel_sync_log WHERE property_id = :pid "
                    "ORDER BY created_at DESC"
                ),
                {"pid": str(property_id)},
            )
        rows = result.fetchall()
        return [_sync_log_to_response(ChannelSyncLog(**dict(r._mapping))) for r in rows]
