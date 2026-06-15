from __future__ import annotations
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Optional
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


class EventType(str, Enum):
    # Reservation lifecycle
    RESERVATION_CREATED = "reservation.created"
    RESERVATION_MODIFIED = "reservation.modified"
    RESERVATION_CANCELLED = "reservation.cancelled"
    RESERVATION_CONFIRMED = "reservation.confirmed"
    RESERVATION_CHECKED_IN = "reservation.checked_in"
    RESERVATION_CHECKED_OUT = "reservation.checked_out"
    RESERVATION_NO_SHOW = "reservation.no_show"

    # Inventory
    INVENTORY_UPDATED = "inventory.updated"
    ROOM_HELD = "room.held"
    ROOM_HOLD_RELEASED = "room.hold_released"

    # Pricing
    RATE_UPDATED = "rate.updated"
    PROMOTION_APPLIED = "promotion.applied"

    # Guest
    GUEST_CREATED = "guest.created"
    GUEST_UPDATED = "guest.updated"
    LOYALTY_POINTS_EARNED = "loyalty.points_earned"

    # Channel
    CHANNEL_SYNC_REQUESTED = "channel.sync_requested"
    CHANNEL_SYNC_COMPLETED = "channel.sync_completed"
    CHANNEL_SYNC_FAILED = "channel.sync_failed"

    # Notifications
    NOTIFICATION_SEND_REQUESTED = "notification.send_requested"


class BaseEvent(BaseModel):
    event_id: UUID = Field(default_factory=uuid4)
    event_type: EventType
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    correlation_id: Optional[UUID] = None
    source_service: str
    payload: dict[str, Any]


class ReservationCreatedEvent(BaseModel):
    event_id: UUID = Field(default_factory=uuid4)
    event_type: EventType = EventType.RESERVATION_CREATED
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    correlation_id: Optional[UUID] = None
    source_service: str = "booking-service"
    reservation_id: UUID
    confirmation_number: str
    property_id: UUID
    guest_id: UUID
    check_in: str  # ISO date string
    check_out: str
    total_amount: Decimal
    channel: str
    room_type: str


class ReservationCancelledEvent(BaseModel):
    event_id: UUID = Field(default_factory=uuid4)
    event_type: EventType = EventType.RESERVATION_CANCELLED
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    source_service: str = "booking-service"
    reservation_id: UUID
    confirmation_number: str
    property_id: UUID
    guest_id: UUID
    cancelled_by: str  # "guest" | "property" | "system"
    reason: Optional[str] = None


class InventoryUpdatedEvent(BaseModel):
    event_id: UUID = Field(default_factory=uuid4)
    event_type: EventType = EventType.INVENTORY_UPDATED
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    source_service: str = "inventory-service"
    property_id: UUID
    room_type: str
    date: str  # ISO date
    rooms_available: int
    rooms_held: int
    rooms_occupied: int


class ChannelSyncRequestedEvent(BaseModel):
    event_id: UUID = Field(default_factory=uuid4)
    event_type: EventType = EventType.CHANNEL_SYNC_REQUESTED
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    source_service: str = "booking-service"
    reservation_id: UUID
    confirmation_number: str
    channel: str
    action: str  # "create" | "modify" | "cancel"
    payload: dict[str, Any]


class NotificationSendRequestedEvent(BaseModel):
    event_id: UUID = Field(default_factory=uuid4)
    event_type: EventType = EventType.NOTIFICATION_SEND_REQUESTED
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    source_service: str
    notification_type: str  # "confirmation" | "cancellation" | "reminder"
    guest_id: UUID
    email: Optional[str] = None
    phone: Optional[str] = None
    template: str
    template_data: dict[str, Any]
    reservation_id: Optional[UUID] = None


class LoyaltyPointsEarnedEvent(BaseModel):
    event_id: UUID = Field(default_factory=uuid4)
    event_type: EventType = EventType.LOYALTY_POINTS_EARNED
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    source_service: str = "booking-service"
    guest_id: UUID
    reservation_id: UUID
    points_earned: int
    new_total: int
    tier_change: Optional[str] = None  # "silver" if tier upgraded


# Kafka topic routing
TOPIC_MAP: dict[EventType, str] = {
    EventType.RESERVATION_CREATED: "reservations",
    EventType.RESERVATION_MODIFIED: "reservations",
    EventType.RESERVATION_CANCELLED: "reservations",
    EventType.RESERVATION_CONFIRMED: "reservations",
    EventType.RESERVATION_CHECKED_IN: "reservations",
    EventType.RESERVATION_CHECKED_OUT: "reservations",
    EventType.RESERVATION_NO_SHOW: "reservations",
    EventType.INVENTORY_UPDATED: "inventory",
    EventType.ROOM_HELD: "inventory",
    EventType.ROOM_HOLD_RELEASED: "inventory",
    EventType.RATE_UPDATED: "pricing",
    EventType.PROMOTION_APPLIED: "pricing",
    EventType.GUEST_CREATED: "guests",
    EventType.GUEST_UPDATED: "guests",
    EventType.LOYALTY_POINTS_EARNED: "guests",
    EventType.CHANNEL_SYNC_REQUESTED: "channels",
    EventType.CHANNEL_SYNC_COMPLETED: "channels",
    EventType.CHANNEL_SYNC_FAILED: "channels",
    EventType.NOTIFICATION_SEND_REQUESTED: "notifications",
}
