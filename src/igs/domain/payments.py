"""Stage 2 rules: prepare payment events and reconcile them (spec §7.4). Pure."""

from dataclasses import dataclass
from datetime import UTC, datetime

from igs.domain.models import (
    Booking,
    BookingStatus,
    EntityType,
    Outcome,
    PaymentEvent,
    PaymentEventRow,
    ProviderStatus,
    ReasonCode,
    ReviewFlag,
    SourceStatus,
)
from igs.domain.normalize import normalize_amount

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
SECONDS_PER_MINUTE = 60
SECONDS_PER_HOUR = 60 * SECONDS_PER_MINUTE
SECONDS_PER_DAY = 24 * SECONDS_PER_HOUR


@dataclass(frozen=True)
class Reconciliation:
    """Derived state for one booking_id and its events.

    `status` is None when no booking has this id (every event is an orphan).
    """

    status: str | None
    paid_usd_cents: int
    outcomes: dict[str, Outcome]
    flags: tuple[ReviewFlag, ...]


def prepare_payment_event(row: PaymentEventRow) -> PaymentEvent:
    """Normalize a received event; an invalid amount becomes None, never a guess."""
    amount = None if row.amount_raw is None else normalize_amount(row.amount_raw)
    return PaymentEvent(
        event_id=row.event_id,
        booking_id=row.booking_id,
        amount_usd_cents=amount,
        provider_status=row.provider_status,
        occurred_at=row.occurred_at,
        raw_json=row.raw_json,
    )


def reconcile(booking: Booking | None, events: list[PaymentEvent]) -> Reconciliation:
    """Decide each event's outcome and the booking's status from all its events.

    Events are taken in (occurred_at, event_id) order; the first matching rule of
    the §7.4 table wins. An event is applied only if it keeps the paid total at or
    below the booking amount.
    """
    outcomes: dict[str, Outcome] = {}
    flags: list[ReviewFlag] = []
    paid = 0
    last_applied: PaymentEvent | None = None

    for event in sorted(events, key=_order_key):
        amount = event.amount_usd_cents
        if event.provider_status not in ProviderStatus:
            flags.append(_invalid_status_flag(event))

        if booking is None:
            outcome = Outcome.ORPHAN
            flags.append(_orphan_flag(event))
        elif event.provider_status == ProviderStatus.REJECTED:
            outcome = Outcome.REJECTED
        elif event.provider_status != ProviderStatus.APPROVED:
            outcome = Outcome.PENDING
        elif booking.source_status == SourceStatus.CANCELLED:
            outcome = Outcome.ON_CANCELLED
            flags.append(_on_cancelled_flag(event))
        elif booking.amount_usd_cents is None or amount is None:
            outcome = Outcome.UNVERIFIABLE
            flags.append(_unverifiable_flag(booking, event))
        elif paid + amount > booking.amount_usd_cents:
            outcome = Outcome.OVERPAYMENT
            flags.append(
                _double_charge_flag(
                    event, amount, paid, booking.amount_usd_cents, last_applied
                )
            )
        else:
            outcome = Outcome.APPLIED
            paid += amount
            last_applied = event
        outcomes[event.event_id] = outcome

    status = None if booking is None else _derive_status(booking, paid)
    if booking is not None and status == BookingStatus.PARTIALLY_PAID:
        flags.append(_partial_payment_flag(booking, paid))
    return Reconciliation(status, paid, outcomes, tuple(flags))


def event_id_conflict_flag(event_id: str) -> ReviewFlag:
    """Flag a repeated event_id whose payload differs from the stored one."""
    return ReviewFlag(
        EntityType.PAYMENT_EVENT,
        event_id,
        ReasonCode.EVENT_ID_CONFLICT,
        f"A later delivery reused event_id {event_id} with a different payload;"
        " the first stored payload was kept.",
    )


def _derive_status(booking: Booking, paid: int) -> str:
    total = booking.amount_usd_cents
    if booking.source_status == SourceStatus.CANCELLED:
        return BookingStatus.CANCELLED
    if total is None:
        return booking.source_status
    if paid == total:
        return BookingStatus.CONFIRMED
    if 0 < paid < total:
        return BookingStatus.PARTIALLY_PAID
    return booking.source_status


def _order_key(event: PaymentEvent) -> tuple[bool, datetime, str]:
    """Parsed time first, then event_id; unparsable times sort after all others."""
    occurred = _parse_timestamp(event.occurred_at)
    return (occurred is None, occurred or EPOCH, event.event_id)


