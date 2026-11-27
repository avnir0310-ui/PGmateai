"""Service layer for Tenant Complaints Lifecycle Management."""

from __future__ import annotations

from typing import Any

from database import execute_query, fetch_all, fetch_one, log_audit
from utils.helpers import generate_next_code
from utils.validation import validate_required_text

COMPLAINT_CATEGORIES = [
    "Noise",
    "Cleanliness",
    "Water issues",
    "Food issues",
    "Security",
    "Room issues",
    "Staff issues",
    "Other",
]

COMPLAINT_PRIORITIES = ["Low", "Medium", "High", "Emergency"]
COMPLAINT_STATUSES = [
    "Submitted",
    "Acknowledged",
    "Under Review",
    "In Progress",
    "Resolved",
    "Closed",
]


def list_complaints(
    property_id: int | None = None,
    status: str = "",
    priority: str = "",
    category: str = "",
    tenant_id: int | None = None,
) -> list[dict[str, Any]]:
    clauses = ["1 = 1"]
    params: list[Any] = []

    if property_id is not None:
        clauses.append("c.property_id = ?")
        params.append(property_id)
    if status and status != "All Statuses":
        clauses.append("c.status = ?")
        params.append(status)
    if priority and priority != "All Priorities":
        clauses.append("c.priority = ?")
        params.append(priority)
    if category and category != "All Categories":
        clauses.append("c.category = ?")
        params.append(category)
    if tenant_id is not None:
        clauses.append("c.tenant_id = ?")
        params.append(tenant_id)

    where_sql = " AND ".join(clauses)
    return fetch_all(
        f"""
        SELECT
            c.*,
            p.name AS property_name,
            COALESCE(t.full_name, 'General / Anonymous') AS tenant_name,
            COALESCE(t.tenant_code, '') AS tenant_code
        FROM complaints c
        JOIN properties p ON p.id = c.property_id
        LEFT JOIN tenants t ON t.id = c.tenant_id
        WHERE {where_sql}
        ORDER BY
            CASE WHEN c.status IN ('Resolved', 'Closed') THEN 2 ELSE 1 END,
            CASE c.priority WHEN 'Emergency' THEN 1 WHEN 'High' THEN 2 WHEN 'Medium' THEN 3 ELSE 4 END,
            c.submitted_date DESC, c.id DESC;
        """,
        params,
    )


def get_complaint(complaint_id: int) -> dict[str, Any] | None:
    return fetch_one(
        """
        SELECT
            c.*,
            p.name AS property_name,
            COALESCE(t.full_name, 'General / Anonymous') AS tenant_name
        FROM complaints c
        JOIN properties p ON p.id = c.property_id
        LEFT JOIN tenants t ON t.id = c.tenant_id
        WHERE c.id = ?;
        """,
        (complaint_id,),
    )


def create_complaint(
    property_id: int,
    category: str,
    description: str,
    priority: str = "Medium",
    tenant_id: int | None = None,
    user_role: str = "Admin",
    is_sample: int = 0,
) -> tuple[int, str]:
    err = validate_required_text(description, "Complaint Description")
    if err:
        raise ValueError(err)
    if category not in COMPLAINT_CATEGORIES:
        raise ValueError("Invalid complaint category.")
    if priority not in COMPLAINT_PRIORITIES:
        raise ValueError("Invalid complaint priority.")

    prop = fetch_one("SELECT id FROM properties WHERE id = ?;", (property_id,))
    if not prop:
        raise ValueError("Selected property does not exist.")

    complaint_code = generate_next_code("CMP-", "complaints", "complaint_code")
    complaint_id = execute_query(
        """
        INSERT INTO complaints (
            complaint_code, tenant_id, property_id, category, description,
            priority, status, is_sample
        )
        VALUES (?, ?, ?, ?, ?, ?, 'Submitted', ?);
        """,
        (
            complaint_code,
            tenant_id,
            int(property_id),
            category,
            description.strip(),
            priority,
            is_sample,
        ),
    )
    log_audit(
        "CREATE",
        "complaint",
        complaint_id,
        f"Logged {complaint_code} ({category}, {priority})",
        user_role,
    )
    return complaint_id, complaint_code


def update_complaint(
    complaint_id: int,
    status: str,
    priority: str,
    assigned_to: str = "",
    admin_response: str = "",
    resolution: str = "",
    confirm_close: bool = False,
    user_role: str = "Admin",
) -> None:
    comp = get_complaint(complaint_id)
    if not comp:
        raise ValueError("Complaint not found.")
    if status not in COMPLAINT_STATUSES:
        raise ValueError("Invalid complaint status.")
    if priority not in COMPLAINT_PRIORITIES:
        raise ValueError("Invalid priority.")
    if status == "Closed" and not confirm_close:
        raise ValueError("Closing a complaint requires explicit confirmation.")

    execute_query(
        """
        UPDATE complaints
        SET status = ?, priority = ?, assigned_to = ?, admin_response = ?,
            resolution = ?, updated_at = CURRENT_TIMESTAMP
        WHERE id = ?;
        """,
        (
            status,
            priority,
            assigned_to.strip(),
            admin_response.strip(),
            resolution.strip(),
            complaint_id,
        ),
    )
    log_audit(
        "UPDATE",
        "complaint",
        complaint_id,
        f"Updated {comp['complaint_code']} -> {status}",
        user_role,
    )


def delete_complaint(complaint_id: int, user_role: str = "Admin") -> None:
    comp = get_complaint(complaint_id)
    if not comp:
        raise ValueError("Complaint not found.")
    execute_query("DELETE FROM complaints WHERE id = ?;", (complaint_id,))
    log_audit("DELETE", "complaint", complaint_id, f"Deleted {comp['complaint_code']}", user_role)
