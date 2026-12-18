"""Domain models: dataclasses and closed value sets. No I/O."""

from dataclasses import dataclass
from enum import StrEnum


class SourceStatus(StrEnum):
    CONFIRMED = "confirmed"
    PENDING_PAYMENT = "pending_payment"
    CANCELLED = "cancelled"


class EntityType(StrEnum):
    BOOKING = "booking"


class ReasonCode(StrEnum):
    INVALID_EMAIL = "invalid_email"
    INVALID_AMOUNT = "invalid_amount"
    INVALID_DATE = "invalid_date"
    INVALID_SOURCE_STATUS = "invalid_source_status"
    UNIDENTIFIABLE_CUSTOMER = "unidentifiable_customer"
    CONFLICTING_DUPLICATE_ROW = "conflicting_duplicate_row"


@dataclass(frozen=True)
class BookingRow:
    """One row of the bookings sheet: English field names, raw string values."""

    booking_id: str
    name: str
    email: str
    phone: str
    trip: str
    trip_date: str
    amount_raw: str
    source_status: str


@dataclass(frozen=True)
class Customer:
    dedup_key: str
    name: str
    email_raw: str
    email_norm: str | None
    phone_norm: str | None


@dataclass(frozen=True)
class Booking:
    booking_id: str
    name_raw: str
    trip: str
    trip_date: str | None
    amount_usd_cents: int | None
    amount_raw: str
    source_status: str


@dataclass(frozen=True)
class ReviewFlag:
    entity_type: EntityType
    entity_ref: str
    reason_code: ReasonCode
    details: str


@dataclass(frozen=True)
class PreparedBooking:
    """A booking ready to store, its customer (None if unidentifiable) and its flags."""

    booking: Booking
    customer: Customer | None
    flags: tuple[ReviewFlag, ...]
