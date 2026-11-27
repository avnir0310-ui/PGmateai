"""Service layer for Rental Inquiries, lead pipeline, and conversion to Tenant."""

from __future__ import annotations

from datetime import date
from typing import Any

from database import execute_query, fetch_all, fetch_one, log_audit
from modules.tenant_service import create_tenant
from utils.validation import (
    validate_email,
    validate_phone,
    validate_positive_number,
    validate_required_text,
)

INQUIRY_STATUSES = [
    "New",
    "Contacted",
    "Visit Scheduled",
    "Interested",
    "Converted",
    "Lost",
    "Closed",
]

INQUIRY_SOURCES = [
    "Walk-in",
    "Phone Call",
    "WhatsApp",
    "Website",
    "Google Maps",
    "Referral",
    "Broker / Portal",
    "AI Assistant",
    "Other",
]


def list_inquiries(
    property_id: int | None = None,
    status: str = "",
    search: str = "",
) -> list[dict[str, Any]]:
    clauses = ["1 = 1"]
    params: list[Any] = []

    if property_id is not None:
        clauses.append("i.preferred_property_id = ?")
        params.append(property_id)
    if status and status != "All Statuses":
        clauses.append("i.status = ?")
        params.append(status)
    if search.strip():
        like = f"%{search.strip()}%"
        clauses.append("(i.name LIKE ? OR i.phone LIKE ? OR i.email LIKE ? OR i.notes LIKE ?)")
        params.extend([like, like, like, like])

    where_sql = " AND ".join(clauses)
    return fetch_all(
        f"""
        SELECT
            i.*,
            COALESCE(p.name, 'Any Property') AS preferred_property_name,
            t.tenant_code AS converted_tenant_code
        FROM inquiries i
        LEFT JOIN properties p ON p.id = i.preferred_property_id
        LEFT JOIN tenants t ON t.id = i.converted_tenant_id
        WHERE {where_sql}
        ORDER BY i.created_at DESC, i.id DESC;
        """,
        params,
    )


def get_inquiry(inquiry_id: int) -> dict[str, Any] | None:
    return fetch_one(
        """
        SELECT i.*, COALESCE(p.name, 'Any Property') AS preferred_property_name
        FROM inquiries i
        LEFT JOIN properties p ON p.id = i.preferred_property_id
        WHERE i.id = ?;
        """,
        (inquiry_id,),
    )


def get_pipeline_counts(property_id: int | None = None) -> dict[str, int]:
    """Return lead counts per pipeline stage."""
    clauses = "WHERE preferred_property_id = ?" if property_id is not None else ""
    params = (property_id,) if property_id is not None else ()
    rows = fetch_all(
        f"SELECT status, COUNT(*) AS cnt FROM inquiries {clauses} GROUP BY status;",
        params,
    )
    counts = {s: 0 for s in INQUIRY_STATUSES}
    for row in rows:
        counts[row["status"]] = int(row["cnt"])
    return counts


def create_inquiry(
    name: str,
    phone: str,
    budget: float = 0.0,
    preferred_property_id: int | None = None,
    preferred_room_type: str = "",
    move_in_date: str = "",
    visit_date: str = "",
    occupants: int = 1,
    email: str = "",
    source: str = "Walk-in",
    notes: str = "",
    status: str = "New",
    user_role: str = "Admin",
    is_sample: int = 0,
) -> int:
    for err in (
        validate_required_text(name, "Lead Name"),
        validate_phone(phone, required=True),
        validate_email(email, required=False),
        validate_positive_number(budget, "Budget", allow_zero=True),
        validate_positive_number(occupants, "Occupants", allow_zero=False),
    ):
        if err:
            raise ValueError(err)

    final_status = status if status in INQUIRY_STATUSES else "New"
    if visit_date.strip() and final_status == "New":
        final_status = "Visit Scheduled"

    inq_id = execute_query(
        """
        INSERT INTO inquiries (
            name, phone, email, preferred_property_id, preferred_room_type,
            budget, move_in_date, occupants, source, visit_date, notes, status, is_sample
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
        """,
        (
            name.strip(),
            phone.strip(),
            email.strip(),
            preferred_property_id,
            preferred_room_type.strip(),
            float(budget),
            move_in_date.strip(),
            int(occupants),
            source.strip() or "Walk-in",
            visit_date.strip(),
            notes.strip(),
            final_status,
            is_sample,
        ),
    )
    log_audit("CREATE", "inquiry", inq_id, f"Added inquiry for {name.strip()} ({final_status})", user_role)
    return inq_id


