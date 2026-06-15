from __future__ import annotations
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Optional
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class ReservationStatus(str, Enum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    CHECKED_IN = "checked_in"
    CHECKED_OUT = "checked_out"
    CANCELLED = "cancelled"
    NO_SHOW = "no_show"


class RoomStatus(str, Enum):
    AVAILABLE = "available"
    OCCUPIED = "occupied"
    HELD = "held"
    MAINTENANCE = "maintenance"
    OUT_OF_ORDER = "out_of_order"


class RoomType(str, Enum):
    STANDARD = "standard"
    DELUXE = "deluxe"
    SUITE = "suite"
    JUNIOR_SUITE = "junior_suite"
    PRESIDENTIAL = "presidential"


class BedType(str, Enum):
    KING = "king"
    QUEEN = "queen"
    DOUBLE = "double"
    TWIN = "twin"


class ChannelType(str, Enum):
    DIRECT = "direct"
    GDS = "gds"
    OTA_EXPEDIA = "ota_expedia"
    OTA_BOOKING = "ota_booking"
    VOICE = "voice"
    MOBILE = "mobile"


class LoyaltyTier(str, Enum):
    MEMBER = "member"
    SILVER = "silver"
    GOLD = "gold"
    PLATINUM = "platinum"
    TITANIUM = "titanium"
    AMBASSADOR = "ambassador"


# ---------------------------------------------------------------------------
# Property & Room
# ---------------------------------------------------------------------------

class Property(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    name: str
    brand: str
    address: str
    city: str
    country_code: str
    timezone: str
    currency_code: str = "USD"
    total_rooms: int
    star_rating: int = Field(ge=1, le=5)
    created_at: datetime = Field(default_factory=datetime.utcnow)


class RoomTypeConfig(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    property_id: UUID
    room_type: RoomType
    bed_type: BedType
    max_occupancy: int
    base_rate: Decimal
    amenities: list[str] = []
    description: str = ""


class Room(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    property_id: UUID
    room_type_id: UUID
    room_number: str
    floor: int
    status: RoomStatus = RoomStatus.AVAILABLE
    last_updated: datetime = Field(default_factory=datetime.utcnow)


# ---------------------------------------------------------------------------
# Rate & Pricing
# ---------------------------------------------------------------------------

class RatePlan(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    property_id: UUID
    code: str
    name: str
    description: str = ""
    is_refundable: bool = True
    cancellation_hours: int = 24
    min_stay: int = 1
    max_stay: Optional[int] = None
    channels: list[ChannelType] = []
    created_at: datetime = Field(default_factory=datetime.utcnow)


class RateRule(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    rate_plan_id: UUID
    room_type_id: UUID
    start_date: date
    end_date: date
    rate_per_night: Decimal
    min_los: int = 1


class AvailabilitySlot(BaseModel):
    property_id: UUID
    room_type: RoomType
    check_in: date
    check_out: date
    rooms_available: int
    rate_per_night: Decimal
    total_rate: Decimal
    rate_plan_id: UUID
    rate_plan_name: str


# ---------------------------------------------------------------------------
# Guest & Loyalty
# ---------------------------------------------------------------------------

class GuestProfile(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    email: str
    first_name: str
    last_name: str
    phone: Optional[str] = None
    nationality: Optional[str] = None
    preferences: dict = {}
    loyalty_tier: LoyaltyTier = LoyaltyTier.MEMBER
    loyalty_points: int = 0
    total_stays: int = 0
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


# ---------------------------------------------------------------------------
# Reservation
# ---------------------------------------------------------------------------

class ReservationItem(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    name: str
    quantity: int = 1
    unit_price: Decimal
    total_price: Decimal


class Reservation(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    confirmation_number: str
    property_id: UUID
    room_id: Optional[UUID] = None
    room_type: RoomType
    rate_plan_id: UUID
    guest_id: UUID
    check_in: date
    check_out: date
    adults: int = 1
    children: int = 0
    status: ReservationStatus = ReservationStatus.PENDING
    channel: ChannelType = ChannelType.DIRECT
    rate_per_night: Decimal
    total_amount: Decimal
    currency_code: str = "USD"
    special_requests: str = ""
    add_ons: list[ReservationItem] = []
    external_id: Optional[str] = None  # GDS/OTA reference
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


# ---------------------------------------------------------------------------
# Request / Response DTOs
# ---------------------------------------------------------------------------

class AvailabilityRequest(BaseModel):
    property_id: UUID
    check_in: date
    check_out: date
    adults: int = 1
    children: int = 0
    room_type: Optional[RoomType] = None
    channel: ChannelType = ChannelType.DIRECT
    guest_id: Optional[UUID] = None


class CreateReservationRequest(BaseModel):
    property_id: UUID
    room_type: RoomType
    rate_plan_id: UUID
    guest_id: UUID
    check_in: date
    check_out: date
    adults: int = 1
    children: int = 0
    channel: ChannelType = ChannelType.DIRECT
    special_requests: str = ""
    add_ons: list[ReservationItem] = []


class ModifyReservationRequest(BaseModel):
    reservation_id: UUID
    check_in: Optional[date] = None
    check_out: Optional[date] = None
    adults: Optional[int] = None
    special_requests: Optional[str] = None


class HoldRoomRequest(BaseModel):
    property_id: UUID
    room_type: RoomType
    check_in: date
    check_out: date
    guest_id: UUID
    ttl_seconds: int = 900  # 15 min default
