from dataclasses import replace

import pytest

from igs.domain.models import (
    BookingContext,
    Category,
    Classification,
    EntityType,
    EventOutcome,
    ReasonCode,
)
from igs.domain.review import (
    RuleHit,
    check_low_confidence,
    check_multiple_intents,
    check_sensitive_category,
    describe_booking_context,
    review_message,
)

TRIP = Classification(
    category=Category.TRIP_INQUIRY,
    intents=(Category.TRIP_INQUIRY,),
    confidence=0.9,
    reason="Asks what the package includes.",
)


@pytest.mark.parametrize(
    ("confidence", "fires"), [(0.74, True), (0.75, False), (0.4, True), (1.0, False)]
)
def test_check_low_confidence_fires_below_threshold(
    confidence: float, fires: bool
) -> None:
    hit = check_low_confidence(replace(TRIP, confidence=confidence))

    assert (hit is not None) == fires
    if hit is not None:
        assert hit.reason_code == ReasonCode.LOW_CONFIDENCE
        assert f"{confidence:.2f}" in hit.details


def test_check_multiple_intents_fires_on_two_intents() -> None:
    classification = replace(
        TRIP,
        category=Category.PAYMENT_ISSUE,
        intents=(Category.PAYMENT_ISSUE, Category.BOOKING_CHANGE),
    )

    assert check_multiple_intents(classification) == RuleHit(
        ReasonCode.MULTIPLE_INTENTS, "Intents: payment_issue, booking_change."
    )
    assert check_multiple_intents(TRIP) is None


@pytest.mark.parametrize("category", [Category.PAYMENT_ISSUE, Category.CANCELLATION])
def test_check_sensitive_category_fires_on_main_category(category: Category) -> None:
    hit = check_sensitive_category(
        replace(TRIP, category=category, intents=(category,))
    )

    assert hit is not None
    assert hit.reason_code == ReasonCode.SENSITIVE_CATEGORY
    assert category in hit.details


def test_check_sensitive_category_fires_on_secondary_intent() -> None:
    classification = replace(
        TRIP,
        category=Category.BOOKING_CHANGE,
        intents=(Category.BOOKING_CHANGE, Category.CANCELLATION),
    )

    hit = check_sensitive_category(classification)

    assert hit is not None
    assert "cancellation" in hit.details


def test_check_sensitive_category_ignores_other_categories() -> None:
    assert check_sensitive_category(TRIP) is None


def test_describe_booking_context_lists_events_and_applied_total() -> None:
    context = BookingContext(
        booking_id="R-1005",
        source_status="pending_payment",
        status="confirmed",
        amount_usd_cents=390000,
        events=(
            EventOutcome("evt_002", 390000, "applied"),
            EventOutcome("evt_008", 390000, "overpayment"),
        ),
    )

    assert describe_booking_context("R-1005", context) == (
        "R-1005: source pending_payment, status confirmed,"
        " paid $3,900.00 of $3,900.00, events: evt_002 applied, evt_008 overpayment"
    )


def test_describe_booking_context_without_events() -> None:
    context = BookingContext("R-1017", "confirmed", "confirmed", 520000, ())

    assert describe_booking_context("R-1017", context) == (
        "R-1017: source confirmed, status confirmed,"
        " paid $0.00 of $5,200.00, 0 payment events"
    )


def test_describe_booking_context_with_invalid_amount() -> None:
    context = BookingContext("R-1008", "pending_payment", "pending_payment", None, ())

    assert "paid $0.00 of an invalid amount" in describe_booking_context(
        "R-1008", context
    )


def test_describe_booking_context_without_booking() -> None:
    assert describe_booking_context("R-9999", None) == "R-9999: no booking"


def test_review_message_builds_one_flag_per_hit_with_reason_and_context() -> None:
    classification = Classification(
        category=Category.PAYMENT_ISSUE,
        intents=(Category.PAYMENT_ISSUE, Category.BOOKING_CHANGE),
        confidence=0.5,
        reason="Asks to pay in installments.",
    )

    flags = review_message("M-06", classification, "R-1015: no booking")

    assert [flag.reason_code for flag in flags] == [
        ReasonCode.LOW_CONFIDENCE,
        ReasonCode.MULTIPLE_INTENTS,
        ReasonCode.SENSITIVE_CATEGORY,
    ]
    for flag in flags:
        assert flag.entity_type == EntityType.MESSAGE
        assert flag.entity_ref == "M-06"
        assert "Asks to pay in installments." in flag.details
        assert "R-1015: no booking" in flag.details


def test_review_message_returns_nothing_for_a_confident_plain_message() -> None:
    assert review_message("M-03", TRIP, "R-1004: no booking") == ()
