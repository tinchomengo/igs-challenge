from dataclasses import replace

from igs.domain.bookings import dedupe_rows, prepare_booking
from igs.domain.models import BookingRow, EntityType, ReasonCode, ReviewFlag

CLEAN_ROW = BookingRow(
    booking_id="R-1",
    name="  Lucas   Fernández ",
    email="Lucas.Fernandez@Gmail.com ",
    phone="+54 9 11 5555-1201",
    trip="Final NBA 2027 - Partido 1",
    trip_date="2027-06-04",
    amount_raw="3900",
    source_status="pending_payment",
)


def _reason_codes(row: BookingRow) -> list[ReasonCode]:
    return [flag.reason_code for flag in prepare_booking(row).flags]


def _details(row: BookingRow, reason_code: ReasonCode) -> str:
    (flag,) = [f for f in prepare_booking(row).flags if f.reason_code == reason_code]
    return flag.details


def test_dedupe_rows_counts_and_drops_identical_repeat() -> None:
    other = replace(CLEAN_ROW, booking_id="R-2")

    result = dedupe_rows([CLEAN_ROW, other, CLEAN_ROW])

    assert result.rows == [CLEAN_ROW, other]
    assert result.duplicate_rows == 1
    assert result.flags == []


def test_dedupe_rows_keeps_first_and_flags_different_repeat() -> None:
    repeat = replace(CLEAN_ROW, trip="Wimbledon 2027", amount_raw="3400")

    result = dedupe_rows([CLEAN_ROW, repeat])

    assert result.rows == [CLEAN_ROW]
    assert result.duplicate_rows == 0
    assert result.flags == [
        ReviewFlag(
            EntityType.BOOKING,
            "R-1",
            ReasonCode.CONFLICTING_DUPLICATE_ROW,
            "1 later row repeats this booking_id with different trip, amount_raw;"
            " the first row was kept.",
        )
    ]


def test_dedupe_rows_flags_each_booking_once_for_several_repeats() -> None:
    repeats = [replace(CLEAN_ROW, trip="A"), replace(CLEAN_ROW, amount_raw="1")]

    result = dedupe_rows([CLEAN_ROW, *repeats, CLEAN_ROW])

    assert result.duplicate_rows == 1
    (flag,) = result.flags
    assert flag.details == (
        "2 later rows repeat this booking_id with different trip, amount_raw;"
        " the first row was kept."
    )


def test_prepare_booking_normalizes_clean_row_without_flags() -> None:
    prepared = prepare_booking(replace(CLEAN_ROW, trip_date="04/06/2027"))

    assert prepared.flags == ()
    assert prepared.booking.trip_date == "2027-06-04"
    assert prepared.booking.amount_usd_cents == 390000
    assert prepared.booking.name_raw == CLEAN_ROW.name
    assert prepared.booking.amount_raw == "3900"
    assert prepared.customer is not None
    assert prepared.customer.dedup_key == "email:lucas.fernandez@gmail.com"
    assert prepared.customer.name == "Lucas Fernández"
    assert prepared.customer.email_raw == CLEAN_ROW.email
    assert prepared.customer.phone_norm == "5491155551201"


def test_prepare_booking_flags_missing_email_and_keys_by_phone() -> None:
    row = replace(CLEAN_ROW, email="")

    prepared = prepare_booking(row)

    assert _reason_codes(row) == [ReasonCode.INVALID_EMAIL]
    assert _details(row, ReasonCode.INVALID_EMAIL) == (
        "Email is missing; customer keyed by phone."
    )
    assert prepared.customer is not None
    assert prepared.customer.dedup_key == "phone:5491155551201"


def test_prepare_booking_flags_malformed_email_without_echoing_it() -> None:
    row = replace(CLEAN_ROW, email="federico.castro@gmail")

    details = _details(row, ReasonCode.INVALID_EMAIL)

    assert details == "Email is malformed; customer keyed by phone."
    assert "federico" not in details


def test_prepare_booking_flags_missing_amount() -> None:
    row = replace(CLEAN_ROW, amount_raw="")

    assert _reason_codes(row) == [ReasonCode.INVALID_AMOUNT]
    assert _details(row, ReasonCode.INVALID_AMOUNT) == "Amount is missing."
    assert prepare_booking(row).booking.amount_usd_cents is None


def test_prepare_booking_flags_negative_amount_with_raw_value() -> None:
    row = replace(CLEAN_ROW, amount_raw="-6100")

    assert _details(row, ReasonCode.INVALID_AMOUNT) == (
        "Amount '-6100' is not a positive USD amount with at most 2 decimals."
    )
    assert prepare_booking(row).booking.amount_usd_cents is None


def test_prepare_booking_flags_invalid_date() -> None:
    row = replace(CLEAN_ROW, trip_date="2027/06/04")

    assert _reason_codes(row) == [ReasonCode.INVALID_DATE]
    assert _details(row, ReasonCode.INVALID_DATE) == (
        "Trip date '2027/06/04' is not YYYY-MM-DD or DD/MM/YYYY."
    )
    assert prepare_booking(row).booking.trip_date is None


def test_prepare_booking_flags_missing_date() -> None:
    row = replace(CLEAN_ROW, trip_date="")

    assert _details(row, ReasonCode.INVALID_DATE) == "Trip date is missing."


def test_prepare_booking_flags_invalid_source_status_and_keeps_it() -> None:
    row = replace(CLEAN_ROW, source_status="reembolsada")

    assert _reason_codes(row) == [ReasonCode.INVALID_SOURCE_STATUS]
    assert _details(row, ReasonCode.INVALID_SOURCE_STATUS) == (
        "Source status 'reembolsada' is not confirmed, pending_payment or cancelled."
    )
    assert prepare_booking(row).booking.source_status == "reembolsada"


def test_prepare_booking_flags_unidentifiable_customer() -> None:
    row = replace(CLEAN_ROW, email="not-an-email", phone="")

    prepared = prepare_booking(row)

    assert prepared.customer is None
    assert _reason_codes(row) == [
        ReasonCode.INVALID_EMAIL,
        ReasonCode.UNIDENTIFIABLE_CUSTOMER,
    ]
    assert _details(row, ReasonCode.INVALID_EMAIL) == (
        "Email is malformed; no phone to key the customer."
    )
    assert _details(row, ReasonCode.UNIDENTIFIABLE_CUSTOMER) == (
        "No valid email or phone; booking stored without a customer."
    )
