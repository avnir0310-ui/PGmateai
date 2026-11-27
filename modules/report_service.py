"""Service layer for Reports, Analytics, and CSV Export datasets."""

from __future__ import annotations

from typing import Any

from database import fetch_all
from modules.payment_service import refresh_overdue_rent_records


def get_occupancy_report(property_id: int | None = None) -> list[dict[str, Any]]:
    clause = "WHERE p.id = ?" if property_id is not None else ""
    params = (property_id,) if property_id is not None else ()
    return fetch_all(
        f"""
        SELECT
            p.name AS Property,
            p.city AS City,
            r.room_number AS Room,
            r.room_type AS Type,
            r.capacity AS Capacity,
            r.occupied_beds AS Occupied_Beds,
            (r.capacity - r.occupied_beds) AS Vacant_Beds,
            ROUND(CASE WHEN r.capacity > 0 THEN (CAST(r.occupied_beds AS REAL) / r.capacity) * 100 ELSE 0 END, 1) AS Occupancy_Pct,
            r.rent_amount AS Monthly_Rent,
            r.status AS Status
        FROM rooms r
        JOIN properties p ON p.id = r.property_id
        {clause}
        ORDER BY p.name ASC, r.room_number ASC;
        """,
        params,
    )


def get_rent_collection_report(
    property_id: int | None = None,
    start_month: str = "",
    end_month: str = "",
) -> list[dict[str, Any]]:
    refresh_overdue_rent_records()
    clauses = ["1 = 1"]
    params: list[Any] = []
    if property_id is not None:
        clauses.append("rr.property_id = ?")
        params.append(property_id)
    if start_month:
        clauses.append("rr.billing_month >= ?")
        params.append(start_month)
    if end_month:
        clauses.append("rr.billing_month <= ?")
        params.append(end_month)

    where_sql = " AND ".join(clauses)
    return fetch_all(
        f"""
        SELECT
            rr.billing_month AS Billing_Month,
            p.name AS Property,
            COUNT(rr.id) AS Records,
            ROUND(SUM(rr.rent_amount + rr.late_fee), 2) AS Expected_Amount,
            ROUND(SUM(rr.amount_paid + rr.advance_applied), 2) AS Collected_Amount,
            ROUND(SUM(CASE
                WHEN (rr.rent_amount + rr.late_fee - rr.amount_paid - rr.advance_applied) > 0
                THEN (rr.rent_amount + rr.late_fee - rr.amount_paid - rr.advance_applied)
                ELSE 0
            END), 2) AS Pending_Amount,
            SUM(CASE WHEN rr.status = 'Paid' THEN 1 ELSE 0 END) AS Paid_Count,
            SUM(CASE WHEN rr.status = 'Overdue' THEN 1 ELSE 0 END) AS Overdue_Count
        FROM rent_records rr
        JOIN properties p ON p.id = rr.property_id
        WHERE {where_sql}
        GROUP BY rr.billing_month, p.id, p.name
        ORDER BY rr.billing_month DESC, p.name ASC;
        """,
        params,
    )


def get_defaulters_report(
    property_id: int | None = None,
    billing_month: str = "",
) -> list[dict[str, Any]]:
    refresh_overdue_rent_records()
    clauses = ["(rr.rent_amount + rr.late_fee - rr.amount_paid - rr.advance_applied) > 0"]
    params: list[Any] = []
    if property_id is not None:
        clauses.append("rr.property_id = ?")
        params.append(property_id)
    if billing_month and billing_month != "All Months":
        clauses.append("rr.billing_month = ?")
        params.append(billing_month)

    where_sql = " AND ".join(clauses)
    return fetch_all(
        f"""
        SELECT
            t.tenant_code AS Tenant_ID,
            t.full_name AS Tenant_Name,
            t.phone AS Phone,
            p.name AS Property,
            COALESCE(r.room_number, 'Unassigned') AS Room,
            rr.billing_month AS Billing_Month,
            rr.due_date AS Due_Date,
            rr.rent_amount AS Base_Rent,
            rr.late_fee AS Late_Fee,
            (rr.amount_paid + rr.advance_applied) AS Paid,
            ROUND(rr.rent_amount + rr.late_fee - rr.amount_paid - rr.advance_applied, 2) AS Pending_Balance,
            rr.status AS Status
        FROM rent_records rr
        JOIN tenants t ON t.id = rr.tenant_id
        JOIN properties p ON p.id = rr.property_id
        LEFT JOIN rooms r ON r.id = rr.room_id
        WHERE {where_sql}
        ORDER BY rr.status = 'Overdue' DESC, Pending_Balance DESC;
        """,
        params,
    )


def get_tenant_roster_report(
    property_id: int | None = None,
    start_date: str = "",
    end_date: str = "",
) -> list[dict[str, Any]]:
    clauses = ["1 = 1"]
    params: list[Any] = []
    if property_id is not None:
        clauses.append("t.property_id = ?")
        params.append(property_id)
    if start_date:
        clauses.append("t.move_in_date >= ?")
        params.append(start_date)
    if end_date:
        clauses.append("t.move_in_date <= ?")
        params.append(end_date)

    where_sql = " AND ".join(clauses)
    return fetch_all(
        f"""
        SELECT
            t.tenant_code AS Tenant_ID,
            t.full_name AS Full_Name,
            t.phone AS Phone,
            t.email AS Email,
            p.name AS Property,
            COALESCE(r.room_number, 'Unassigned') AS Room,
            t.move_in_date AS Move_In_Date,
            COALESCE(t.move_out_date, '') AS Move_Out_Date,
            t.rent_amount AS Monthly_Rent,
            t.security_deposit AS Deposit,
            t.status AS Status
        FROM tenants t
        JOIN properties p ON p.id = t.property_id
        LEFT JOIN rooms r ON r.id = t.room_id
        WHERE {where_sql}
        ORDER BY t.status ASC, p.name ASC, t.full_name ASC;
        """,
        params,
    )


