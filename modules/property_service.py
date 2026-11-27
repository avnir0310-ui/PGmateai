"""Service layer for Property and Room management."""

from __future__ import annotations

import sqlite3
from typing import Any

from database import DatabaseError, execute_query, fetch_all, fetch_one, get_connection, log_audit
from utils.validation import (
    validate_email,
    validate_phone,
    validate_positive_number,
    validate_required_text,
)

PROPERTY_TYPES = [
    "PG / Hostel",
    "Co-living",
    "Boys PG",
    "Girls PG",
    "Shared Apartment",
    "Independent Flats",
]

ROOM_TYPES = [
    "Single",
    "Double Sharing",
    "Triple Sharing",
    "Four Sharing",
    "Studio / 1RK",
    "1BHK",
]

ROOM_STATUSES = [
    "Available",
    "Partially Occupied",
    "Occupied",
    "Full",
    "Maintenance",
]


def _derive_room_status(capacity: int, occupied_beds: int, requested_status: str | None = None) -> str:
    """Calculate a valid room status consistent with bed occupancy."""
    if requested_status == "Maintenance":
        if occupied_beds > 0:
            raise ValueError(
                "Cannot mark room as Maintenance while tenants are occupying beds. "
                "Transfer or check out active tenants first."
            )
        return "Maintenance"
    if occupied_beds <= 0:
        return "Available"
    if occupied_beds >= capacity:
        return "Occupied" if requested_status == "Occupied" else "Full"
    return "Occupied" if requested_status == "Occupied" else "Partially Occupied"


def sync_room_occupancy(conn: sqlite3.Connection, room_id: int) -> None:
    """Recalculate occupied_beds and status for a room from active tenants inside a transaction."""
    room = conn.execute(
        "SELECT id, capacity, status FROM rooms WHERE id = ?;", (room_id,)
    ).fetchone()
    if not room:
        return

    count_row = conn.execute(
        "SELECT COUNT(*) AS cnt FROM tenants WHERE room_id = ? AND status IN ('Active', 'Notice Period');",
        (room_id,),
    ).fetchone()
    occupied = int(count_row["cnt"]) if count_row else 0
    capacity = int(room["capacity"])

    if occupied > capacity:
        raise ValueError(f"Room occupancy ({occupied}) exceeds room capacity ({capacity}).")

    if occupied == 0:
        new_status = "Maintenance" if room["status"] == "Maintenance" else "Available"
    elif occupied >= capacity:
        new_status = "Full"
    else:
        new_status = "Partially Occupied"

    conn.execute(
        """
        UPDATE rooms
        SET occupied_beds = ?, status = ?, updated_at = CURRENT_TIMESTAMP
        WHERE id = ?;
        """,
        (occupied, new_status, room_id),
    )


# ---------------------------------------------------------------------------
# Properties CRUD
# ---------------------------------------------------------------------------

def list_properties(
    property_id: int | None = None,
    search: str = "",
    city: str = "",
) -> list[dict[str, Any]]:
    """Return properties with live room, bed, and active tenant counts."""
    clauses = ["1 = 1"]
    params: list[Any] = []

    if property_id is not None:
        clauses.append("p.id = ?")
        params.append(property_id)
    if search.strip():
        like = f"%{search.strip()}%"
        clauses.append("(p.name LIKE ? OR p.address LIKE ? OR p.city LIKE ? OR p.owner_name LIKE ?)")
        params.extend([like, like, like, like])
    if city.strip() and city != "All Cities":
        clauses.append("p.city = ?")
        params.append(city.strip())

    where_sql = " AND ".join(clauses)
    return fetch_all(
        f"""
        SELECT
            p.*,
            COUNT(DISTINCT r.id) AS total_rooms,
            COALESCE(SUM(r.capacity), 0) AS total_beds,
            COALESCE(SUM(r.occupied_beds), 0) AS occupied_beds,
            (
                SELECT COUNT(*) FROM tenants t
                WHERE t.property_id = p.id AND t.status IN ('Active', 'Notice Period')
            ) AS active_tenants
        FROM properties p
        LEFT JOIN rooms r ON r.property_id = p.id
        WHERE {where_sql}
        GROUP BY p.id
        ORDER BY p.name ASC;
        """,
        params,
    )


def get_property(property_id: int) -> dict[str, Any] | None:
    return fetch_one("SELECT * FROM properties WHERE id = ?;", (property_id,))


