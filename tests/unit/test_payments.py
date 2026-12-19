from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from igs.domain.models import (
    Booking,
    EntityType,
    Outcome,
    PaymentEvent,
    PaymentEventRow,
    ReasonCode,
)
from igs.domain.payments import (
    event_id_conflict_flag,
    prepare_payment_event,
    reconcile,
)

BOOKING = Booking(
    booking_id="R-1",
    name_raw="Ana",
    trip="Wimbledon 2027 - Londres",
    trip_date="2027-07-05",
    amount_usd_cents=340000,
    amount_raw="3400",
    source_status="pending_payment",
)


def _event(
    event_id: str = "evt_1",
    amount_usd_cents: int | None = 340000,
    provider_status: str = "approved",
    occurred_at: str = "2026-12-11T12:30:00Z",
) -> PaymentEvent:
    return PaymentEvent(
        event_id=event_id,
        booking_id="R-1",
        amount_usd_cents=amount_usd_cents,
        provider_status=provider_status,
        occurred_at=occurred_at,
        raw_json="{}",
    )


def _reason_codes(booking: Booking | None, events: list[PaymentEvent]) -> list[str]:
    return [flag.reason_code for flag in reconcile(booking, events).flags]


# One test per rule-table row (spec §7.4), first match wins.


def test_reconcile_marks_orphan_when_booking_is_missing() -> None:
    result = reconcile(None, [_event(provider_status="rejected")])

    assert result.outcomes == {"evt_1": Outcome.ORPHAN}
    assert result.status is None
    (flag,) = result.flags
    assert (flag.entity_type, flag.entity_ref, flag.reason_code) == (
        EntityType.PAYMENT_EVENT,
        "evt_1",
        ReasonCode.ORPHAN_PAYMENT,
    )
    assert "R-1" in flag.details and "$3,400.00" in flag.details


def test_reconcile_marks_rejected_before_cancelled() -> None:
    cancelled = replace(BOOKING, source_status="cancelled")

    result = reconcile(cancelled, [_event(provider_status="rejected")])

    assert result.outcomes == {"evt_1": Outcome.REJECTED}
    assert result.flags == ()


def test_reconcile_marks_pending_without_flag() -> None:
    result = reconcile(BOOKING, [_event(provider_status="pending")])

    assert result.outcomes == {"evt_1": Outcome.PENDING}
    assert result.flags == ()
    assert result.paid_usd_cents == 0


def test_reconcile_never_applies_unknown_provider_status() -> None:
    result = reconcile(BOOKING, [_event(provider_status="aprobadx")])

    assert result.outcomes == {"evt_1": Outcome.PENDING}
    assert result.paid_usd_cents == 0
    (flag,) = result.flags
    assert flag.reason_code == ReasonCode.INVALID_PROVIDER_STATUS
    assert "'aprobadx'" in flag.details


def test_reconcile_flags_payment_on_cancelled_booking() -> None:
    cancelled = replace(BOOKING, source_status="cancelled")

    result = reconcile(cancelled, [_event()])

    assert result.outcomes == {"evt_1": Outcome.ON_CANCELLED}
    assert result.status == "cancelled"
    (flag,) = result.flags
    assert flag.reason_code == ReasonCode.PAYMENT_ON_CANCELLED_BOOKING
    assert "$3,400.00" in flag.details and "refund" in flag.details


def test_reconcile_marks_unverifiable_when_booking_amount_is_invalid() -> None:
    no_amount = replace(BOOKING, amount_usd_cents=None, amount_raw="-6100")

    result = reconcile(no_amount, [_event()])

    assert result.outcomes == {"evt_1": Outcome.UNVERIFIABLE}
    (flag,) = result.flags
    assert flag.reason_code == ReasonCode.PAYMENT_AMOUNT_UNVERIFIABLE
    assert "Booking R-1 has no valid amount" in flag.details


def test_reconcile_marks_unverifiable_when_event_amount_is_invalid() -> None:
    result = reconcile(BOOKING, [_event(amount_usd_cents=None)])

    assert result.outcomes == {"evt_1": Outcome.UNVERIFIABLE}
    assert result.paid_usd_cents == 0
    (flag,) = result.flags
    assert flag.reason_code == ReasonCode.PAYMENT_AMOUNT_UNVERIFIABLE
    assert "Payment amount is missing or invalid" in flag.details


def test_reconcile_flags_overpayment() -> None:
    first = _event("evt_007", occurred_at="2026-12-11T12:30:00Z")
    second = _event("evt_008", occurred_at="2026-12-11T12:31:10Z")

    result = reconcile(BOOKING, [first, second])

    assert result.outcomes == {
        "evt_007": Outcome.APPLIED,
        "evt_008": Outcome.OVERPAYMENT,
    }
    assert result.paid_usd_cents == 340000
    assert result.status == "confirmed"
    (flag,) = result.flags
    assert (flag.entity_ref, flag.reason_code) == (
        "evt_008",
        ReasonCode.SUSPECTED_DOUBLE_CHARGE,
    )
    assert "applied evt_007, 70 seconds earlier" in flag.details
    assert "Possible refund of $3,400.00" in flag.details


def test_reconcile_flags_single_payment_above_amount() -> None:
    result = reconcile(BOOKING, [_event(amount_usd_cents=500000)])

    assert result.outcomes == {"evt_1": Outcome.OVERPAYMENT}
    (flag,) = result.flags
    assert "nothing applied yet" in flag.details