def get_property_performance_report(property_id: int | None = None) -> list[dict[str, Any]]:
    refresh_overdue_rent_records()
    clause = "WHERE p.id = ?" if property_id is not None else ""
    params = (property_id,) if property_id is not None else ()
    return fetch_all(
        f"""
        SELECT
            p.name AS Property,
            p.city AS City,
            (SELECT COUNT(*) FROM rooms r WHERE r.property_id = p.id) AS Rooms,
            (SELECT COALESCE(SUM(r.capacity), 0) FROM rooms r WHERE r.property_id = p.id) AS Total_Beds,
            (SELECT COALESCE(SUM(r.occupied_beds), 0) FROM rooms r WHERE r.property_id = p.id) AS Occupied_Beds,
            (SELECT COUNT(*) FROM tenants t WHERE t.property_id = p.id AND t.status IN ('Active', 'Notice Period')) AS Active_Tenants,
            (SELECT COALESCE(SUM(rr.amount_paid + rr.advance_applied), 0) FROM rent_records rr WHERE rr.property_id = p.id) AS Total_Collected,
            (SELECT COALESCE(SUM(CASE WHEN (rr.rent_amount + rr.late_fee - rr.amount_paid - rr.advance_applied) > 0 THEN (rr.rent_amount + rr.late_fee - rr.amount_paid - rr.advance_applied) ELSE 0 END), 0) FROM rent_records rr WHERE rr.property_id = p.id) AS Total_Pending,
            (SELECT COUNT(*) FROM maintenance_requests m WHERE m.property_id = p.id AND m.status NOT IN ('Resolved', 'Closed')) AS Open_Maintenance,
            (SELECT COUNT(*) FROM complaints c WHERE c.property_id = p.id AND c.status NOT IN ('Resolved', 'Closed')) AS Open_Complaints
        FROM properties p
        {clause}
        ORDER BY p.name ASC;
        """,
        params,
    )


def get_maintenance_report(
    property_id: int | None = None,
    start_date: str = "",
    end_date: str = "",
) -> list[dict[str, Any]]:
    clauses = ["1 = 1"]
    params: list[Any] = []
    if property_id is not None:
        clauses.append("m.property_id = ?")
        params.append(property_id)
    if start_date:
        clauses.append("DATE(m.date_reported) >= ?")
        params.append(start_date)
    if end_date:
        clauses.append("DATE(m.date_reported) <= ?")
        params.append(end_date)

    where_sql = " AND ".join(clauses)
    return fetch_all(
        f"""
        SELECT
            m.ticket_code AS Ticket,
            p.name AS Property,
            COALESCE(r.room_number, 'Common Area') AS Room,
            m.category AS Category,
            m.priority AS Priority,
            m.status AS Status,
            COALESCE(m.assigned_to, '') AS Assigned_To,
            DATE(m.date_reported) AS Reported_Date,
            COALESCE(m.completion_date, '') AS Resolved_Date,
            m.description AS Description
        FROM maintenance_requests m
        JOIN properties p ON p.id = m.property_id
        LEFT JOIN rooms r ON r.id = m.room_id
        WHERE {where_sql}
        ORDER BY m.date_reported DESC;
        """,
        params,
    )


def get_complaints_report(
    property_id: int | None = None,
    start_date: str = "",
    end_date: str = "",
) -> list[dict[str, Any]]:
    clauses = ["1 = 1"]
    params: list[Any] = []
    if property_id is not None:
        clauses.append("c.property_id = ?")
        params.append(property_id)
    if start_date:
        clauses.append("DATE(c.submitted_date) >= ?")
        params.append(start_date)
    if end_date:
        clauses.append("DATE(c.submitted_date) <= ?")
        params.append(end_date)

    where_sql = " AND ".join(clauses)
    return fetch_all(
        f"""
        SELECT
            c.complaint_code AS Complaint_ID,
            p.name AS Property,
            COALESCE(t.full_name, 'General') AS Tenant,
            c.category AS Category,
            c.priority AS Priority,
            c.status AS Status,
            DATE(c.submitted_date) AS Submitted_Date,
            COALESCE(c.assigned_to, '') AS Assigned_To,
            c.description AS Description,
            COALESCE(c.resolution, '') AS Resolution
        FROM complaints c
        JOIN properties p ON p.id = c.property_id
        LEFT JOIN tenants t ON t.id = c.tenant_id
        WHERE {where_sql}
        ORDER BY c.submitted_date DESC;
        """,
        params,
    )


def get_inquiry_conversion_report(
    property_id: int | None = None,
    start_date: str = "",
    end_date: str = "",
) -> list[dict[str, Any]]:
    clauses = ["1 = 1"]
    params: list[Any] = []
    if property_id is not None:
        clauses.append("i.preferred_property_id = ?")
        params.append(property_id)
    if start_date:
        clauses.append("DATE(i.created_at) >= ?")
        params.append(start_date)
    if end_date:
        clauses.append("DATE(i.created_at) <= ?")
        params.append(end_date)

    where_sql = " AND ".join(clauses)
    return fetch_all(
        f"""
        SELECT
            i.status AS Stage,
            COUNT(*) AS Leads,
            ROUND(AVG(COALESCE(i.budget, 0)), 0) AS Avg_Budget
        FROM inquiries i
        WHERE {where_sql}
        GROUP BY i.status
        ORDER BY Leads DESC;
        """,
        params,
    )
