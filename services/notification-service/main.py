"""
Notification Service — email/SMS notification sending (simulated).

Endpoints:
  POST   /notifications/confirmation   → send booking confirmation    [requires auth]
  POST   /notifications/cancellation   → send cancellation notice     [requires auth]
  POST   /notifications/reminder       → send pre-arrival reminder    [requires auth]
  POST   /notifications/sms            → send SMS                     [requires auth]
  GET    /notifications                → query notification history
  GET    /health/live                  → liveness probe
  GET    /health/ready                 → readiness probe
  GET    /health                       → legacy health
"""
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

SERVICE_NAME = "notification-service"
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/notifications",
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


class NotificationLog(Base):
    __tablename__ = "notification_log"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    reservation_id = Column(String, nullable=True)
    guest_id = Column(String, nullable=True)
    notification_type = Column(String, nullable=False)  # confirmation|cancellation|reminder|sms|modification
    channel = Column(String, nullable=False)             # email|sms|both
    recipient_email = Column(String, nullable=True)
    recipient_phone = Column(String, nullable=True)
    subject = Column(String, nullable=True)
    body = Column(String, nullable=True)
    status = Column(String, default="pending")           # sent|failed|pending
    sent_at = Column(DateTime, nullable=True)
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

app = FastAPI(title="Notification Service", version="1.0.0", lifespan=lifespan)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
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


class ConfirmationRequest(BaseModel):
    reservation_id: str
    guest_id: str
    confirmation_number: str
    guest_name: str
    guest_email: str
    check_in: str
    check_out: str
    room_type: str
    total_amount: float
    property_name: str = "Hotel Property"
    channel: str = "email"


class CancellationRequest(BaseModel):
    reservation_id: str
    guest_id: str
    confirmation_number: str
    guest_name: str
    guest_email: str
    cancellation_fee: Optional[float] = None
    reason: Optional[str] = None


class ReminderRequest(BaseModel):
    reservation_id: str
    guest_id: str
    guest_name: str
    guest_email: str
    check_in: str
    property_name: str = "Hotel Property"
    days_until_arrival: int = 1


class SMSRequest(BaseModel):
    guest_id: str
    phone_number: str
    message: str


class NotificationResponse(BaseModel):
    id: str
    reservation_id: Optional[str]
    guest_id: Optional[str]
    notification_type: str
    channel: str
    recipient_email: Optional[str]
    recipient_phone: Optional[str]
    subject: Optional[str]
    status: str
    sent_at: Optional[str]
    created_at: str


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _row_to_response(row: NotificationLog) -> NotificationResponse:
    return NotificationResponse(
        id=str(row.id),
        reservation_id=row.reservation_id,
        guest_id=row.guest_id,
        notification_type=row.notification_type,
        channel=row.channel,
        recipient_email=row.recipient_email,
        recipient_phone=row.recipient_phone,
        subject=row.subject,
        status=row.status,
        sent_at=row.sent_at.isoformat() if row.sent_at else None,
        created_at=row.created_at.isoformat() if row.created_at else "",
    )


async def _persist_notification(
    reservation_id: Optional[str],
    guest_id: Optional[str],
    notification_type: str,
    channel: str,
    recipient_email: Optional[str],
    recipient_phone: Optional[str],
    subject: Optional[str],
    body: Optional[str],
) -> NotificationLog:
    now = datetime.utcnow()
    row = NotificationLog(
        id=uuid4(),
        reservation_id=reservation_id,
        guest_id=guest_id,
        notification_type=notification_type,
        channel=channel,
        recipient_email=recipient_email,
        recipient_phone=recipient_phone,
        subject=subject,
        body=body,
        status="sent",
        sent_at=now,
        created_at=now,
    )
    async with AsyncSessionLocal() as session:
        session.add(row)
        await session.commit()
        await session.refresh(row)
    return row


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


@app.post("/notifications/confirmation", status_code=201)
@limiter.limit("30/minute")
async def send_confirmation(
    request: Request,
    req: ConfirmationRequest,
    _auth: dict = Depends(require_auth),
):
    subject = f"Booking Confirmation — {req.confirmation_number}"
    body = (
        f"Dear {req.guest_name},\n\n"
        f"Your reservation at {req.property_name} has been confirmed.\n\n"
        f"Confirmation Number: {req.confirmation_number}\n"
        f"Check-in:  {req.check_in}\n"
        f"Check-out: {req.check_out}\n"
        f"Room Type: {req.room_type}\n"
        f"Total:     ${req.total_amount:.2f}\n\n"
        f"We look forward to welcoming you.\n"
    )
    row = await _persist_notification(
        reservation_id=req.reservation_id,
        guest_id=req.guest_id,
        notification_type="confirmation",
        channel=req.channel,
        recipient_email=req.guest_email,
        recipient_phone=None,
        subject=subject,
        body=body,
    )
    log.info(
        "confirmation_sent",
        notification_id=str(row.id),
        reservation_id=req.reservation_id,
        guest_email=req.guest_email,
    )
    return {
        "success": True,
        "notification_id": str(row.id),
        "message": f"Confirmation sent to {req.guest_email}",
    }


