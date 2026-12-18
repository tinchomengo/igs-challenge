"""Pure normalizers for raw input values (spec §7.2). No I/O."""

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation

EMAIL_PATTERN = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
ISO_DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")
DMY_DATE_PATTERN = re.compile(r"\d{2}/\d{2}/\d{4}")
NON_DIGITS_PATTERN = re.compile(r"\D")
CENT = Decimal("0.01")


def normalize_email(raw: str) -> str | None:
    """Return the trimmed, lowercased email if it looks valid, else None."""
    email = raw.strip().lower()
    return email if EMAIL_PATTERN.fullmatch(email) else None


def normalize_phone(raw: str) -> str | None:
    """Return the digits of the phone number, or None if there are none."""
    digits = NON_DIGITS_PATTERN.sub("", raw)
    return digits or None


def normalize_date(raw: str) -> str | None:
    """Accept YYYY-MM-DD or DD/MM/YYYY and return an ISO date, else None."""
    value = raw.strip()
    if ISO_DATE_PATTERN.fullmatch(value):
        date_format = "%Y-%m-%d"
    elif DMY_DATE_PATTERN.fullmatch(value):
        date_format = "%d/%m/%Y"
    else:
        return None
    try:
        return datetime.strptime(value, date_format).date().isoformat()
    except ValueError:
        return None


def normalize_amount(raw: str | int | Decimal) -> int | None:
    """Return a positive USD amount in integer cents, else None.

    Never guesses: negative, zero, non-numeric or sub-cent values give None.
    """
    try:
        amount = Decimal(str(raw))
        if not amount.is_finite() or amount <= 0:
            return None
        cents = amount.quantize(CENT)
    except InvalidOperation:
        return None
    if cents != amount:
        return None
    return int(cents * 100)


def normalize_name(raw: str) -> str:
    """Strip and collapse whitespace."""
    return " ".join(raw.split())


def customer_key(email_norm: str | None, phone_norm: str | None) -> str | None:
    """Return the customer dedup key from already-normalized values."""
    if email_norm:
        return f"email:{email_norm}"
    if phone_norm:
        return f"phone:{phone_norm}"
    return None
