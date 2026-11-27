"""Service layer for Rent Billing, Verified Payments, Late Fees, and Receipts."""

from __future__ import annotations

import calendar
from datetime import date, datetime
from typing import Any

from database import fetch_all, fetch_one, get_connection, log_audit
from utils.helpers import current_billing_month, format_currency, format_date_display
from utils.validation import validate_positive_number

PAYMENT_METHODS = ["UPI", "Cash", "Bank Transfer", "Card", "Cheque", "Other"]
PAYMENT_STATUSES = ["Paid", "Partially Paid", "Pending", "Overdue"]


def _get_rent_rules() -> dict[str, Any]:
    """Read rent due day and late fee settings from app_settings."""
    rows = fetch_all("SELECT key, value FROM app_settings;")
    raw = {r["key"]: r["value"] for r in rows}
    return {
        "rent_due_day": max(1, min(28, int(raw.get("rent_due_day", "5") or 5))),
        "late_fee_amount": max(0.0, float(raw.get("late_fee_amount", "200") or 0)),
        "late_fee_grace_days": max(0, int(raw.get("late_fee_grace_days", "3") or 0)),
        "late_fee_type": raw.get("late_fee_type", "Flat") or "Flat",
    }


def _build_due_date(billing_month: str, due_day: int) -> str:
    year, month = map(int, billing_month.split("-"))
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(due_day, last_day)).isoformat()


def _calculate_late_fee_and_status(
    rent_amount: float,
    amount_paid: float,
    advance_applied: float,
    due_date_str: str,
    existing_late_fee: float,
    rules: dict[str, Any],
) -> tuple[float, str]:
    """Compute late fee and payment status without overwriting already-paid records."""
    paid_total = float(amount_paid) + float(advance_applied)
    base_due = float(rent_amount)

    # Check if fully paid including existing late fee
    if paid_total >= (base_due + float(existing_late_fee)) and (base_due + float(existing_late_fee)) > 0:
        return float(existing_late_fee), "Paid"
    if base_due == 0 and paid_total == 0:
        return 0.0, "Paid"

    try:
        due_dt = datetime.strptime(due_date_str[:10], "%Y-%m-%d").date()
    except ValueError:
        due_dt = date.today()

    days_late = (date.today() - due_dt).days
    late_fee = float(existing_late_fee)

    if days_late > int(rules["late_fee_grace_days"]):
        overdue_days = days_late - int(rules["late_fee_grace_days"])
        if rules["late_fee_type"] == "Per Day":
            computed_fee = round(float(rules["late_fee_amount"]) * overdue_days, 2)
        else:
            computed_fee = float(rules["late_fee_amount"])
        late_fee = max(late_fee, computed_fee)
        status = "Overdue" if paid_total < (base_due + late_fee) else "Paid"
    elif paid_total > 0:
        status = "Partially Paid"
    else:
        status = "Pending"

    return late_fee, status


def refresh_overdue_rent_records() -> None:
    """Recalculate overdue status and late fees for unpaid rent records."""
    rules = _get_rent_rules()
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT id, rent_amount, amount_paid, advance_applied, due_date, late_fee, status FROM rent_records WHERE status != 'Paid';"
        ).fetchall()
        for row in rows:
            late_fee, new_status = _calculate_late_fee_and_status(
                float(row["rent_amount"]),
                float(row["amount_paid"]),
                float(row["advance_applied"]),
                str(row["due_date"]),
                float(row["late_fee"]),
                rules,
            )
            if new_status != row["status"] or late_fee != float(row["late_fee"]):
                conn.execute(
                    """
                    UPDATE rent_records
                    SET late_fee = ?, status = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?;
                    """,
                    (late_fee, new_status, row["id"]),
                )


