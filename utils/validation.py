"""Reusable input validation helpers for forms and service layers."""

from __future__ import annotations

import re

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_REGEX = re.compile(r"^[0-9+\-\s()]{7,20}$")


def validate_required_text(value: str | None, field_name: str) -> str | None:
    """Return an error message if a required text field is blank."""
    if not value or not str(value).strip():
        return f"{field_name} is required."
    return None


def validate_positive_number(
    value: float | int | None, field_name: str, allow_zero: bool = False
) -> str | None:
    """Return an error message if a numeric field is invalid or out of range."""
    if value is None:
        return f"{field_name} is required."
    try:
        num = float(value)
    except (TypeError, ValueError):
        return f"{field_name} must be a valid number."
    if allow_zero and num < 0:
        return f"{field_name} cannot be negative."
    if not allow_zero and num <= 0:
        return f"{field_name} must be greater than zero."
    return None


def validate_email(email: str | None, required: bool = False) -> str | None:
    """Validate an email address string."""
    cleaned = (email or "").strip()
    if not cleaned:
        return "Email is required." if required else None
    if not EMAIL_REGEX.match(cleaned):
        return "Please enter a valid email address."
    return None


def validate_phone(phone: str | None, required: bool = True) -> str | None:
    """Validate a phone number string."""
    cleaned = (phone or "").strip()
    if not cleaned:
        return "Phone number is required." if required else None
    if not PHONE_REGEX.match(cleaned):
        return "Please enter a valid phone number (7–20 digits/symbols)."
    return None
