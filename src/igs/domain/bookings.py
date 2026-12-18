"""Stage 1 rules: dedupe booking rows and prepare each booking (spec §7.3). Pure."""

from dataclasses import dataclass, fields

from igs.domain.models import (
    Booking,
    BookingRow,
    Customer,
    EntityType,
    PreparedBooking,
    ReasonCode,
    ReviewFlag,
    SourceStatus,
)
from igs.domain.normalize import (
    customer_key,
    normalize_amount,
    normalize_date,
    normalize_email,
    normalize_name,
    normalize_phone,
)

ROW_FIELDS = tuple(field.name for field in fields(BookingRow))


@dataclass(frozen=True)
class DedupeResult:
    rows: list[BookingRow]
    duplicate_rows: int
    flags: list[ReviewFlag]


def dedupe_rows(rows: list[BookingRow]) -> DedupeResult:
    """Keep the first row per booking_id, in file order.

    Identical repeats are counted and dropped. Repeats with different content are
    dropped too, and their booking is flagged `conflicting_duplicate_row`.
    """
    first_rows: dict[str, BookingRow] = {}
    conflicts: dict[str, list[BookingRow]] = {}
    duplicate_rows = 0
    for row in rows:
        first = first_rows.get(row.booking_id)
        if first is None:
            first_rows[row.booking_id] = row
        elif row == first:
            duplicate_rows += 1
        else:
            conflicts.setdefault(row.booking_id, []).append(row)

    flags = [
        _conflict_flag(first_rows[booking_id], repeats)
        for booking_id, repeats in conflicts.items()
    ]
    return DedupeResult(list(first_rows.values()), duplicate_rows, flags)


def prepare_booking(row: BookingRow) -> PreparedBooking:
    """Normalize a row into a booking, its customer and the flags it raises."""
    email_norm = normalize_email(row.email)
    phone_norm = normalize_phone(row.phone)
    amount_usd_cents = normalize_amount(row.amount_raw)
    trip_date = normalize_date(row.trip_date)
    dedup_key = customer_key(email_norm, phone_norm)

    booking = Booking(
        booking_id=row.booking_id,
        name_raw=row.name,
        trip=row.trip,
        trip_date=trip_date,
        amount_usd_cents=amount_usd_cents,
        amount_raw=row.amount_raw,
        source_status=row.source_status,
    )
    customer = None
    if dedup_key is not None:
        customer = Customer(
            dedup_key=dedup_key,
            name=normalize_name(row.name),
            email_raw=row.email,
            email_norm=email_norm,
            phone_norm=phone_norm,
        )

    details: list[tuple[ReasonCode, str]] = []
    if email_norm is None:
        problem = "missing" if not row.email.strip() else "malformed"
        outcome = (
            "customer keyed by phone" if phone_norm else "no phone to key the customer"
        )
        details.append((ReasonCode.INVALID_EMAIL, f"Email is {problem}; {outcome}."))
    if dedup_key is None:
        details.append(
            (
                ReasonCode.UNIDENTIFIABLE_CUSTOMER,
                "No valid email or phone; booking stored without a customer.",
            )
        )
    if amount_usd_cents is None:
        details.append((ReasonCode.INVALID_AMOUNT, _amount_details(row.amount_raw)))
    if trip_date is None:
        details.append((ReasonCode.INVALID_DATE, _date_details(row.trip_date)))
    if row.source_status not in SourceStatus:
        details.append(
            (
                ReasonCode.INVALID_SOURCE_STATUS,
                f"Source status '{row.source_status}' is not confirmed,"
                " pending_payment or cancelled.",
            )
        )

    flags = tuple(
        ReviewFlag(EntityType.BOOKING, row.booking_id, reason_code, text)
        for reason_code, text in details
    )
    return PreparedBooking(booking, customer, flags)


def _conflict_flag(first: BookingRow, repeats: list[BookingRow]) -> ReviewFlag:
    differing = [
        name
        for name in ROW_FIELDS
        if any(getattr(repeat, name) != getattr(first, name) for repeat in repeats)
    ]
    count = len(repeats)
    noun = "row repeats" if count == 1 else "rows repeat"
    return ReviewFlag(
        EntityType.BOOKING,
        first.booking_id,
        ReasonCode.CONFLICTING_DUPLICATE_ROW,
        f"{count} later {noun} this booking_id with different"
        f" {', '.join(differing)}; the first row was kept.",
    )


def _amount_details(raw: str) -> str:
    if not raw.strip():
        return "Amount is missing."
    return f"Amount '{raw}' is not a positive USD amount with at most 2 decimals."


def _date_details(raw: str) -> str:
    if not raw.strip():
        return "Trip date is missing."
    return f"Trip date '{raw}' is not YYYY-MM-DD or DD/MM/YYYY."