def generate_monthly_rent(
    billing_month: str | None = None,
    property_id: int | None = None,
    user_role: str = "Admin",
) -> dict[str, int]:
    """Generate monthly rent records for all active tenants (skipping existing ones)."""
    month = (billing_month or current_billing_month()).strip()
    try:
        datetime.strptime(month, "%Y-%m")
    except ValueError as exc:
        raise ValueError("Billing month must be in YYYY-MM format (e.g., 2026-11).") from exc

    rules = _get_rent_rules()
    due_date_str = _build_due_date(month, rules["rent_due_day"])

    clauses = ["status IN ('Active', 'Notice Period')"]
    params: list[Any] = []
    if property_id is not None:
        clauses.append("property_id = ?")
        params.append(property_id)

    tenants = fetch_all(
        f"SELECT id, property_id, room_id, rent_amount FROM tenants WHERE {' AND '.join(clauses)};",
        params,
    )

    created = 0
    skipped = 0
    with get_connection() as conn:
        for t in tenants:
            exists = conn.execute(
                "SELECT id FROM rent_records WHERE tenant_id = ? AND billing_month = ?;",
                (t["id"], month),
            ).fetchone()
            if exists:
                skipped += 1
                continue

            late_fee, status = _calculate_late_fee_and_status(
                float(t["rent_amount"]), 0.0, 0.0, due_date_str, 0.0, rules
            )
            conn.execute(
                """
                INSERT INTO rent_records (
                    tenant_id, property_id, room_id, billing_month, due_date,
                    rent_amount, amount_paid, advance_applied, late_fee, status
                )
                VALUES (?, ?, ?, ?, ?, ?, 0, 0, ?, ?);
                """,
                (
                    t["id"],
                    t["property_id"],
                    t["room_id"],
                    month,
                    due_date_str,
                    float(t["rent_amount"]),
                    late_fee,
                    status,
                ),
            )
            created += 1

    log_audit(
        "GENERATE_RENT",
        "rent_record",
        month,
        f"Generated {created} rent record(s), skipped {skipped}",
        user_role,
    )
    return {"created": created, "skipped": skipped}


def list_rent_records(
    billing_month: str = "",
    property_id: int | None = None,
    status: str = "",
    tenant_id: int | None = None,
) -> list[dict[str, Any]]:
    """List rent records with tenant/property/room info and calculated outstanding balance."""
    refresh_overdue_rent_records()
    clauses = ["1 = 1"]
    params: list[Any] = []

    if billing_month and billing_month != "All Months":
        clauses.append("rr.billing_month = ?")
        params.append(billing_month)
    if property_id is not None:
        clauses.append("rr.property_id = ?")
        params.append(property_id)
    if status and status != "All Statuses":
        clauses.append("rr.status = ?")
        params.append(status)
    if tenant_id is not None:
        clauses.append("rr.tenant_id = ?")
        params.append(tenant_id)

    where_sql = " AND ".join(clauses)
    return fetch_all(
        f"""
        SELECT
            rr.*,
            t.full_name AS tenant_name,
            t.tenant_code,
            t.phone AS tenant_phone,
            p.name AS property_name,
            COALESCE(r.room_number, 'Unassigned') AS room_number,
            (rr.rent_amount + rr.late_fee) AS total_due,
            (rr.amount_paid + rr.advance_applied) AS total_paid,
            CASE
                WHEN (rr.rent_amount + rr.late_fee - rr.amount_paid - rr.advance_applied) > 0
                THEN (rr.rent_amount + rr.late_fee - rr.amount_paid - rr.advance_applied)
                ELSE 0
            END AS pending_balance
        FROM rent_records rr
        JOIN tenants t ON t.id = rr.tenant_id
        JOIN properties p ON p.id = rr.property_id
        LEFT JOIN rooms r ON r.id = rr.room_id
        WHERE {where_sql}
        ORDER BY rr.billing_month DESC, p.name ASC, t.full_name ASC;
        """,
        params,
    )


def get_available_billing_months() -> list[str]:
    rows = fetch_all(
        "SELECT DISTINCT billing_month FROM rent_records ORDER BY billing_month DESC;"
    )
    months = [r["billing_month"] for r in rows]
    cur = current_billing_month()
    if cur not in months:
        months.insert(0, cur)
    return months


