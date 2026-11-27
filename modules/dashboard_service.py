"""Database-backed analytics and summary queries for the Overview Dashboard."""

from __future__ import annotations

from typing import Any

from config import has_llm_api_key
from database import fetch_all, fetch_one
from modules.payment_service import refresh_overdue_rent_records
from utils.helpers import current_billing_month


def get_dashboard_metrics(
    billing_month: str | None = None,
    property_id: int | None = None,
) -> dict[str, Any]:
    """Calculate all dashboard KPI metrics directly from SQLite."""
    refresh_overdue_rent_records()
    month = billing_month or current_billing_month()

    prop_where = "WHERE id = ?" if property_id is not None else ""
    prop_params = (property_id,) if property_id is not None else ()
    prop_row = fetch_one(f"SELECT COUNT(*) AS total FROM properties {prop_where};", prop_params) or {"total": 0}

    room_where = "WHERE property_id = ?" if property_id is not None else ""
    room_row = fetch_one(
        f"""
        SELECT
            COUNT(*) AS total_rooms,
            COALESCE(SUM(CASE WHEN occupied_beds > 0 THEN 1 ELSE 0 END), 0) AS occupied_rooms,
            COALESCE(SUM(CASE WHEN occupied_beds = 0 AND status != 'Maintenance' THEN 1 ELSE 0 END), 0) AS vacant_rooms,
            COALESCE(SUM(capacity), 0) AS total_beds,
            COALESCE(SUM(occupied_beds), 0) AS occupied_beds
        FROM rooms
        {room_where};
        """,
        prop_params,
    ) or {}

    tenant_where = "AND property_id = ?" if property_id is not None else ""
    tenant_row = fetch_one(
        f"SELECT COUNT(*) AS total FROM tenants WHERE status IN ('Active', 'Notice Period') {tenant_where};",
        prop_params,
    ) or {"total": 0}

    rent_params: list[Any] = [month]
    rent_prop_clause = ""
    if property_id is not None:
        rent_prop_clause = "AND property_id = ?"
        rent_params.append(property_id)

    rent_row = fetch_one(
        f"""
        SELECT
            COALESCE(SUM(rent_amount + late_fee), 0) AS expected_rent,
            COALESCE(SUM(amount_paid + advance_applied), 0) AS collected_rent,
            COALESCE(SUM(CASE
                WHEN (rent_amount + late_fee - amount_paid - advance_applied) > 0
                THEN (rent_amount + late_fee - amount_paid - advance_applied)
                ELSE 0
            END), 0) AS pending_rent,
            COALESCE(SUM(CASE WHEN status = 'Overdue' THEN 1 ELSE 0 END), 0) AS overdue_count
        FROM rent_records
        WHERE billing_month = ? {rent_prop_clause};
        """,
        rent_params,
    ) or {}

    complaints_row = fetch_one(
        f"""
        SELECT
            COUNT(*) AS open_complaints,
            COALESCE(SUM(CASE WHEN priority IN ('High', 'Emergency') THEN 1 ELSE 0 END), 0) AS urgent_complaints
        FROM complaints
        WHERE status NOT IN ('Resolved', 'Closed') {tenant_where};
        """,
        prop_params,
    ) or {}

    maintenance_row = fetch_one(
        f"""
        SELECT
            COUNT(*) AS open_maintenance,
            COALESCE(SUM(CASE WHEN priority IN ('High', 'Emergency') THEN 1 ELSE 0 END), 0) AS urgent_maintenance
        FROM maintenance_requests
        WHERE status NOT IN ('Resolved', 'Closed') {tenant_where};
        """,
        prop_params,
    ) or {}

    inq_where = "AND preferred_property_id = ?" if property_id is not None else ""
    inquiries_row = fetch_one(
        f"SELECT COUNT(*) AS new_inquiries FROM inquiries WHERE status = 'New' {inq_where};",
        prop_params,
    ) or {"new_inquiries": 0}

    total_beds = int(room_row.get("total_beds", 0) or 0)
    occupied_beds = int(room_row.get("occupied_beds", 0) or 0)
    occupancy_rate = round((occupied_beds / total_beds) * 100, 1) if total_beds > 0 else 0.0

    return {
        "billing_month": month,
        "total_properties": int(prop_row.get("total", 0) or 0),
        "total_rooms": int(room_row.get("total_rooms", 0) or 0),
        "occupied_rooms": int(room_row.get("occupied_rooms", 0) or 0),
        "vacant_rooms": int(room_row.get("vacant_rooms", 0) or 0),
        "total_beds": total_beds,
        "occupied_beds": occupied_beds,
        "vacant_beds": max(total_beds - occupied_beds, 0),
        "occupancy_rate": occupancy_rate,
        "active_tenants": int(tenant_row.get("total", 0) or 0),
        "expected_rent": float(rent_row.get("expected_rent", 0) or 0),
        "rent_collected": float(rent_row.get("collected_rent", 0) or 0),
        "pending_rent": float(rent_row.get("pending_rent", 0) or 0),
        "overdue_rent_count": int(rent_row.get("overdue_count", 0) or 0),
        "open_complaints": int(complaints_row.get("open_complaints", 0) or 0),
        "urgent_complaints": int(complaints_row.get("urgent_complaints", 0) or 0),
        "open_maintenance": int(maintenance_row.get("open_maintenance", 0) or 0),
        "urgent_maintenance": int(maintenance_row.get("urgent_maintenance", 0) or 0),
        "new_inquiries": int(inquiries_row.get("new_inquiries", 0) or 0),
    }