def create_property(
    name: str,
    address: str,
    city: str,
    property_type: str = "PG / Hostel",
    description: str = "",
    facilities: str = "",
    owner_name: str = "",
    owner_phone: str = "",
    owner_email: str = "",
    user_role: str = "Admin",
    is_sample: int = 0,
) -> int:
    for err in (
        validate_required_text(name, "Property Name"),
        validate_required_text(address, "Address"),
        validate_required_text(city, "City"),
        validate_phone(owner_phone, required=False),
        validate_email(owner_email, required=False),
    ):
        if err:
            raise ValueError(err)

    existing = fetch_one(
        "SELECT id FROM properties WHERE LOWER(name) = LOWER(?);", (name.strip(),)
    )
    if existing:
        raise ValueError(f"A property named '{name.strip()}' already exists.")

    prop_id = execute_query(
        """
        INSERT INTO properties (
            name, address, city, property_type, description, facilities,
            owner_name, owner_phone, owner_email, is_sample
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
        """,
        (
            name.strip(),
            address.strip(),
            city.strip(),
            property_type.strip() or "PG / Hostel",
            description.strip(),
            facilities.strip(),
            owner_name.strip(),
            owner_phone.strip(),
            owner_email.strip(),
            is_sample,
        ),
    )
    log_audit("CREATE", "property", prop_id, f"Created property '{name.strip()}'", user_role)
    return prop_id


def update_property(
    property_id: int,
    name: str,
    address: str,
    city: str,
    property_type: str,
    description: str = "",
    facilities: str = "",
    owner_name: str = "",
    owner_phone: str = "",
    owner_email: str = "",
    user_role: str = "Admin",
) -> None:
    for err in (
        validate_required_text(name, "Property Name"),
        validate_required_text(address, "Address"),
        validate_required_text(city, "City"),
        validate_phone(owner_phone, required=False),
        validate_email(owner_email, required=False),
    ):
        if err:
            raise ValueError(err)

    duplicate = fetch_one(
        "SELECT id FROM properties WHERE LOWER(name) = LOWER(?) AND id != ?;",
        (name.strip(), property_id),
    )
    if duplicate:
        raise ValueError(f"Another property named '{name.strip()}' already exists.")

    execute_query(
        """
        UPDATE properties
        SET name = ?, address = ?, city = ?, property_type = ?, description = ?,
            facilities = ?, owner_name = ?, owner_phone = ?, owner_email = ?,
            updated_at = CURRENT_TIMESTAMP
        WHERE id = ?;
        """,
        (
            name.strip(),
            address.strip(),
            city.strip(),
            property_type.strip(),
            description.strip(),
            facilities.strip(),
            owner_name.strip(),
            owner_phone.strip(),
            owner_email.strip(),
            property_id,
        ),
    )
    log_audit("UPDATE", "property", property_id, f"Updated property '{name.strip()}'", user_role)


def delete_property(property_id: int, user_role: str = "Admin") -> None:
    """Delete a property only when no rooms, tenants, rent, or tickets reference it."""
    prop = get_property(property_id)
    if not prop:
        raise ValueError("Property not found.")

    checks = [
        ("rooms", "SELECT COUNT(*) AS cnt FROM rooms WHERE property_id = ?;"),
        ("tenants", "SELECT COUNT(*) AS cnt FROM tenants WHERE property_id = ?;"),
        ("rent records", "SELECT COUNT(*) AS cnt FROM rent_records WHERE property_id = ?;"),
        ("maintenance tickets", "SELECT COUNT(*) AS cnt FROM maintenance_requests WHERE property_id = ?;"),
        ("complaints", "SELECT COUNT(*) AS cnt FROM complaints WHERE property_id = ?;"),
    ]
    for label, query in checks:
        row = fetch_one(query, (property_id,))
        cnt = int((row or {}).get("cnt", 0))
        if cnt > 0:
            raise ValueError(
                f"Cannot delete '{prop['name']}' because it has {cnt} linked {label}. "
                f"Remove or reassign those {label} first."
            )

    execute_query("DELETE FROM properties WHERE id = ?;", (property_id,))
    log_audit("DELETE", "property", property_id, f"Deleted property '{prop['name']}'", user_role)


# ---------------------------------------------------------------------------
# Rooms CRUD
# ---------------------------------------------------------------------------

def list_rooms(
    property_id: int | None = None,
    room_type: str = "",
    status: str = "",
    only_available: bool = False,
) -> list[dict[str, Any]]:
    """List rooms with property name and calculated vacant beds."""
    clauses = ["1 = 1"]
    params: list[Any] = []

    if property_id is not None:
        clauses.append("r.property_id = ?")
        params.append(property_id)
    if room_type and room_type != "All Types":
        clauses.append("r.room_type = ?")
        params.append(room_type)
    if status and status != "All Statuses":
        clauses.append("r.status = ?")
        params.append(status)
    if only_available:
        clauses.append("r.occupied_beds < r.capacity AND r.status != 'Maintenance'")

    where_sql = " AND ".join(clauses)
    return fetch_all(
        f"""
        SELECT
            r.*,
            p.name AS property_name,
            p.city AS property_city,
            (r.capacity - r.occupied_beds) AS vacant_beds
        FROM rooms r
        JOIN properties p ON p.id = r.property_id
        WHERE {where_sql}
        ORDER BY p.name ASC, r.room_number ASC;
        """,
        params,
    )