def _parse_timestamp(raw: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(raw.strip())
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def format_usd(cents: int | None) -> str:
    """Dollars for display only; money is always stored as integer cents."""
    if cents is None:
        return "an invalid amount"
    return f"${cents // 100:,}.{cents % 100:02d}"


def _event_flag(event: PaymentEvent, reason_code: ReasonCode, text: str) -> ReviewFlag:
    return ReviewFlag(EntityType.PAYMENT_EVENT, event.event_id, reason_code, text)


def _invalid_status_flag(event: PaymentEvent) -> ReviewFlag:
    return _event_flag(
        event,
        ReasonCode.INVALID_PROVIDER_STATUS,
        f"Provider status '{event.provider_status}' is not approved, rejected or"
        " pending; the payment was not applied.",
    )


def _orphan_flag(event: PaymentEvent) -> ReviewFlag:
    return _event_flag(
        event,
        ReasonCode.ORPHAN_PAYMENT,
        f"No booking {event.booking_id} exists for this {event.provider_status}"
        f" payment of {format_usd(event.amount_usd_cents)}; it was not applied.",
    )


def _on_cancelled_flag(event: PaymentEvent) -> ReviewFlag:
    amount = format_usd(event.amount_usd_cents)
    return _event_flag(
        event,
        ReasonCode.PAYMENT_ON_CANCELLED_BOOKING,
        f"Approved payment of {amount} on cancelled booking {event.booking_id};"
        f" it was not applied. Possible refund of {amount}.",
    )


def _unverifiable_flag(booking: Booking, event: PaymentEvent) -> ReviewFlag:
    if booking.amount_usd_cents is None:
        text = (
            f"Booking {booking.booking_id} has no valid amount, so the payment of"
            f" {format_usd(event.amount_usd_cents)} can't be checked;"
            " it was not applied."
        )
    else:
        text = (
            "Payment amount is missing or invalid (raw payload kept in raw_json);"
            f" it was not applied to booking {booking.booking_id}."
        )
    return _event_flag(event, ReasonCode.PAYMENT_AMOUNT_UNVERIFIABLE, text)


def _double_charge_flag(
    event: PaymentEvent,
    amount: int,
    paid: int,
    total: int,
    last_applied: PaymentEvent | None,
) -> ReviewFlag:
    charge = f"{event.event_id} ({format_usd(amount)})"
    if last_applied is None:
        text = (
            f"{charge} exceeds the booking amount of {format_usd(total)}"
            " with nothing applied yet;"
        )
    else:
        text = (
            f"{charge} would bring the paid total to {format_usd(paid + amount)}"
            f" of {format_usd(total)}; it collides with applied"
            f" {last_applied.event_id}, {_gap(last_applied, event)};"
        )
    return _event_flag(
        event,
        ReasonCode.SUSPECTED_DOUBLE_CHARGE,
        f"{text} it was not applied. Possible refund of {format_usd(amount)}.",
    )


def _gap(earlier: PaymentEvent, later: PaymentEvent) -> str:
    start = _parse_timestamp(earlier.occurred_at)
    end = _parse_timestamp(later.occurred_at)
    if start is None or end is None:
        return "time gap unknown"
    return f"{_format_duration(int((end - start).total_seconds()))} earlier"


def _format_duration(seconds: int) -> str:
    """Largest readable unit, truncated: under 120 s in seconds, under 2 h in
    minutes, under 2 days in hours, otherwise days and hours (zero hours omitted).
    """
    if seconds < 2 * SECONDS_PER_MINUTE:
        return _count(seconds, "second")
    if seconds < 2 * SECONDS_PER_HOUR:
        return _count(seconds // SECONDS_PER_MINUTE, "minute")
    if seconds < 2 * SECONDS_PER_DAY:
        return _count(seconds // SECONDS_PER_HOUR, "hour")
    days, rest = divmod(seconds, SECONDS_PER_DAY)
    hours = rest // SECONDS_PER_HOUR
    if hours == 0:
        return _count(days, "day")
    return f"{_count(days, 'day')} {_count(hours, 'hour')}"


def _count(n: int, unit: str) -> str:
    return f"{n} {unit}" if n == 1 else f"{n} {unit}s"


def _partial_payment_flag(booking: Booking, paid: int) -> ReviewFlag:
    total = booking.amount_usd_cents or 0
    return ReviewFlag(
        EntityType.BOOKING,
        booking.booking_id,
        ReasonCode.PARTIAL_PAYMENT,
        f"Paid {format_usd(paid)} of {format_usd(total)};"
        f" {format_usd(total - paid)} outstanding.",
    )