def _double_charge_details(gap_seconds: int) -> str:
    start = datetime(2026, 12, 11, 12, 30, tzinfo=UTC)
    end = start + timedelta(seconds=gap_seconds)
    first = _event("evt_a", occurred_at=start.isoformat())
    second = _event("evt_b", occurred_at=end.isoformat())
    (flag,) = reconcile(BOOKING, [first, second]).flags
    return flag.details


@pytest.mark.parametrize(
    ("gap_seconds", "expected"),
    [
        (70, "70 seconds"),
        (1, "1 second"),
        (119, "119 seconds"),
        (120, "2 minutes"),
        (7199, "119 minutes"),
        (7200, "2 hours"),
        (172799, "47 hours"),
        (172800, "2 days"),
        (172800 + 3600, "2 days 1 hour"),
        (327469, "3 days 18 hours"),
    ],
)
def test_reconcile_shows_double_charge_gap_in_readable_units(
    gap_seconds: int, expected: str
) -> None:
    details = _double_charge_details(gap_seconds)

    assert f"applied evt_a, {expected} earlier;" in details


def test_reconcile_applies_valid_payment() -> None:
    result = reconcile(BOOKING, [_event()])

    assert result.outcomes == {"evt_1": Outcome.APPLIED}
    assert result.paid_usd_cents == 340000
    assert result.flags == ()


# Ordering.


def test_reconcile_breaks_time_ties_by_event_id() -> None:
    same_time = "2026-12-11T12:30:00Z"
    later_id = _event("evt_b", occurred_at=same_time)
    earlier_id = _event("evt_a", occurred_at=same_time)

    result = reconcile(BOOKING, [later_id, earlier_id])

    assert result.outcomes == {"evt_a": Outcome.APPLIED, "evt_b": Outcome.OVERPAYMENT}


def test_reconcile_orders_by_parsed_time_not_input_order() -> None:
    late = _event("evt_a", occurred_at="2026-12-11T13:00:00Z")
    early = _event("evt_b", occurred_at="2026-12-11T09:00:00-03:00")

    result = reconcile(BOOKING, [late, early])

    assert result.outcomes == {"evt_b": Outcome.APPLIED, "evt_a": Outcome.OVERPAYMENT}


def test_reconcile_sorts_unparsable_time_last() -> None:
    unparsable = _event("evt_a", occurred_at="yesterday")
    parsed = _event("evt_b")

    result = reconcile(BOOKING, [unparsable, parsed])

    assert result.outcomes == {"evt_b": Outcome.APPLIED, "evt_a": Outcome.OVERPAYMENT}
    (flag,) = result.flags
    assert "time gap unknown" in flag.details


# Installments and derived status.


def test_reconcile_confirms_installments_that_sum_to_the_total() -> None:
    first = _event("evt_1", amount_usd_cents=140000)
    second = _event("evt_2", amount_usd_cents=200000, occurred_at="2026-12-12T00:00Z")

    result = reconcile(BOOKING, [first, second])

    assert result.outcomes == {"evt_1": Outcome.APPLIED, "evt_2": Outcome.APPLIED}
    assert result.status == "confirmed"
    assert result.flags == ()


def test_reconcile_status_cancelled_wins() -> None:
    cancelled = replace(BOOKING, source_status="cancelled")

    assert reconcile(cancelled, []).status == "cancelled"


def test_reconcile_status_keeps_source_status_without_valid_amount() -> None:
    no_amount = replace(BOOKING, amount_usd_cents=None)

    assert reconcile(no_amount, [_event()]).status == "pending_payment"


def test_reconcile_status_partially_paid_flags_partial_payment() -> None:
    result = reconcile(BOOKING, [_event(amount_usd_cents=120000)])

    assert result.status == "partially_paid"
    (flag,) = result.flags
    assert (flag.entity_type, flag.entity_ref, flag.reason_code) == (
        EntityType.BOOKING,
        "R-1",
        ReasonCode.PARTIAL_PAYMENT,
    )
    assert flag.details == "Paid $1,200.00 of $3,400.00; $2,200.00 outstanding."


def test_reconcile_status_keeps_source_status_with_nothing_applied() -> None:
    confirmed = replace(BOOKING, source_status="confirmed")

    assert reconcile(confirmed, []).status == "confirmed"
    assert reconcile(BOOKING, [_event(provider_status="rejected")]).status == (
        "pending_payment"
    )


# Preparation and conflicts.


def test_prepare_payment_event_normalizes_amount_to_cents() -> None:
    row = PaymentEventRow(
        event_id="evt_1",
        booking_id="R-1",
        amount_raw=Decimal("4200.50"),
        provider_status="approved",
        occurred_at="2026-12-10T14:02:11Z",
        raw_json="{}",
    )

    assert prepare_payment_event(row).amount_usd_cents == 420050
    assert (
        prepare_payment_event(replace(row, amount_raw=-6100)).amount_usd_cents is None
    )
    assert prepare_payment_event(replace(row, amount_raw=None)).amount_usd_cents is None


def test_event_id_conflict_flag_names_the_event() -> None:
    flag = event_id_conflict_flag("evt_2")

    assert (flag.entity_type, flag.entity_ref, flag.reason_code) == (
        EntityType.PAYMENT_EVENT,
        "evt_2",
        ReasonCode.EVENT_ID_CONFLICT,
    )
