"""Canonical forms used for matching. Raw values are always stored as received."""

from __future__ import annotations

import re
import unicodedata
from typing import Any

import phonenumbers

PHONE, EMAIL, IM = "PHONE", "EMAIL", "IM"
_NON_DIGITS = re.compile(r"\D")


def is_blank(value: Any) -> bool:
    """Whether a value carries no information for merging and matching.

    None, empty or whitespace-only strings and empty collections are blank.
    0 and False are real values: a zero amount or an explicit "no" must not be overwritten.
    """
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, list | tuple | dict | set):
        return len(value) == 0
    return False


def normalize_phone(raw: str, default_region: str | None = None) -> str:
    """E.164 when the number can be parsed, otherwise its digits (still format-insensitive)."""
    candidate = raw.strip()
    region = None if candidate.startswith("+") else default_region
    try:
        parsed = phonenumbers.parse(candidate, region)
    except phonenumbers.NumberParseException:
        parsed = None
    if parsed is not None and phonenumbers.is_possible_number(parsed):
        return str(phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164))
    digits = _NON_DIGITS.sub("", candidate)
    return f"+{digits}" if candidate.startswith("+") else digits


def normalize_email(raw: str) -> str:
    return unicodedata.normalize("NFKC", raw).strip().casefold()


def normalize_im(raw: str) -> str:
    return unicodedata.normalize("NFKC", raw).strip().casefold().lstrip("@")


def normalize_communication(comm_type: str, raw: str, default_region: str | None = None) -> str:
    if comm_type == PHONE:
        return normalize_phone(raw, default_region)
    if comm_type == EMAIL:
        return normalize_email(raw)
    return normalize_im(raw)


def normalize_identifier(value: Any) -> str | None:
    """Payment and similar IDs: trimmed, case preserved (provider IDs are case-sensitive)."""
    if is_blank(value):
        return None
    return str(value).strip()


def normalize_person_name(value: str | None) -> str:
    if not value:
        return ""
    text = unicodedata.normalize("NFKD", value)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " ".join(text.casefold().split())
