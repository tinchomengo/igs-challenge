"""Read the input files and map Spanish names and values to English (spec §7.1).

Sources return raw strings; normalization happens in the domain.
"""

import csv
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

from igs.domain.models import (
    BookingRow,
    MessageRow,
    PaymentEventRow,
    ProviderStatus,
    SourceStatus,
)

SOURCE_STATUS_BY_SPANISH = {
    "confirmada": SourceStatus.CONFIRMED.value,
    "pendiente_pago": SourceStatus.PENDING_PAYMENT.value,
    "cancelada": SourceStatus.CANCELLED.value,
}
PROVIDER_STATUS_BY_SPANISH = {
    "aprobado": ProviderStatus.APPROVED.value,
    "rechazado": ProviderStatus.REJECTED.value,
    "pendiente": ProviderStatus.PENDING.value,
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


def read_payment_events(path: str | Path) -> list[PaymentEventRow]:
    """Read every payment event, in file order, repeated deliveries included.

    Numbers are parsed with `parse_float=Decimal`, so no float is ever created.
    """
    with Path(path).open(encoding="utf-8") as file:
        objects: list[dict[str, Any]] = json.load(file, parse_float=Decimal)
    return [_parse_payment_event(obj) for obj in objects]


def _parse_payment_event(obj: dict[str, Any]) -> PaymentEventRow:
    status = str(obj["estado"])
    amount = obj.get("monto_usd")
    is_amount_value = isinstance(amount, str | int | Decimal) and not isinstance(
        amount, bool
    )
    return PaymentEventRow(
        event_id=str(obj["evento_id"]),
        booking_id=str(obj["reserva_id"]),
        amount_raw=amount if is_amount_value else None,
        provider_status=PROVIDER_STATUS_BY_SPANISH.get(status, status),
        occurred_at=str(obj["fecha"]),
        raw_json=json.dumps(obj, sort_keys=True, default=str),
    )


def read_messages(path: str | Path) -> list[MessageRow]:
    """Read every customer message, in file order."""
    with Path(path).open(encoding="utf-8-sig", newline="") as file:
        return [
            MessageRow(
                message_id=row["mensaje_id"],
                booking_id=row["reserva_id"],
                text=row["mensaje"],
            )
            for row in csv.DictReader(file, restval="")
        ]
