"""Formatting and general helper functions."""

from __future__ import annotations

from datetime import date, datetime

from config import get_currency_symbol


def format_currency(amount: float | int | None) -> str:
    """Format a numeric amount with the configured currency symbol."""
    symbol = get_currency_symbol()
    value = float(amount or 0)
    if value.is_integer():
        return f"{symbol}{int(value):,}"
    return f"{symbol}{value:,.2f}"


def current_billing_month() -> str:
    """Return the current year-month string in YYYY-MM format."""
    return date.today().strftime("%Y-%m")


def current_month_label() -> str:
    """Return a human-readable label for the current month (e.g. 'November 2026')."""
    return date.today().strftime("%B %Y")


def format_date_display(value: str | None) -> str:
    """Convert an ISO date/timestamp string into a clean readable string."""
    if not value:
        return "—"
    raw = str(value).strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            parsed = datetime.strptime(raw[:19], fmt)
            return parsed.strftime("%d %b %Y")
        except ValueError:
            continue
    return raw


def generate_next_code(prefix: str, table: str, column: str) -> str:
    """Generate the next sequential human-readable code (e.g., PG-T001, MNT-001, CMP-001)."""
    from database import fetch_one

    row = fetch_one(f"SELECT MAX(id) AS max_id FROM {table};")
    next_num = int((row or {}).get("max_id") or 0) + 1
    while True:
        code = f"{prefix}{next_num:03d}"
        exists = fetch_one(f"SELECT 1 FROM {table} WHERE {column} = ?;", (code,))
        if not exists:
            return code
        next_num += 1
