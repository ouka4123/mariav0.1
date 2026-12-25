"""Shared phone normalisation + validation (Morocco + international fallback).

Moroccan numbers are accepted in local (``06 12 34 56 78``), ``+212`` and
``00212`` forms. Any other country's number passes when it has 8-15 digits
(optionally prefixed with ``+``). Spaces, dashes, dots, slashes and brackets
are stripped before validation; letters and other junk are rejected.
"""
import re

from django.core.exceptions import ValidationError

from apps.core.translation import translate

MOROCCAN_LOCAL_RE = re.compile(r"^0[5-7]\d{8}$")
MOROCCAN_INTL_RE = re.compile(r"^\+212[5-7]\d{8}$")
GENERIC_INTL_RE = re.compile(r"^\+?\d{8,15}$")
_SEPARATORS_RE = re.compile(r"[\s\-()./]+")


def normalize_phone(value):
    """Strip formatting and turn a leading ``00`` into ``+``."""
    if value is None:
        return ""
    cleaned = _SEPARATORS_RE.sub("", str(value).strip())
    if cleaned.startswith("00"):
        cleaned = "+" + cleaned[2:]
    return cleaned


def is_valid_phone(value):
    cleaned = normalize_phone(value)
    if not cleaned:
        return False
    if MOROCCAN_LOCAL_RE.match(cleaned) or MOROCCAN_INTL_RE.match(cleaned):
        return True
    return bool(GENERIC_INTL_RE.match(cleaned))


def validate_phone(value):
    """Django validator raising ``ValidationError`` for unusable numbers."""
    if not is_valid_phone(value):
        raise ValidationError(translate("Enter a valid phone number."))