def update_inquiry(
    inquiry_id: int,
    status: str,
    visit_date: str = "",
    notes: str = "",
    preferred_property_id: int | None = None,
    budget: float | None = None,
    user_role: str = "Admin",
) -> None:
    inq = get_inquiry(inquiry_id)
    if not inq:
        raise ValueError("Inquiry not found.")
    if status not in INQUIRY_STATUSES:
        raise ValueError(f"Invalid status '{status}'.")

    new_budget = float(inq["budget"]) if budget is None else float(budget)
    if new_budget < 0:
        raise ValueError("Budget cannot be negative.")

    prop_id = inq["preferred_property_id"] if preferred_property_id is None else preferred_property_id
    execute_query(
        """
        UPDATE inquiries
        SET status = ?, visit_date = ?, notes = ?, preferred_property_id = ?,
            budget = ?, updated_at = CURRENT_TIMESTAMP
        WHERE id = ?;
        """,
        (status, visit_date.strip(), notes.strip(), prop_id, new_budget, inquiry_id),
    )
    log_audit("UPDATE", "inquiry", inquiry_id, f"Updated inquiry #{inquiry_id} -> {status}", user_role)


def delete_inquiry(inquiry_id: int, user_role: str = "Admin") -> None:
    inq = get_inquiry(inquiry_id)
    if not inq:
        raise ValueError("Inquiry not found.")
    execute_query("DELETE FROM inquiries WHERE id = ?;", (inquiry_id,))
    log_audit("DELETE", "inquiry", inquiry_id, f"Deleted inquiry for {inq['name']}", user_role)


def convert_inquiry_to_tenant(
    inquiry_id: int,
    property_id: int,
    room_id: int,
    rent_amount: float,
    security_deposit: float = 0.0,
    move_in_date: str | None = None,
    id_proof: str = "",
    emergency_contact: str = "",
    lease_duration_months: int = 11,
    user_role: str = "Admin",
) -> tuple[int, str]:
    """Convert an inquiry into an active tenant and mark the lead as Converted."""
    inq = get_inquiry(inquiry_id)
    if not inq:
        raise ValueError("Inquiry not found.")
    if inq.get("converted_tenant_id"):
        raise ValueError("This inquiry has already been converted into a tenant.")

    join_date = (move_in_date or inq.get("move_in_date") or date.today().isoformat()).strip()
    tenant_id, tenant_code = create_tenant(
        full_name=inq["name"],
        phone=inq["phone"],
        email=inq.get("email", ""),
        id_proof=id_proof,
        emergency_contact=emergency_contact,
        property_id=property_id,
        room_id=room_id,
        move_in_date=join_date,
        rent_amount=rent_amount,
        security_deposit=security_deposit,
        lease_duration_months=lease_duration_months,
        notes=f"Converted from Inquiry #{inquiry_id}. {inq.get('notes', '')}".strip(),
        user_role=user_role,
    )

    execute_query(
        """
        UPDATE inquiries
        SET status = 'Converted', converted_tenant_id = ?, updated_at = CURRENT_TIMESTAMP
        WHERE id = ?;
        """,
        (tenant_id, inquiry_id),
    )
    log_audit(
        "CONVERT",
        "inquiry",
        inquiry_id,
        f"Converted inquiry #{inquiry_id} ({inq['name']}) -> Tenant {tenant_code}",
        user_role,
    )
    return tenant_id, tenant_code