def get_occupancy_breakdown(property_id: int | None = None) -> list[dict[str, Any]]:
    """Return room occupancy summary grouped by property for charting."""
    where = "WHERE p.id = ?" if property_id is not None else ""
    params = (property_id,) if property_id is not None else ()
    return fetch_all(
        f"""
        SELECT
            p.name AS property_name,
            COALESCE(SUM(r.occupied_beds), 0) AS occupied_beds,
            COALESCE(SUM(r.capacity - r.occupied_beds), 0) AS vacant_beds,
            COUNT(r.id) AS total_rooms
        FROM properties p
        LEFT JOIN rooms r ON r.property_id = p.id
        {where}
        GROUP BY p.id, p.name
        HAVING COUNT(r.id) > 0
        ORDER BY p.name ASC;
        """,
        params,
    )


def get_rent_collection_summary(
    limit_months: int = 6,
    property_id: int | None = None,
) -> list[dict[str, Any]]:
    """Return monthly rent collected vs pending totals for charting."""
    where = "WHERE property_id = ?" if property_id is not None else ""
    params: list[Any] = [property_id, limit_months] if property_id is not None else [limit_months]
    rows = fetch_all(
        f"""
        SELECT
            billing_month,
            COALESCE(SUM(amount_paid + advance_applied), 0) AS collected,
            COALESCE(SUM(CASE
                WHEN (rent_amount + late_fee - amount_paid - advance_applied) > 0
                THEN (rent_amount + late_fee - amount_paid - advance_applied)
                ELSE 0
            END), 0) AS pending
        FROM rent_records
        {where}
        GROUP BY billing_month
        ORDER BY billing_month DESC
        LIMIT ?;
        """,
        params,
    )
    return list(reversed(rows))


def get_recent_inquiries(limit: int = 5, property_id: int | None = None) -> list[dict[str, Any]]:
    where = "WHERE i.preferred_property_id = ?" if property_id is not None else ""
    params: list[Any] = [property_id, limit] if property_id is not None else [limit]
    return fetch_all(
        f"""
        SELECT
            i.name AS Name,
            i.phone AS Phone,
            COALESCE(p.name, 'Any Property') AS Property,
            COALESCE(NULLIF(i.preferred_room_type, ''), 'Any') AS Room_Type,
            i.status AS Status,
            i.created_at AS Created
        FROM inquiries i
        LEFT JOIN properties p ON p.id = i.preferred_property_id
        {where}
        ORDER BY i.created_at DESC, i.id DESC
        LIMIT ?;
        """,
        params,
    )


