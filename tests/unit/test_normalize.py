from decimal import Decimal

import pytest

from igs.domain.normalize import (
    customer_key,
    normalize_amount,
    normalize_date,
    normalize_email,
    normalize_name,
    normalize_phone,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("lucas.fernandez@gmail.com", "lucas.fernandez@gmail.com"),
        ("Lucas.Fernandez@Gmail.com ", "lucas.fernandez@gmail.com"),
        ("MARTINA.GOMEZ@HOTMAIL.COM", "martina.gomez@hotmail.com"),
    ],
)
def test_normalize_email_trims_and_lowercases(raw: str, expected: str) -> None:
    assert normalize_email(raw) == expected


@pytest.mark.parametrize(
    "raw", ["", "   ", "federico.castro@gmail", "a b@x.com", "no-at-sign.com"]
)
def test_normalize_email_rejects_invalid(raw: str) -> None:
    assert normalize_email(raw) is None


def test_normalize_phone_keeps_digits_only() -> None:
    assert normalize_phone("+54 9 11 5555-1201") == "5491155551201"


@pytest.mark.parametrize("raw", ["", "  ", "--"])
def test_normalize_phone_returns_none_without_digits(raw: str) -> None:
    assert normalize_phone(raw) is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2027-05-29", "2027-05-29"),
        ("23/05/2027", "2027-05-23"),
        (" 2027-05-29 ", "2027-05-29"),
    ],
)
def test_normalize_date_returns_iso(raw: str, expected: str) -> None:
    assert normalize_date(raw) == expected


@pytest.mark.parametrize(
    "raw", ["", "2027/05/23", "31/02/2027", "2027-13-01", "05/23/2027", "abc"]
)
def test_normalize_date_rejects_invalid(raw: str) -> None:
    assert normalize_date(raw) is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (4200, 420000),
        ("4200", 420000),
        ("4200.50", 420050),
        (Decimal("4200.50"), 420050),
        ("4200.500", 420050),
    ],
)
def test_normalize_amount_returns_cents(
    raw: str | int | Decimal, expected: int
) -> None:
    assert normalize_amount(raw) == expected


@pytest.mark.parametrize(
    "raw", ["-6100", "", "4200.505", "abc", "0", "NaN", "Infinity", "4,200"]
)
def test_normalize_amount_rejects_invalid(raw: str) -> None:
    assert normalize_amount(raw) is None


def test_normalize_name_strips_and_collapses_whitespace() -> None:
    assert normalize_name("  lucas   fernandez ") == "lucas fernandez"


def test_customer_key_prefers_email() -> None:
    assert customer_key("a@b.com", "5491155551201") == "email:a@b.com"


def test_customer_key_falls_back_to_phone() -> None:
    assert customer_key(None, "5491155551214") == "phone:5491155551214"


def test_customer_key_returns_none_without_email_or_phone() -> None:
    assert customer_key(None, None) is None
