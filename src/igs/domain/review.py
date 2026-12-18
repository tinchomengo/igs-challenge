"""Message review policy (spec §7.5). Pure.

Each rule looks only at a classification and returns a RuleHit or None.
`review_message` turns the hits into review items for one message, adding the
classifier's reason and the booking's ledger facts. The message text itself is
never copied into the details (NFR-5).
"""

from collections.abc import Callable
from dataclasses import dataclass

from igs.domain.models import (
    BookingContext,
    Category,
    Classification,
    EntityType,
    Outcome,
    ReasonCode,
    ReviewFlag,
)
from igs.domain.payments import format_usd

CONFIDENCE_THRESHOLD = 0.75
SENSITIVE_CATEGORIES = frozenset({Category.PAYMENT_ISSUE, Category.CANCELLATION})


@dataclass(frozen=True)
class RuleHit:
    """A rule that fired: its reason code and the start of the details."""

    reason_code: ReasonCode
    details: str


def check_low_confidence(classification: Classification) -> RuleHit | None:
    """AI uncertainty: the classifier isn't sure enough."""
    if classification.confidence >= CONFIDENCE_THRESHOLD:
        return None
    return RuleHit(
        ReasonCode.LOW_CONFIDENCE,
        f"Confidence {classification.confidence:.2f} is below"
        f" {CONFIDENCE_THRESHOLD:.2f}.",
    )


def check_multiple_intents(classification: Classification) -> RuleHit | None:
    """AI uncertainty: more than one intent, so one answer may miss another."""
    if len(classification.intents) <= 1:
        return None
    intents = ", ".join(classification.intents)
    return RuleHit(ReasonCode.MULTIPLE_INTENTS, f"Intents: {intents}.")


def check_sensitive_category(classification: Classification) -> RuleHit | None:
    """Business policy: money and cancellations always go to a person.

    Any intent counts, not only the main category, so the rule doesn't depend
    on which intent a classifier picks as the main one.
    """
    sensitive = [i for i in classification.intents if i in SENSITIVE_CATEGORIES]
    if not sensitive:
        return None
    names = " and ".join(sensitive)
    return RuleHit(ReasonCode.SENSITIVE_CATEGORY, f"{names} always goes to a person.")


RULES: tuple[Callable[[Classification], RuleHit | None], ...] = (
    check_low_confidence,
    check_multiple_intents,
    check_sensitive_category,
)


def describe_booking_context(booking_id: str, context: BookingContext | None) -> str:
    """One line of ledger facts, for example
    `R-1005: source pending_payment, status confirmed, paid $3,900.00 of
    $3,900.00, events: evt_002 applied`.
    """
    if context is None:
        return f"{booking_id}: no booking"
    paid = sum(
        event.amount_usd_cents or 0
        for event in context.events
        if event.outcome == Outcome.APPLIED
    )
    if context.events:
        events = "events: " + ", ".join(
            f"{event.event_id} {event.outcome or 'not reconciled'}"
            for event in context.events
        )
    else:
        events = "0 payment events"
    return (
        f"{context.booking_id}: source {context.source_status},"
        f" status {context.status},"
        f" paid {format_usd(paid)} of {format_usd(context.amount_usd_cents)},"
        f" {events}"
    )


def review_message(
    message_id: str, classification: Classification, booking_context: str
) -> tuple[ReviewFlag, ...]:
    """Run every rule and build one review item per hit for this message."""
    flags: list[ReviewFlag] = []
    for rule in RULES:
        hit = rule(classification)
        if hit is None:
            continue
        details = (
            f"{hit.details} Classified as {classification.category}:"
            f" {classification.reason} Booking {booking_context}."
        )
        flags.append(
            ReviewFlag(EntityType.MESSAGE, message_id, hit.reason_code, details)
        )
    return tuple(flags)