def get_recent_complaints(limit: int = 5, property_id: int | None = None) -> list[dict[str, Any]]:
    where = "WHERE c.property_id = ?" if property_id is not None else ""
    params: list[Any] = [property_id, limit] if property_id is not None else [limit]
    return fetch_all(
        f"""
        SELECT
            c.complaint_code AS Ticket,
            COALESCE(t.full_name, 'General') AS Tenant,
            p.name AS Property,
            c.category AS Category,
            c.priority AS Priority,
            c.status AS Status
        FROM complaints c
        LEFT JOIN tenants t ON t.id = c.tenant_id
        JOIN properties p ON p.id = c.property_id
        {where}
        ORDER BY c.submitted_date DESC, c.id DESC
        LIMIT ?;
        """,
        params,
    )


def get_pending_maintenance(limit: int = 5, property_id: int | None = None) -> list[dict[str, Any]]:
    extra = "AND m.property_id = ?" if property_id is not None else ""
    params: list[Any] = [property_id, limit] if property_id is not None else [limit]
    return fetch_all(
        f"""
        SELECT
            m.ticket_code AS Ticket,
            p.name AS Property,
            COALESCE(r.room_number, 'Common Area') AS Room,
            m.category AS Category,
            m.priority AS Priority,
            m.status AS Status
        FROM maintenance_requests m
        JOIN properties p ON p.id = m.property_id
        LEFT JOIN rooms r ON r.id = m.room_id
        WHERE m.status NOT IN ('Resolved', 'Closed') {extra}
        ORDER BY
            CASE m.priority
                WHEN 'Emergency' THEN 1
                WHEN 'High' THEN 2
                WHEN 'Medium' THEN 3
                ELSE 4
            END,
            m.date_reported DESC
        LIMIT ?;
        """,
        params,
    )


def get_dashboard_alerts(metrics: dict[str, Any]) -> list[dict[str, str]]:
    """Build dynamic operational alerts based on live database metrics and config."""
    alerts: list[dict[str, str]] = []

    if metrics["overdue_rent_count"] > 0:
        alerts.append(
            {
                "level": "danger",
                "message": (
                    f"{metrics['overdue_rent_count']} rent record(s) are currently overdue "
                    f"for {metrics['billing_month']}."
                ),
            }
        )

    if metrics["urgent_maintenance"] > 0:
        alerts.append(
            {
                "level": "danger",
                "message": (
                    f"{metrics['urgent_maintenance']} high-priority or emergency maintenance "
                    "ticket(s) need immediate attention."
                ),
            }
        )

    if metrics["urgent_complaints"] > 0:
        alerts.append(
            {
                "level": "warning",
                "message": (
                    f"{metrics['urgent_complaints']} high-priority or emergency complaint(s) "
                    "are awaiting resolution."
                ),
            }
        )

    if metrics["new_inquiries"] > 0:
        alerts.append(
            {
                "level": "info",
                "message": f"{metrics['new_inquiries']} new rental inquiry lead(s) need follow-up.",
            }
        )

    if metrics["total_properties"] == 0:
        alerts.append(
            {
                "level": "info",
                "message": (
                    "No properties added yet. Go to Properties to add your first PG, or load "
                    "sample data from Settings to explore every feature immediately."
                ),
            }
        )

    if not has_llm_api_key():
        alerts.append(
            {
                "level": "warning",
                "message": (
                    "LLM_API_KEY is not configured in .env yet. Add your Google Gemini API key "
                    "in Settings (or .env) to enable the AI Assistant."
                ),
            }
        )

    return alerts