def record_payment(
    rent_record_id: int,
    amount: float,
    payment_date: str,
    payment_method: str = "UPI",
    reference_number: str = "",
    verified_by: str = "Admin",
    is_advance: bool = False,
    notes: str = "",
    user_role: str = "Admin",
    is_sample: int = 0,
) -> int:
    """Record a verified payment against a rent record and update balance/status atomically."""
    err = validate_positive_number(amount, "Payment Amount", allow_zero=False)
    if err:
        raise ValueError(err)

    pay_amt = round(float(amount), 2)
    rules = _get_rent_rules()

    with get_connection() as conn:
        rec = conn.execute(
            "SELECT * FROM rent_records WHERE id = ?;", (rent_record_id,)
        ).fetchone()
        if not rec:
            raise ValueError("Rent record not found.")

        total_due = float(rec["rent_amount"]) + float(rec["late_fee"])
        already_paid = float(rec["amount_paid"]) + float(rec["advance_applied"])
        remaining = round(max(total_due - already_paid, 0.0), 2)

        if not is_advance and remaining <= 0:
            raise ValueError("This rent record is already fully paid.")
        if not is_advance and pay_amt > remaining + 0.01:
            raise ValueError(
                f"Payment amount ({format_currency(pay_amt)}) exceeds pending balance ({format_currency(remaining)}). "
                "Enable 'Advance payment' if recording an overpayment."
            )

        cursor = conn.execute(
            """
            INSERT INTO payments (
                rent_record_id, tenant_id, amount, payment_date, payment_method,
                reference_number, is_advance, verified_by, notes, is_sample
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                rent_record_id,
                rec["tenant_id"],
                pay_amt,
                payment_date.strip() or date.today().isoformat(),
                payment_method.strip() or "UPI",
                reference_number.strip(),
                1 if is_advance else 0,
                verified_by.strip() or user_role,
                notes.strip(),
                is_sample,
            ),
        )
        payment_id = int(cursor.lastrowid)

        new_amount_paid = float(rec["amount_paid"]) + (0.0 if is_advance else pay_amt)
        new_advance = float(rec["advance_applied"]) + (pay_amt if is_advance else 0.0)
        new_late_fee, new_status = _calculate_late_fee_and_status(
            float(rec["rent_amount"]),
            new_amount_paid,
            new_advance,
            str(rec["due_date"]),
            float(rec["late_fee"]),
            rules,
        )

        conn.execute(
            """
            UPDATE rent_records
            SET amount_paid = ?, advance_applied = ?, late_fee = ?, status = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?;
            """,
            (new_amount_paid, new_advance, new_late_fee, new_status, rent_record_id),
        )

    log_audit(
        "RECORD_PAYMENT",
        "payment",
        payment_id,
        f"Recorded {format_currency(pay_amt)} via {payment_method} for rent_record_id={rent_record_id}",
        user_role,
    )
    return payment_id


def list_payments(
    property_id: int | None = None,
    billing_month: str = "",
    tenant_id: int | None = None,
) -> list[dict[str, Any]]:
    clauses = ["1 = 1"]
    params: list[Any] = []

    if property_id is not None:
        clauses.append("t.property_id = ?")
        params.append(property_id)
    if billing_month and billing_month != "All Months":
        clauses.append("rr.billing_month = ?")
        params.append(billing_month)
    if tenant_id is not None:
        clauses.append("pay.tenant_id = ?")
        params.append(tenant_id)

    where_sql = " AND ".join(clauses)
    return fetch_all(
        f"""
        SELECT
            pay.*,
            t.full_name AS tenant_name,
            t.tenant_code,
            p.name AS property_name,
            COALESCE(r.room_number, 'Unassigned') AS room_number,
            COALESCE(rr.billing_month, 'General') AS billing_month,
            COALESCE(rr.rent_amount, 0) AS rent_amount,
            COALESCE(rr.late_fee, 0) AS late_fee
        FROM payments pay
        JOIN tenants t ON t.id = pay.tenant_id
        JOIN properties p ON p.id = t.property_id
        LEFT JOIN rooms r ON r.id = t.room_id
        LEFT JOIN rent_records rr ON rr.id = pay.rent_record_id
        WHERE {where_sql}
        ORDER BY pay.payment_date DESC, pay.id DESC;
        """,
        params,
    )


def build_receipt_text(payment: dict[str, Any]) -> str:
    """Build a clean, printable plain-text payment receipt."""
    return "\n".join(
        [
            "============================================",
            "           PGmate AI - RENT RECEIPT         ",
            "============================================",
            f"Receipt No.     : RCP-{int(payment['id']):05d}",
            f"Payment Date    : {format_date_display(payment.get('payment_date'))}",
            f"Billing Month   : {payment.get('billing_month', '—')}",
            "--------------------------------------------",
            f"Tenant Name     : {payment.get('tenant_name', '—')} ({payment.get('tenant_code', '—')})",
            f"Property / Room : {payment.get('property_name', '—')} / Room {payment.get('room_number', '—')}",
            "--------------------------------------------",
            f"Amount Paid     : {format_currency(payment.get('amount'))}",
            f"Payment Mode    : {payment.get('payment_method', '—')}",
            f"Reference No.   : {payment.get('reference_number') or 'N/A'}",
            f"Advance Payment : {'Yes' if payment.get('is_advance') else 'No'}",
            f"Verified By     : {payment.get('verified_by') or 'Admin'}",
            f"Notes           : {payment.get('notes') or '—'}",
            "============================================",
            "Thank you for your payment!",
        ]
    )
