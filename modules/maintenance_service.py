"""Service layer for Maintenance Requests and Ticket Resolution."""

from __future__ import annotations

from datetime import date
from typing import Any

from database import execute_query, fetch_all, fetch_one, log_audit
from utils.helpers import generate_next_code
from utils.validation import validate_required_text

MAINTENANCE_CATEGORIES = [
    "Plumbing",
    "Electrical",
    "Wi-Fi/Internet",
    "Cleaning",
    "Furniture",
    "Appliance",
    "Security",
    "Other",
]

MAINTENANCE_PRIORITIES = ["Low", "Medium", "High", "Emergency"]
MAINTENANCE_STATUSES = ["Open", "Assigned", "In Progress", "On Hold", "Resolved", "Closed"]


def list_maintenance_requests(
    property_id: int | None = None,
    status: str = "",
    priority: str = "",
    category: str = "",
    tenant_id: int | None = None,
) -> list[dict[str, Any]]:
    clauses = ["1 = 1"]
    params: list[Any] = []

    if property_id is not None:
        clauses.append("m.property_id = ?")
        params.append(property_id)
    if status and status != "All Statuses":
        clauses.append("m.status = ?")
        params.append(status)
    if priority and priority != "All Priorities":
        clauses.append("m.priority = ?")
        params.append(priority)
    if category and category != "All Categories":
        clauses.append("m.category = ?")
        params.append(category)
    if tenant_id is not None:
        clauses.append("m.tenant_id = ?")
        params.append(tenant_id)

    where_sql = " AND ".join(clauses)
    return fetch_all(
        f"""
        SELECT
            m.*,
            p.name AS property_name,
            COALESCE(r.room_number, 'Common Area') AS room_number,
            COALESCE(t.full_name, 'Property / Admin') AS tenant_name
        FROM maintenance_requests m
        JOIN properties p ON p.id = m.property_id
        LEFT JOIN rooms r ON r.id = m.room_id
        LEFT JOIN tenants t ON t.id = m.tenant_id
        WHERE {where_sql}
        ORDER BY
            CASE WHEN m.status IN ('Resolved', 'Closed') THEN 2 ELSE 1 END,
            CASE m.priority WHEN 'Emergency' THEN 1 WHEN 'High' THEN 2 WHEN 'Medium' THEN 3 ELSE 4 END,
            m.date_reported DESC, m.id DESC;
        """,
        params,
    )


def get_maintenance_request(ticket_id: int) -> dict[str, Any] | None:
    return fetch_one(
        """
        SELECT
            m.*,
            p.name AS property_name,
            COALESCE(r.room_number, 'Common Area') AS room_number,
            COALESCE(t.full_name, 'Property / Admin') AS tenant_name
        FROM maintenance_requests m
        JOIN properties p ON p.id = m.property_id
        LEFT JOIN rooms r ON r.id = m.room_id
        LEFT JOIN tenants t ON t.id = m.tenant_id
        WHERE m.id = ?;
        """,
        (ticket_id,),
    )


def create_maintenance_request(
    property_id: int,
    category: str,
    description: str,
    priority: str = "Medium",
    room_id: int | None = None,
    tenant_id: int | None = None,
    assigned_to: str = "",
    user_role: str = "Admin",
    is_sample: int = 0,
) -> tuple[int, str]:
    err = validate_required_text(description, "Issue Description")
    if err:
        raise ValueError(err)
    if category not in MAINTENANCE_CATEGORIES:
        raise ValueError("Invalid maintenance category.")
    if priority not in MAINTENANCE_PRIORITIES:
        raise ValueError("Invalid maintenance priority.")

    prop = fetch_one("SELECT id FROM properties WHERE id = ?;", (property_id,))
    if not prop:
        raise ValueError("Selected property does not exist.")

    ticket_code = generate_next_code("MNT-", "maintenance_requests", "ticket_code")
    initial_status = "Assigned" if assigned_to.strip() else "Open"

    ticket_id = execute_query(
        """
        INSERT INTO maintenance_requests (
            ticket_code, tenant_id, property_id, room_id, category, description,
            priority, assigned_to, status, is_sample
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
        """,
        (
            ticket_code,
            tenant_id,
            int(property_id),
            int(room_id) if room_id is not None else None,
            category,
            description.strip(),
            priority,
            assigned_to.strip(),
            initial_status,
            is_sample,
        ),
    )
    log_audit(
        "CREATE",
        "maintenance",
        ticket_id,
        f"Raised {ticket_code} ({category}, {priority})",
        user_role,
    )
    return ticket_id, ticket_code


def update_maintenance_request(
    ticket_id: int,
    status: str,
    priority: str,
    assigned_to: str = "",
    resolution_notes: str = "",
    completion_date: str | None = None,
    user_role: str = "Admin",
) -> None:
    ticket = get_maintenance_request(ticket_id)
    if not ticket:
        raise ValueError("Maintenance ticket not found.")
    if status not in MAINTENANCE_STATUSES:
        raise ValueError("Invalid ticket status.")
    if priority not in MAINTENANCE_PRIORITIES:
        raise ValueError("Invalid priority.")

    comp_date = (completion_date or "").strip() or ticket.get("completion_date")
    if status in ("Resolved", "Closed") and not comp_date:
        comp_date = date.today().isoformat()
    elif status not in ("Resolved", "Closed"):
        comp_date = None

    execute_query(
        """
        UPDATE maintenance_requests
        SET status = ?, priority = ?, assigned_to = ?, resolution_notes = ?,
            completion_date = ?, updated_at = CURRENT_TIMESTAMP
        WHERE id = ?;
        """,
        (
            status,
            priority,
            assigned_to.strip(),
            resolution_notes.strip(),
            comp_date,
            ticket_id,
        ),
    )
    log_audit(
        "UPDATE",
        "maintenance",
        ticket_id,
        f"Updated {ticket['ticket_code']} -> {status}",
        user_role,
    )


def delete_maintenance_request(ticket_id: int, user_role: str = "Admin") -> None:
    ticket = get_maintenance_request(ticket_id)
    if not ticket:
        raise ValueError("Maintenance ticket not found.")
    execute_query("DELETE FROM maintenance_requests WHERE id = ?;", (ticket_id,))
    log_audit("DELETE", "maintenance", ticket_id, f"Deleted {ticket['ticket_code']}", user_role)
