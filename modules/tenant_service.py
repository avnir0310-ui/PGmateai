"""Service layer for Tenant registration, room assignment, editing, and check-out."""

from __future__ import annotations

from datetime import date
from typing import Any

from database import fetch_all, fetch_one, get_connection, log_audit
from modules.property_service import sync_room_occupancy
from utils.helpers import generate_next_code
from utils.validation import (
    validate_email,
    validate_phone,
    validate_positive_number,
    validate_required_text,
)

TENANT_STATUSES = ["Active", "Notice Period", "Moved Out"]
GENDERS = ["", "Male", "Female", "Other", "Prefer not to say"]


def list_tenants(
    property_id: int | None = None,
    status: str = "",
    search: str = "",
    tenant_id: int | None = None,
) -> list[dict[str, Any]]:
    """List tenants with property and room details."""
    clauses = ["1 = 1"]
    params: list[Any] = []

    if property_id is not None:
        clauses.append("t.property_id = ?")
        params.append(property_id)
    if tenant_id is not None:
        clauses.append("t.id = ?")
        params.append(tenant_id)
    if status and status != "All Statuses":
        clauses.append("t.status = ?")
        params.append(status)
    if search.strip():
        like = f"%{search.strip()}%"
        clauses.append(
            "(t.full_name LIKE ? OR t.phone LIKE ? OR t.email LIKE ? OR t.tenant_code LIKE ? OR COALESCE(r.room_number, '') LIKE ?)"
        )
        params.extend([like, like, like, like, like])

    where_sql = " AND ".join(clauses)
    return fetch_all(
        f"""
        SELECT
            t.*,
            p.name AS property_name,
            COALESCE(r.room_number, 'Unassigned') AS room_number,
            COALESCE(r.room_type, '') AS room_type
        FROM tenants t
        JOIN properties p ON p.id = t.property_id
        LEFT JOIN rooms r ON r.id = t.room_id
        WHERE {where_sql}
        ORDER BY
            CASE t.status WHEN 'Active' THEN 1 WHEN 'Notice Period' THEN 2 ELSE 3 END,
            t.created_at DESC, t.id DESC;
        """,
        params,
    )


def get_tenant(tenant_id: int) -> dict[str, Any] | None:
    return fetch_one(
        """
        SELECT
            t.*,
            p.name AS property_name,
            COALESCE(r.room_number, 'Unassigned') AS room_number
        FROM tenants t
        JOIN properties p ON p.id = t.property_id
        LEFT JOIN rooms r ON r.id = t.room_id
        WHERE t.id = ?;
        """,
        (tenant_id,),
    )


def create_tenant(
    full_name: str,
    phone: str,
    property_id: int,
    room_id: int,
    move_in_date: str,
    rent_amount: float,
    security_deposit: float = 0.0,
    email: str = "",
    gender: str = "",
    id_proof: str = "",
    emergency_contact: str = "",
    lease_duration_months: int = 11,
    notes: str = "",
    user_role: str = "Admin",
    is_sample: int = 0,
) -> tuple[int, str]:
    """Register a new tenant, validate room capacity, and update room occupancy atomically."""
    for err in (
        validate_required_text(full_name, "Tenant Full Name"),
        validate_phone(phone, required=True),
        validate_email(email, required=False),
        validate_required_text(move_in_date, "Join / Move-in Date"),
        validate_positive_number(rent_amount, "Monthly Rent", allow_zero=True),
        validate_positive_number(security_deposit, "Security Deposit", allow_zero=True),
        validate_positive_number(lease_duration_months, "Lease Duration (months)", allow_zero=False),
    ):
        if err:
            raise ValueError(err)

    cleaned_phone = phone.strip()
    dup = fetch_one(
        "SELECT id, full_name FROM tenants WHERE phone = ? AND status IN ('Active', 'Notice Period');",
        (cleaned_phone,),
    )
    if dup:
        raise ValueError(
            f"An active tenant ({dup['full_name']}) is already registered with phone '{cleaned_phone}'."
        )

    tenant_code = generate_next_code("PG-T", "tenants", "tenant_code")

    with get_connection() as conn:
        room = conn.execute(
            "SELECT id, property_id, room_number, capacity, occupied_beds, status FROM rooms WHERE id = ?;",
            (room_id,),
        ).fetchone()
        if not room:
            raise ValueError("Selected room does not exist.")
        if int(room["property_id"]) != int(property_id):
            raise ValueError("Selected room does not belong to the chosen property.")
        if room["status"] == "Maintenance":
            raise ValueError(f"Room {room['room_number']} is under Maintenance and cannot be booked.")
        if int(room["occupied_beds"]) >= int(room["capacity"]):
            raise ValueError(
                f"Room {room['room_number']} is already full ({room['occupied_beds']}/{room['capacity']} beds occupied)."
            )

        cursor = conn.execute(
            """
            INSERT INTO tenants (
                tenant_code, full_name, phone, email, gender, id_proof, emergency_contact,
                property_id, room_id, move_in_date, rent_amount, security_deposit,
                lease_duration_months, status, notes, is_sample
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Active', ?, ?);
            """,
            (
                tenant_code,
                full_name.strip(),
                cleaned_phone,
                email.strip(),
                gender.strip(),
                id_proof.strip(),
                emergency_contact.strip(),
                int(property_id),
                int(room_id),
                move_in_date.strip(),
                float(rent_amount),
                float(security_deposit),
                int(lease_duration_months),
                notes.strip(),
                is_sample,
            ),
        )
        tenant_id = int(cursor.lastrowid)
        sync_room_occupancy(conn, int(room_id))

    log_audit(
        "CREATE",
        "tenant",
        tenant_id,
        f"Registered {tenant_code} ({full_name.strip()}) in room_id={room_id}",
        user_role,
    )
    return tenant_id, tenant_code