@app.post("/notifications/cancellation", status_code=201)
async def send_cancellation(
    request: Request,
    req: CancellationRequest,
    _auth: dict = Depends(require_auth),
):
    subject = f"Reservation Cancellation — {req.confirmation_number}"
    fee_line = f"Cancellation Fee: ${req.cancellation_fee:.2f}\n" if req.cancellation_fee else ""
    reason_line = f"Reason: {req.reason}\n" if req.reason else ""
    body = (
        f"Dear {req.guest_name},\n\n"
        f"Your reservation {req.confirmation_number} has been cancelled.\n\n"
        f"{fee_line}{reason_line}\n"
        f"If you have any questions, please contact us.\n"
    )
    row = await _persist_notification(
        reservation_id=req.reservation_id,
        guest_id=req.guest_id,
        notification_type="cancellation",
        channel="email",
        recipient_email=req.guest_email,
        recipient_phone=None,
        subject=subject,
        body=body,
    )
    log.info(
        "cancellation_sent",
        notification_id=str(row.id),
        reservation_id=req.reservation_id,
        guest_email=req.guest_email,
    )
    return {
        "success": True,
        "notification_id": str(row.id),
        "message": f"Cancellation notice sent to {req.guest_email}",
    }


@app.post("/notifications/reminder", status_code=201)
async def send_reminder(
    request: Request,
    req: ReminderRequest,
    _auth: dict = Depends(require_auth),
):
    subject = f"Upcoming Stay Reminder — {req.property_name}"
    body = (
        f"Dear {req.guest_name},\n\n"
        f"This is a friendly reminder that your stay at {req.property_name} "
        f"begins in {req.days_until_arrival} day(s) on {req.check_in}.\n\n"
        f"We look forward to seeing you soon!\n"
    )
    row = await _persist_notification(
        reservation_id=req.reservation_id,
        guest_id=req.guest_id,
        notification_type="reminder",
        channel="email",
        recipient_email=req.guest_email,
        recipient_phone=None,
        subject=subject,
        body=body,
    )
    log.info(
        "reminder_sent",
        notification_id=str(row.id),
        reservation_id=req.reservation_id,
        guest_email=req.guest_email,
    )
    return {
        "success": True,
        "notification_id": str(row.id),
        "message": f"Reminder sent to {req.guest_email}",
    }


@app.post("/notifications/sms", status_code=201)
async def send_sms(
    request: Request,
    req: SMSRequest,
    _auth: dict = Depends(require_auth),
):
    row = await _persist_notification(
        reservation_id=None,
        guest_id=req.guest_id,
        notification_type="sms",
        channel="sms",
        recipient_email=None,
        recipient_phone=req.phone_number,
        subject=None,
        body=req.message,
    )
    log.info(
        "sms_sent",
        notification_id=str(row.id),
        guest_id=req.guest_id,
        phone_number=req.phone_number,
    )
    return {
        "success": True,
        "notification_id": str(row.id),
        "message": f"SMS sent to {req.phone_number}",
    }


@app.get("/notifications", response_model=list[NotificationResponse])
async def get_notifications(
    reservation_id: Optional[str] = Query(default=None),
    guest_id: Optional[str] = Query(default=None),
):
    if not reservation_id and not guest_id:
        raise HTTPException(status_code=400, detail="Provide reservation_id or guest_id")

    async with AsyncSessionLocal() as session:
        if reservation_id:
            result = await session.execute(
                text(
                    "SELECT * FROM notification_log WHERE reservation_id = :rid "
                    "ORDER BY created_at DESC"
                ),
                {"rid": reservation_id},
            )
        else:
            result = await session.execute(
                text(
                    "SELECT * FROM notification_log WHERE guest_id = :gid "
                    "ORDER BY created_at DESC"
                ),
                {"gid": guest_id},
            )
        rows = result.fetchall()
        return [_row_to_response(NotificationLog(**dict(r._mapping))) for r in rows]
