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


class Category(StrEnum):
    """Intent of a customer message."""

    DATE_CHANGE = "date_change"
    PAYMENT_ISSUE = "payment_issue"
    CANCELLATION = "cancellation"
    BOOKING_CHANGE = "booking_change"
    SALES_INQUIRY = "sales_inquiry"
    TRIP_INQUIRY = "trip_inquiry"
    OTHER = "other"


class EntityType(StrEnum):
    BOOKING = "booking"
    PAYMENT_EVENT = "payment_event"
    MESSAGE = "message"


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
    LOW_CONFIDENCE = "low_confidence"
    MULTIPLE_INTENTS = "multiple_intents"
    SENSITIVE_CATEGORY = "sensitive_category"


BOOKING_STAGE_CODES = frozenset(
    {
        ReasonCode.INVALID_EMAIL,
        ReasonCode.INVALID_AMOUNT,
        ReasonCode.INVALID_DATE,
        ReasonCode.INVALID_SOURCE_STATUS,
        ReasonCode.UNIDENTIFIABLE_CUSTOMER,
        ReasonCode.CONFLICTING_DUPLICATE_ROW,
    }
)
"""Stage 1 codes: recomputed from the whole sheet on every run, so auto-closable."""

RECONCILE_CODES = frozenset(
    {
        ReasonCode.ORPHAN_PAYMENT,
        ReasonCode.SUSPECTED_DOUBLE_CHARGE,
        ReasonCode.PAYMENT_ON_CANCELLED_BOOKING,
        ReasonCode.PAYMENT_AMOUNT_UNVERIFIABLE,
        ReasonCode.PARTIAL_PAYMENT,
        ReasonCode.INVALID_PROVIDER_STATUS,
    }
)
"""Codes `reconcile()` raises: recomputed from all stored events on every run,
so auto-closable.

Left out on purpose: `event_id_conflict` is raised only in the run where the
conflicting payload is delivered, and message codes come from a classification
made once. Neither is recomputed, so neither is ever auto-closed.
"""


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


@dataclass(frozen=True)
class MessageRow:
    """One customer message: English field names, raw values."""

    message_id: str
    booking_id: str
    text: str


@dataclass(frozen=True)
class Classification:
    """A classifier's verdict on one message.

    `intents` holds every intent detected; `category` is the main one and is
    always among them. `reason` is one short English sentence, never the text.
    """

    category: Category
    intents: tuple[Category, ...]
    confidence: float
    reason: str


@dataclass(frozen=True)
class EventOutcome:
    """A stored payment event as seen from its booking: amount and outcome."""

    event_id: str
    amount_usd_cents: int | None
    outcome: str | None


@dataclass(frozen=True)
class BookingContext:
    """The ledger facts of one booking, shown to whoever reviews its messages."""

    booking_id: str
    source_status: str
    status: str
    amount_usd_cents: int | None
    events: tuple[EventOutcome, ...]
