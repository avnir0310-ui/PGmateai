"""Service layer for App Settings, User/Role Management, API Key Saving, and Sample Data."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from config import save_env_values
from database import execute_query, fetch_all, fetch_one, get_connection, log_audit
from modules.complaint_service import create_complaint
from modules.inquiry_service import create_inquiry
from modules.maintenance_service import create_maintenance_request
from modules.payment_service import generate_monthly_rent, record_payment
from modules.property_service import create_property, create_room
from modules.tenant_service import create_tenant
from utils.helpers import current_billing_month
from utils.validation import validate_email, validate_required_text

USER_ROLES = ["Admin", "Property Manager", "Tenant"]


# ---------------------------------------------------------------------------
# App Settings (Rent Due Day & Late Fee Rules)
# ---------------------------------------------------------------------------

def get_app_settings() -> dict[str, Any]:
    rows = fetch_all("SELECT key, value FROM app_settings;")
    raw = {r["key"]: r["value"] for r in rows}
    return {
        "rent_due_day": int(raw.get("rent_due_day", "5") or 5),
        "late_fee_amount": float(raw.get("late_fee_amount", "200") or 200),
        "late_fee_grace_days": int(raw.get("late_fee_grace_days", "3") or 3),
        "late_fee_type": raw.get("late_fee_type", "Flat") or "Flat",
    }


def save_rent_rules(
    rent_due_day: int,
    late_fee_amount: float,
    late_fee_grace_days: int,
    late_fee_type: str,
    user_role: str = "Admin",
) -> None:
    if not (1 <= int(rent_due_day) <= 28):
        raise ValueError("Rent due day must be between 1 and 28.")
    if float(late_fee_amount) < 0:
        raise ValueError("Late fee amount cannot be negative.")
    if int(late_fee_grace_days) < 0:
        raise ValueError("Grace days cannot be negative.")
    if late_fee_type not in ("Flat", "Per Day"):
        raise ValueError("Late fee type must be Flat or Per Day.")

    updates = {
        "rent_due_day": str(int(rent_due_day)),
        "late_fee_amount": str(float(late_fee_amount)),
        "late_fee_grace_days": str(int(late_fee_grace_days)),
        "late_fee_type": late_fee_type,
    }
    with get_connection() as conn:
        for key, value in updates.items():
            conn.execute(
                """
                INSERT INTO app_settings (key, value, updated_at)
                VALUES (?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = CURRENT_TIMESTAMP;
                """,
                (key, value),
            )
    log_audit("UPDATE_SETTINGS", "app_settings", "rent_rules", str(updates), user_role)


def save_llm_config(
    api_key: str,
    provider: str = "gemini",
    model: str = "gemini-3.5-flash",
    user_role: str = "Admin",
) -> None:
    """Safely save LLM settings into .env without logging or echoing the API key."""
    updates: dict[str, str] = {
        "LLM_PROVIDER": provider.strip().lower() or "gemini",
        "LLM_MODEL": model.strip() or "gemini-3.5-flash",
    }
    if api_key.strip():
        updates["LLM_API_KEY"] = api_key.strip()
    save_env_values(updates)
    log_audit(
        "UPDATE_SETTINGS",
        "env",
        "llm_config",
        f"Updated LLM provider={updates['LLM_PROVIDER']} model={updates['LLM_MODEL']}",
        user_role,
    )


# ---------------------------------------------------------------------------
# User & Role Management
# ---------------------------------------------------------------------------

def list_users() -> list[dict[str, Any]]:
    return fetch_all(
        """
        SELECT
            u.*,
            COALESCE(p.name, 'All Properties') AS assigned_property_name,
            COALESCE(t.full_name, '') AS linked_tenant_name
        FROM users u
        LEFT JOIN properties p ON p.id = u.assigned_property_id
        LEFT JOIN tenants t ON t.id = u.tenant_id
        ORDER BY u.role ASC, u.full_name ASC;
        """
    )


def create_user(
    full_name: str,
    email: str,
    role: str,
    assigned_property_id: int | None = None,
    tenant_id: int | None = None,
    user_role: str = "Admin",
) -> int:
    for err in (
        validate_required_text(full_name, "Full Name"),
        validate_email(email, required=True),
    ):
        if err:
            raise ValueError(err)
    if role not in USER_ROLES:
        raise ValueError("Invalid role.")

    dup = fetch_one("SELECT id FROM users WHERE LOWER(email) = LOWER(?);", (email.strip(),))
    if dup:
        raise ValueError(f"A user with email '{email.strip()}' already exists.")

    uid = execute_query(
        """
        INSERT INTO users (full_name, email, role, assigned_property_id, tenant_id, is_active)
        VALUES (?, ?, ?, ?, ?, 1);
        """,
        (
            full_name.strip(),
            email.strip().lower(),
            role,
            assigned_property_id if role == "Property Manager" else None,
            tenant_id if role == "Tenant" else None,
        ),
    )
    log_audit("CREATE", "user", uid, f"Created user {full_name.strip()} ({role})", user_role)
    return uid


def toggle_user_active(user_id: int, is_active: bool, user_role: str = "Admin") -> None:
    execute_query(
        "UPDATE users SET is_active = ? WHERE id = ?;",
        (1 if is_active else 0, user_id),
    )
    log_audit("UPDATE", "user", user_id, f"Set active={is_active}", user_role)


def delete_user(user_id: int, user_role: str = "Admin") -> None:
    execute_query("DELETE FROM users WHERE id = ?;", (user_id,))
    log_audit("DELETE", "user", user_id, f"Deleted user #{user_id}", user_role)


# ---------------------------------------------------------------------------
# Sample Data Loader & Cleaner (Never touches real user data!)
# ---------------------------------------------------------------------------

def has_sample_data() -> bool:
    row = fetch_one("SELECT COUNT(*) AS cnt FROM properties WHERE is_sample = 1;")
    return int((row or {}).get("cnt", 0)) > 0


def load_sample_data(user_role: str = "Admin") -> dict[str, int]:
    """Insert realistic PG sample data tagged with is_sample=1 so users can test every page."""
    if has_sample_data():
        raise ValueError("Sample data is already loaded. Clear sample data first if you want to reload it.")

    today = date.today()
    month = current_billing_month()

    # 1. Properties
    p1 = create_property(
        name="Sunrise Executive PG",
        address="42 100 Feet Road, Indiranagar",
        city="Bengaluru",
        property_type="Co-living",
        description="Modern executive PG near Indiranagar Metro with high-speed Wi-Fi and housekeeping.",
        facilities="Wi-Fi, Power Backup, CCTV, Washing Machine, Meals, RO Water, Lift",
        owner_name="Rajesh Kulkarni",
        owner_phone="9845012345",
        owner_email="rajesh@pgmate.demo",
        user_role=user_role,
        is_sample=1,
    )
    p2 = create_property(
        name="GreenView Girls Residency",
        address="18 Baner Road, Near Balewadi High Street",
        city="Pune",
        property_type="Girls PG",
        description="Safe, clean girls PG with biometric entry, nutritious food, and study desks.",
        facilities="Wi-Fi, Biometric Access, CCTV, 3-Time Meals, Laundry, Warden 24x7",
        owner_name="Meera Deshmukh",
        owner_phone="9822098765",
        owner_email="meera@pgmate.demo",
        user_role=user_role,
        is_sample=1,
    )

    # 2. Rooms
    r101 = create_room(p1, "101", "Single", 1, 14000, "AC, Attached Bath, Desk, Wardrobe", "Available", user_role, 1)
    r102 = create_room(p1, "102", "Double Sharing", 2, 9000, "AC, Wi-Fi, Balcony, Geyser", "Available", user_role, 1)
    r103 = create_room(p1, "103", "Triple Sharing", 3, 7000, "Wi-Fi, Wardrobe, Geyser", "Available", user_role, 1)
    r204 = create_room(p1, "204", "Double Sharing", 2, 9500, "AC, Attached Bath, Smart TV", "Available", user_role, 1)

    r201 = create_room(p2, "201", "Single", 1, 12500, "Attached Bath, Study Table, Wi-Fi", "Available", user_role, 1)
    r202 = create_room(p2, "202", "Double Sharing", 2, 8500, "AC, Wardrobe, Balcony", "Available", user_role, 1)
    create_room(p2, "203", "Triple Sharing", 3, 6500, "Wi-Fi, Cupboards, Geyser", "Maintenance", user_role, 1)

    # 3. Tenants
    t1, _ = create_tenant(
        "Aarav Sharma", "9876543210", p1, r101, (today - timedelta(days=95)).isoformat(),
        14000, 28000, "aarav.sharma@example.com", "Male", "Aadhaar-XXXX-4521",
        "Vikram Sharma - 9876500011", 11, "Software Engineer, prefers quiet floor", user_role, 1,
    )
    t2, _ = create_tenant(
        "Rohan Verma", "9876543211", p1, r102, (today - timedelta(days=60)).isoformat(),
        9000, 18000, "rohan.verma@example.com", "Male", "PAN-XXXX-8812",
        "Sunita Verma - 9876500012", 11, "Works hybrid schedule", user_role, 1,
    )
    t3, _ = create_tenant(
        "Karthik Nair", "9876543212", p1, r204, (today - timedelta(days=40)).isoformat(),
        9500, 19000, "karthik.nair@example.com", "Male", "Aadhaar-XXXX-3319",
        "Suresh Nair - 9876500013", 6, "Needs parking slot", user_role, 1,
    )
    t4, _ = create_tenant(
        "Ananya Iyer", "9876543213", p2, r201, (today - timedelta(days=120)).isoformat(),
        12500, 25000, "ananya.iyer@example.com", "Female", "Aadhaar-XXXX-7740",
        "Lakshmi Iyer - 9876500014", 11, "MBA student", user_role, 1,
    )
    t5, _ = create_tenant(
        "Sneha Patil", "9876543214", p2, r202, (today - timedelta(days=35)).isoformat(),
        8500, 17000, "sneha.patil@example.com", "Female", "Driving License-XXXX-1190",
        "Prakash Patil - 9876500015", 11, "", user_role, 1,
    )

    # 4. Generate Current Month Rent & Record Mix of Paid / Partial / Pending-Overdue
    generate_monthly_rent(month, user_role=user_role)
    with get_connection() as conn:
        conn.execute(
            "UPDATE rent_records SET is_sample = 1 WHERE tenant_id IN (?, ?, ?, ?, ?);",
            (t1, t2, t3, t4, t5),
        )

    rent_rows = fetch_all(
        "SELECT id, tenant_id, rent_amount, late_fee FROM rent_records WHERE billing_month = ? AND is_sample = 1;",
        (month,),
    )
    rent_by_tenant = {r["tenant_id"]: r for r in rent_rows}

    # Paid in full: Aarav & Ananya
    for tid, method, ref in ((t1, "UPI", "UPI2026110101"), (t4, "Bank Transfer", "NEFT88912")):
        rr = rent_by_tenant.get(tid)
        if rr:
            total = float(rr["rent_amount"]) + float(rr["late_fee"])
            record_payment(
                rr["id"], total, today.isoformat(), method, ref, "Admin", False, "Monthly rent cleared", user_role, 1
            )

    # Partially paid: Rohan (5000 of 9000+)
    if t2 in rent_by_tenant:
        record_payment(
            rent_by_tenant[t2]["id"], 5000, today.isoformat(), "UPI", "UPI2026110444",
            "Admin", False, "Partial transfer, balance promised this week", user_role, 1,
        )
    # Karthik & Sneha remain Pending/Overdue so defaulters list & AI queries have real unpaid items!

    # 5. Rental Inquiries
    create_inquiry(
        "Rahul Deshpande", "9811122233", 9000, p1, "Double Sharing",
        (today + timedelta(days=10)).isoformat(), (today + timedelta(days=2)).isoformat(),
        1, "rahul.d@example.com", "WhatsApp", "Looking for AC room near metro", "Visit Scheduled", user_role, 1,
    )
    create_inquiry(
        "Pooja Kulkarni", "9811122244", 8500, p2, "Double Sharing",
        (today + timedelta(days=15)).isoformat(), "", 1, "pooja.k@example.com",
        "Google Maps", "Prefers meals included", "New", user_role, 1,
    )
    create_inquiry(
        "Siddharth Joshi", "9811122255", 14000, p1, "Single",
        (today + timedelta(days=5)).isoformat(), "", 1, "",
        "Phone Call", "Asked about single occupancy availability", "Contacted", user_role, 1,
    )

    # 6. Maintenance Requests
    create_maintenance_request(
        p1, "Plumbing", "Bathroom washbasin tap is leaking continuously.", "High",
        r204, t3, "Ramesh Plumber", user_role, 1,
    )
    create_maintenance_request(
        p1, "Wi-Fi/Internet", "2nd floor router disconnects intermittently in the evening.", "Medium",
        r102, t2, "ACT Broadband Support", user_role, 1,
    )
    create_maintenance_request(
        p2, "Electrical", "Study lamp socket sparks when plugged in.", "Emergency",
        r201, t4, "", user_role, 1,
    )

    # 7. Complaints
    create_complaint(
        p1, "Noise", "Loud music in corridor after 11 PM on weekdays.", "High", t1, user_role, 1
    )
    create_complaint(
        p2, "Food issues", "Dinner chapatis were served cold twice this week.", "Medium", t5, user_role, 1
    )

    log_audit("LOAD_SAMPLE_DATA", "system", "sample", "Loaded sample PG dataset", user_role)
    return {
        "properties": 2,
        "rooms": 7,
        "tenants": 5,
        "inquiries": 3,
        "maintenance": 3,
        "complaints": 2,
    }


def clear_sample_data(user_role: str = "Admin") -> int:
    """Delete ONLY rows tagged is_sample=1 in safe foreign-key order."""
    if not has_sample_data():
        return 0

    tables_in_order = [
        "payments",
        "rent_records",
        "maintenance_requests",
        "complaints",
        "inquiries",
        "tenants",
        "rooms",
        "properties",
    ]
    deleted = 0
    with get_connection() as conn:
        # Clear any user links pointing to sample records first
        conn.execute(
            "UPDATE users SET assigned_property_id = NULL WHERE assigned_property_id IN (SELECT id FROM properties WHERE is_sample = 1);"
        )
        conn.execute(
            "UPDATE users SET tenant_id = NULL WHERE tenant_id IN (SELECT id FROM tenants WHERE is_sample = 1);"
        )
        for table in tables_in_order:
            cursor = conn.execute(f"DELETE FROM {table} WHERE is_sample = 1;")
            deleted += cursor.rowcount

    log_audit("CLEAR_SAMPLE_DATA", "system", "sample", f"Removed {deleted} sample records", user_role)
    return deleted
