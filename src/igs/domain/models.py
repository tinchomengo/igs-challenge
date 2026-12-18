"""Domain models: dataclasses and closed value sets. No I/O."""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum


class SourceStatus(StrEnum):
    CONFIRMED = "confirmed"
    PENDING_PAYMENT = "pending_payment"
    CANCELLED = "cancelled"


class BookingStatus(StrEnum):
    """Derived booking status, written only by the payments stage."""

    CONFIRMED = "confirmed"
    PENDING_PAYMENT = "pending_payment"
    PARTIALLY_PAID = "partially_paid"
    CANCELLED = "cancelled"


class ProviderStatus(StrEnum):
    APPROVED = "approved"
    REJECTED = "rejected"
    PENDING = "pending"


class Outcome(StrEnum):
    """What reconciliation decided for a payment event."""

    APPLIED = "applied"
    OVERPAYMENT = "overpayment"
    ORPHAN = "orphan"
    ON_CANCELLED = "on_cancelled"
    REJECTED = "rejected"
    PENDING = "pending"
    UNVERIFIABLE = "unverifiable"


class EntityType(StrEnum):
    BOOKING = "booking"
    PAYMENT_EVENT = "payment_event"


class ReasonCode(StrEnum):
    INVALID_EMAIL = "invalid_email"
    INVALID_AMOUNT = "invalid_amount"
    INVALID_DATE = "invalid_date"
    INVALID_SOURCE_STATUS = "invalid_source_status"
    UNIDENTIFIABLE_CUSTOMER = "unidentifiable_customer"
    CONFLICTING_DUPLICATE_ROW = "conflicting_duplicate_row"
    ORPHAN_PAYMENT = "orphan_payment"
    SUSPECTED_DOUBLE_CHARGE = "suspected_double_charge"
    PAYMENT_ON_CANCELLED_BOOKING = "payment_on_cancelled_booking"
    PAYMENT_AMOUNT_UNVERIFIABLE = "payment_amount_unverifiable"
    PARTIAL_PAYMENT = "partial_payment"
    EVENT_ID_CONFLICT = "event_id_conflict"
    INVALID_PROVIDER_STATUS = "invalid_provider_status"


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
class PaymentEventRow:
    """One payment event as received: English field names, raw values.

    `amount_raw` is what JSON gave (str, int or Decimal; never float), or None.
    """

    event_id: str
    booking_id: str
    amount_raw: str | int | Decimal | None
    provider_status: str
    occurred_at: str
    raw_json: str


@dataclass(frozen=True)
class PaymentEvent:
    event_id: str
    booking_id: str
    amount_usd_cents: int | None
    provider_status: str
    occurred_at: str
    raw_json: str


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