def update_tenant(
    tenant_id: int,
    full_name: str,
    phone: str,
    email: str,
    gender: str,
    id_proof: str,
    emergency_contact: str,
    property_id: int,
    room_id: int | None,
    rent_amount: float,
    security_deposit: float,
    lease_duration_months: int,
    status: str,
    notes: str = "",
    user_role: str = "Admin",
) -> None:
    """Update tenant details and atomically sync old/new room occupancy if changed."""
    existing = get_tenant(tenant_id)
    if not existing:
        raise ValueError("Tenant not found.")

    for err in (
        validate_required_text(full_name, "Tenant Full Name"),
        validate_phone(phone, required=True),
        validate_email(email, required=False),
        validate_positive_number(rent_amount, "Monthly Rent", allow_zero=True),
        validate_positive_number(security_deposit, "Security Deposit", allow_zero=True),
        validate_positive_number(lease_duration_months, "Lease Duration", allow_zero=False),
    ):
        if err:
            raise ValueError(err)

    if status not in TENANT_STATUSES:
        raise ValueError("Invalid tenant status.")

    old_room_id = existing["room_id"]
    move_out_date = existing["move_out_date"]
    if status == "Moved Out" and not move_out_date:
        move_out_date = date.today().isoformat()
    elif status != "Moved Out":
        move_out_date = None

    with get_connection() as conn:
        if status != "Moved Out":
            if room_id is None:
                raise ValueError("Active tenants must be assigned to a room.")
            room = conn.execute(
                "SELECT id, property_id, room_number, capacity, occupied_beds, status FROM rooms WHERE id = ?;",
                (room_id,),
            ).fetchone()
            if not room:
                raise ValueError("Selected room does not exist.")
            if int(room["property_id"]) != int(property_id):
                raise ValueError("Selected room does not belong to the chosen property.")
            if room["status"] == "Maintenance":
                raise ValueError(f"Room {room['room_number']} is under Maintenance.")
            # If moving into a new room (or re-activating from Moved Out), check capacity
            needs_new_bed = (old_room_id != room_id) or (existing["status"] == "Moved Out")
            if needs_new_bed and int(room["occupied_beds"]) >= int(room["capacity"]):
                raise ValueError(f"Room {room['room_number']} is already full.")

        conn.execute(
            """
            UPDATE tenants
            SET full_name = ?, phone = ?, email = ?, gender = ?, id_proof = ?,
                emergency_contact = ?, property_id = ?, room_id = ?, rent_amount = ?,
                security_deposit = ?, lease_duration_months = ?, status = ?,
                move_out_date = ?, notes = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?;
            """,
            (
                full_name.strip(),
                phone.strip(),
                email.strip(),
                gender.strip(),
                id_proof.strip(),
                emergency_contact.strip(),
                int(property_id),
                int(room_id) if room_id is not None else None,
                float(rent_amount),
                float(security_deposit),
                int(lease_duration_months),
                status,
                move_out_date,
                notes.strip(),
                tenant_id,
            ),
        )

        if old_room_id is not None:
            sync_room_occupancy(conn, int(old_room_id))
        if room_id is not None and room_id != old_room_id:
            sync_room_occupancy(conn, int(room_id))

    log_audit("UPDATE", "tenant", tenant_id, f"Updated tenant {existing['tenant_code']} ({status})", user_role)


def checkout_tenant(
    tenant_id: int,
    move_out_date: str | None = None,
    checkout_notes: str = "",
    user_role: str = "Admin",
) -> None:
    """Vacate a tenant, record move-out date, free room bed, and keep history."""
    existing = get_tenant(tenant_id)
    if not existing:
        raise ValueError("Tenant not found.")
    if existing["status"] == "Moved Out":
        raise ValueError(f"{existing['full_name']} is already checked out.")

    out_date = (move_out_date or date.today().isoformat()).strip()
    combined_notes = existing["notes"] or ""
    if checkout_notes.strip():
        combined_notes = (
            f"{combined_notes}\n[Check-out {out_date}] {checkout_notes.strip()}".strip()
        )

    old_room_id = existing["room_id"]
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE tenants
            SET status = 'Moved Out', move_out_date = ?, notes = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?;
            """,
            (out_date, combined_notes, tenant_id),
        )
        if old_room_id is not None:
            sync_room_occupancy(conn, int(old_room_id))

    log_audit(
        "CHECKOUT",
        "tenant",
        tenant_id,
        f"Checked out {existing['tenant_code']} ({existing['full_name']}) on {out_date}",
        user_role,
    )