def get_room(room_id: int) -> dict[str, Any] | None:
    return fetch_one(
        """
        SELECT r.*, p.name AS property_name, (r.capacity - r.occupied_beds) AS vacant_beds
        FROM rooms r
        JOIN properties p ON p.id = r.property_id
        WHERE r.id = ?;
        """,
        (room_id,),
    )


def create_room(
    property_id: int,
    room_number: str,
    room_type: str,
    capacity: int,
    rent_amount: float,
    amenities: str = "",
    status: str = "Available",
    user_role: str = "Admin",
    is_sample: int = 0,
) -> int:
    if not get_property(property_id):
        raise ValueError("Selected property does not exist.")

    for err in (
        validate_required_text(room_number, "Room Number"),
        validate_required_text(room_type, "Room Type"),
        validate_positive_number(capacity, "Capacity", allow_zero=False),
        validate_positive_number(rent_amount, "Monthly Rent", allow_zero=True),
    ):
        if err:
            raise ValueError(err)

    cap_int = int(capacity)
    cleaned_num = room_number.strip()
    dup = fetch_one(
        "SELECT id FROM rooms WHERE property_id = ? AND LOWER(room_number) = LOWER(?);",
        (property_id, cleaned_num),
    )
    if dup:
        raise ValueError(f"Room '{cleaned_num}' already exists in this property.")

    derived_status = _derive_room_status(cap_int, 0, status)
    room_id = execute_query(
        """
        INSERT INTO rooms (
            property_id, room_number, room_type, capacity, occupied_beds,
            rent_amount, amenities, status, is_sample
        )
        VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?);
        """,
        (
            property_id,
            cleaned_num,
            room_type.strip(),
            cap_int,
            float(rent_amount),
            amenities.strip(),
            derived_status,
            is_sample,
        ),
    )
    log_audit("CREATE", "room", room_id, f"Added room {cleaned_num} (capacity {cap_int})", user_role)
    return room_id


def update_room(
    room_id: int,
    room_number: str,
    room_type: str,
    capacity: int,
    rent_amount: float,
    amenities: str = "",
    status: str = "Available",
    user_role: str = "Admin",
) -> None:
    room = get_room(room_id)
    if not room:
        raise ValueError("Room not found.")

    for err in (
        validate_required_text(room_number, "Room Number"),
        validate_required_text(room_type, "Room Type"),
        validate_positive_number(capacity, "Capacity", allow_zero=False),
        validate_positive_number(rent_amount, "Monthly Rent", allow_zero=True),
    ):
        if err:
            raise ValueError(err)

    cap_int = int(capacity)
    occupied = int(room["occupied_beds"])
    if cap_int < occupied:
        raise ValueError(
            f"Capacity ({cap_int}) cannot be less than currently occupied beds ({occupied})."
        )

    cleaned_num = room_number.strip()
    dup = fetch_one(
        """
        SELECT id FROM rooms
        WHERE property_id = ? AND LOWER(room_number) = LOWER(?) AND id != ?;
        """,
        (room["property_id"], cleaned_num, room_id),
    )
    if dup:
        raise ValueError(f"Room '{cleaned_num}' already exists in this property.")

    derived_status = _derive_room_status(cap_int, occupied, status)
    execute_query(
        """
        UPDATE rooms
        SET room_number = ?, room_type = ?, capacity = ?, rent_amount = ?,
            amenities = ?, status = ?, updated_at = CURRENT_TIMESTAMP
        WHERE id = ?;
        """,
        (
            cleaned_num,
            room_type.strip(),
            cap_int,
            float(rent_amount),
            amenities.strip(),
            derived_status,
            room_id,
        ),
    )
    log_audit("UPDATE", "room", room_id, f"Updated room {cleaned_num} -> {derived_status}", user_role)


def change_room_status(room_id: int, new_status: str, user_role: str = "Admin") -> None:
    room = get_room(room_id)
    if not room:
        raise ValueError("Room not found.")
    derived = _derive_room_status(int(room["capacity"]), int(room["occupied_beds"]), new_status)
    execute_query(
        "UPDATE rooms SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?;",
        (derived, room_id),
    )
    log_audit("STATUS_CHANGE", "room", room_id, f"Room {room['room_number']} -> {derived}", user_role)


def delete_room(room_id: int, user_role: str = "Admin") -> None:
    room = get_room(room_id)
    if not room:
        raise ValueError("Room not found.")
    if int(room["occupied_beds"]) > 0:
        raise ValueError(
            f"Cannot delete room '{room['room_number']}' while {room['occupied_beds']} bed(s) are occupied."
        )
    active = fetch_one(
        "SELECT COUNT(*) AS cnt FROM tenants WHERE room_id = ? AND status IN ('Active', 'Notice Period');",
        (room_id,),
    )
    if int((active or {}).get("cnt", 0)) > 0:
        raise ValueError("Cannot delete a room that has active tenants assigned.")

    with get_connection() as conn:
        conn.execute("DELETE FROM rooms WHERE id = ?;", (room_id,))
    log_audit("DELETE", "room", room_id, f"Deleted room {room['room_number']}", user_role)
