import json
from decimal import Decimal
from pathlib import Path

from igs.adapters.sources import read_messages, read_payment_events
from igs.domain.models import MessageRow


def test_read_payment_events_maps_fields_without_floats(tmp_path: Path) -> None:
    path = tmp_path / "events.json"
    path.write_text(
        '[{"fecha": "2026-12-10T14:02:11Z", "evento_id": "evt_1",'
        ' "reserva_id": "R-1", "monto_usd": 4200.50, "estado": "aprobado"},'
        ' {"evento_id": "evt_2", "reserva_id": "R-2", "monto_usd": null,'
        ' "estado": "reembolsado", "fecha": "2026-12-11T00:00:00Z"}]',
        encoding="utf-8",
    )

    first, second = read_payment_events(path)

    assert first.event_id == "evt_1"
    assert first.booking_id == "R-1"
    assert first.amount_raw == Decimal("4200.50")
    assert isinstance(first.amount_raw, Decimal)
    assert first.provider_status == "approved"
    assert first.occurred_at == "2026-12-10T14:02:11Z"
    assert list(json.loads(first.raw_json)) == sorted(json.loads(first.raw_json))
    assert second.amount_raw is None
    assert second.provider_status == "reembolsado"


def test_read_messages_maps_fields(tmp_path: Path) -> None:
    path = tmp_path / "messages.csv"
    path.write_text(
        'mensaje_id,reserva_id,mensaje\nM-01,R-1001,"Hola, ¿se puede?"\n',
        encoding="utf-8",
    )

    assert read_messages(path) == [
        MessageRow(message_id="M-01", booking_id="R-1001", text="Hola, ¿se puede?")
    ]
