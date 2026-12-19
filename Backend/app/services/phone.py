"""Phone number normalization."""

from __future__ import annotations

import re

_SEPARATORS = re.compile(r"[\s().\-]+")


def normalize_phone(value: str) -> str:
    """Return the number in E.164 form. Ten-digit numbers are treated as US/Canada.

    Raises ValueError when the text is not a usable phone number.
    """
    compact = _SEPARATORS.sub("", value.strip())
    if compact.startswith("00"):
        compact = f"+{compact[2:]}"
    if re.fullmatch(r"\+[1-9]\d{7,14}", compact):
        return compact
    if re.fullmatch(r"[2-9]\d{9}", compact):
        return f"+1{compact}"
    if re.fullmatch(r"1[2-9]\d{9}", compact):
        return f"+{compact}"
    raise ValueError("Enter a phone number with its country code, such as +14155550100.")


def try_normalize_phone(value: str | None) -> str | None:
    """Return the E.164 number, or None when the text is missing or invalid."""
    if not value:
        return None
    try:
        return normalize_phone(value)
    except ValueError:
        return None
