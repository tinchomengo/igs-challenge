from igs.domain.models import BOOKING_STAGE_CODES, RECONCILE_CODES, ReasonCode

NEVER_AUTO_CLOSED = {
    ReasonCode.EVENT_ID_CONFLICT,
    ReasonCode.LOW_CONFIDENCE,
    ReasonCode.MULTIPLE_INTENTS,
    ReasonCode.SENSITIVE_CATEGORY,
}


def test_auto_closable_code_sets_exclude_event_id_conflict_and_message_codes() -> None:
    assert not BOOKING_STAGE_CODES & RECONCILE_CODES
    assert not (BOOKING_STAGE_CODES | RECONCILE_CODES) & NEVER_AUTO_CLOSED
    # Every code is placed on purpose: a new one must join a set or this list.
    assert BOOKING_STAGE_CODES | RECONCILE_CODES | NEVER_AUTO_CLOSED == set(ReasonCode)
