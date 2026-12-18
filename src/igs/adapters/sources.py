"""Read the input files and map Spanish names and values to English (spec §7.1).

Sources return raw strings; normalization happens in the domain.
"""

import csv
from pathlib import Path

from igs.domain.models import BookingRow, SourceStatus

SOURCE_STATUS_BY_SPANISH = {
    "confirmada": SourceStatus.CONFIRMED.value,
    "pendiente_pago": SourceStatus.PENDING_PAYMENT.value,
    "cancelada": SourceStatus.CANCELLED.value,
}


def read_bookings(path: str | Path) -> list[BookingRow]:
    """Read every row of the bookings sheet, in file order, duplicates included."""
    with Path(path).open(encoding="utf-8-sig", newline="") as file:
        return [_parse_booking_row(row) for row in csv.DictReader(file, restval="")]


def _parse_booking_row(row: dict[str, str]) -> BookingRow:
    status = row["estado"]
    return BookingRow(
        booking_id=row["reserva_id"],
        name=row["nombre"],
        email=row["email"],
        phone=row["telefono"],
        trip=row["viaje"],
        trip_date=row["fecha_viaje"],
        amount_raw=row["monto_usd"],
        source_status=SOURCE_STATUS_BY_SPANISH.get(status, status),
    )
