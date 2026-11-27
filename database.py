"""SQLite database connection, schema initialization, non-destructive migrations, and helpers."""

from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
import tempfile
from typing import Any, Iterator, Sequence

from config import DATABASE_PATH


class DatabaseError(Exception):
    """Raised when a database operation fails."""


def get_db_path() -> Path:
    """Ensure the database parent folder exists and is writable; fall back to temp dir on read-only cloud mounts."""
    try:
        DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
        if os.access(DATABASE_PATH.parent, os.W_OK):
            return DATABASE_PATH
    except OSError:
        pass
    fallback_dir = Path(tempfile.gettempdir()) / "pgmate_ai"
    fallback_dir.mkdir(parents=True, exist_ok=True)
    return fallback_dir / DATABASE_PATH.name


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    """Yield a SQLite connection with foreign keys enabled and dict-like rows."""
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(get_db_path(), timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        yield conn
        conn.commit()
    except sqlite3.Error as exc:
        if conn is not None:
            conn.rollback()
        raise DatabaseError(f"Database operation failed: {exc}") from exc
    finally:
        if conn is not None:
            conn.close()


def fetch_all(query: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
    """Run a SELECT query and return all matching rows as dictionaries."""
    with get_connection() as conn:
        rows = conn.execute(query, params).fetchall()
        return [dict(row) for row in rows]


def fetch_one(query: str, params: Sequence[Any] = ()) -> dict[str, Any] | None:
    """Run a SELECT query and return the first matching row as a dictionary."""
    with get_connection() as conn:
        row = conn.execute(query, params).fetchone()
        return dict(row) if row is not None else None


def execute_query(query: str, params: Sequence[Any] = ()) -> int:
    """Run an INSERT, UPDATE, or DELETE statement and return lastrowid or rowcount."""
    with get_connection() as conn:
        cursor = conn.execute(query, params)
        return cursor.lastrowid if cursor.lastrowid else cursor.rowcount


SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS properties (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE,
        address TEXT NOT NULL,
        city TEXT NOT NULL,
        property_type TEXT NOT NULL DEFAULT 'PG / Hostel',
        description TEXT DEFAULT '',
        facilities TEXT DEFAULT '',
        owner_name TEXT DEFAULT '',
        owner_phone TEXT DEFAULT '',
        owner_email TEXT DEFAULT '',
        is_sample INTEGER NOT NULL DEFAULT 0 CHECK (is_sample IN (0, 1)),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        full_name TEXT NOT NULL,
        email TEXT NOT NULL UNIQUE,
        password_hash TEXT DEFAULT '',
        role TEXT NOT NULL CHECK (role IN ('Admin', 'Property Manager', 'Tenant')),
        assigned_property_id INTEGER,
        tenant_id INTEGER,
        is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (assigned_property_id) REFERENCES properties(id) ON DELETE SET NULL
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS rooms (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        property_id INTEGER NOT NULL,
        room_number TEXT NOT NULL,
        room_type TEXT NOT NULL,
        capacity INTEGER NOT NULL CHECK (capacity > 0),
        occupied_beds INTEGER NOT NULL DEFAULT 0 CHECK (occupied_beds >= 0 AND occupied_beds <= capacity),
        rent_amount REAL NOT NULL CHECK (rent_amount >= 0),
        amenities TEXT DEFAULT '',
        status TEXT NOT NULL DEFAULT 'Available'
            CHECK (status IN ('Available', 'Partially Occupied', 'Occupied', 'Full', 'Maintenance')),
        is_sample INTEGER NOT NULL DEFAULT 0 CHECK (is_sample IN (0, 1)),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (property_id, room_number),
        FOREIGN KEY (property_id) REFERENCES properties(id) ON DELETE RESTRICT
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS tenants (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        tenant_code TEXT NOT NULL UNIQUE,
        full_name TEXT NOT NULL,
        phone TEXT NOT NULL,
        email TEXT DEFAULT '',
        gender TEXT DEFAULT '',
        id_proof TEXT DEFAULT '',
        emergency_contact TEXT DEFAULT '',
        property_id INTEGER NOT NULL,
        room_id INTEGER,
        move_in_date TEXT NOT NULL,
        move_out_date TEXT,
        rent_amount REAL NOT NULL CHECK (rent_amount >= 0),
        security_deposit REAL NOT NULL DEFAULT 0 CHECK (security_deposit >= 0),
        lease_duration_months INTEGER NOT NULL DEFAULT 11 CHECK (lease_duration_months > 0),
        status TEXT NOT NULL DEFAULT 'Active'
            CHECK (status IN ('Active', 'Notice Period', 'Moved Out')),
        notes TEXT DEFAULT '',
        user_id INTEGER,
        is_sample INTEGER NOT NULL DEFAULT 0 CHECK (is_sample IN (0, 1)),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (property_id) REFERENCES properties(id) ON DELETE RESTRICT,
        FOREIGN KEY (room_id) REFERENCES rooms(id) ON DELETE SET NULL,
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE SET NULL
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS inquiries (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        phone TEXT NOT NULL,
        email TEXT DEFAULT '',
        preferred_property_id INTEGER,
        preferred_room_type TEXT DEFAULT '',
        budget REAL DEFAULT 0 CHECK (budget >= 0),
        move_in_date TEXT DEFAULT '',
        occupants INTEGER NOT NULL DEFAULT 1 CHECK (occupants > 0),
        source TEXT DEFAULT 'Walk-in',
        visit_date TEXT DEFAULT '',
        notes TEXT DEFAULT '',
        status TEXT NOT NULL DEFAULT 'New'
            CHECK (status IN (
                'New', 'Contacted', 'Visit Scheduled', 'Interested',
                'Booked', 'Converted', 'Lost', 'Rejected', 'Closed'
            )),
        converted_tenant_id INTEGER,
        is_sample INTEGER NOT NULL DEFAULT 0 CHECK (is_sample IN (0, 1)),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (preferred_property_id) REFERENCES properties(id) ON DELETE SET NULL,
        FOREIGN KEY (converted_tenant_id) REFERENCES tenants(id) ON DELETE SET NULL
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS rent_records (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        tenant_id INTEGER NOT NULL,
        property_id INTEGER NOT NULL,
        room_id INTEGER,
        billing_month TEXT NOT NULL,
        due_date TEXT NOT NULL,
        rent_amount REAL NOT NULL CHECK (rent_amount >= 0),
        amount_paid REAL NOT NULL DEFAULT 0 CHECK (amount_paid >= 0),
        advance_applied REAL NOT NULL DEFAULT 0 CHECK (advance_applied >= 0),
        late_fee REAL NOT NULL DEFAULT 0 CHECK (late_fee >= 0),
        status TEXT NOT NULL DEFAULT 'Pending'
            CHECK (status IN ('Paid', 'Partially Paid', 'Pending', 'Overdue')),
        notes TEXT DEFAULT '',
        is_sample INTEGER NOT NULL DEFAULT 0 CHECK (is_sample IN (0, 1)),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (tenant_id, billing_month),
        FOREIGN KEY (tenant_id) REFERENCES tenants(id) ON DELETE RESTRICT,
        FOREIGN KEY (property_id) REFERENCES properties(id) ON DELETE RESTRICT,
        FOREIGN KEY (room_id) REFERENCES rooms(id) ON DELETE SET NULL
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS payments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        rent_record_id INTEGER,
        tenant_id INTEGER NOT NULL,
        amount REAL NOT NULL CHECK (amount > 0),
        payment_date TEXT NOT NULL,
        payment_method TEXT NOT NULL DEFAULT 'UPI',
        reference_number TEXT DEFAULT '',
        is_advance INTEGER NOT NULL DEFAULT 0 CHECK (is_advance IN (0, 1)),
        verified_by TEXT DEFAULT '',
        notes TEXT DEFAULT '',
        is_sample INTEGER NOT NULL DEFAULT 0 CHECK (is_sample IN (0, 1)),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (rent_record_id) REFERENCES rent_records(id) ON DELETE SET NULL,
        FOREIGN KEY (tenant_id) REFERENCES tenants(id) ON DELETE RESTRICT
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS maintenance_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ticket_code TEXT NOT NULL UNIQUE,
        tenant_id INTEGER,
        property_id INTEGER NOT NULL,
        room_id INTEGER,
        category TEXT NOT NULL CHECK (category IN (
            'Plumbing', 'Electrical', 'Wi-Fi/Internet', 'Cleaning',
            'Furniture', 'Appliance', 'Security', 'Other'
        )),
        description TEXT NOT NULL,
        priority TEXT NOT NULL DEFAULT 'Medium'
            CHECK (priority IN ('Low', 'Medium', 'High', 'Emergency')),
        date_reported TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        assigned_to TEXT DEFAULT '',
        status TEXT NOT NULL DEFAULT 'Open'
            CHECK (status IN ('Open', 'Assigned', 'In Progress', 'On Hold', 'Resolved', 'Closed')),
        resolution_notes TEXT DEFAULT '',
        completion_date TEXT,
        is_sample INTEGER NOT NULL DEFAULT 0 CHECK (is_sample IN (0, 1)),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (tenant_id) REFERENCES tenants(id) ON DELETE SET NULL,
        FOREIGN KEY (property_id) REFERENCES properties(id) ON DELETE RESTRICT,
        FOREIGN KEY (room_id) REFERENCES rooms(id) ON DELETE SET NULL
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS complaints (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        complaint_code TEXT NOT NULL UNIQUE,
        tenant_id INTEGER,
        property_id INTEGER NOT NULL,
        category TEXT NOT NULL CHECK (category IN (
            'Noise', 'Cleanliness', 'Water issues', 'Food issues',
            'Security', 'Room issues', 'Staff issues', 'Other'
        )),
        description TEXT NOT NULL,
        priority TEXT NOT NULL DEFAULT 'Medium'
            CHECK (priority IN ('Low', 'Medium', 'High', 'Emergency')),
        submitted_date TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        status TEXT NOT NULL DEFAULT 'Submitted'
            CHECK (status IN ('Submitted', 'Acknowledged', 'Under Review', 'In Progress', 'Resolved', 'Closed')),
        assigned_to TEXT DEFAULT '',
        admin_response TEXT DEFAULT '',
        resolution TEXT DEFAULT '',
        is_sample INTEGER NOT NULL DEFAULT 0 CHECK (is_sample IN (0, 1)),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (tenant_id) REFERENCES tenants(id) ON DELETE SET NULL,
        FOREIGN KEY (property_id) REFERENCES properties(id) ON DELETE RESTRICT
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        session_id TEXT NOT NULL,
        role TEXT NOT NULL CHECK (role IN ('user', 'assistant', 'system', 'tool')),
        content TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE SET NULL
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS audit_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        user_role TEXT NOT NULL DEFAULT 'Admin',
        action TEXT NOT NULL,
        entity_type TEXT NOT NULL,
        entity_id TEXT DEFAULT '',
        details TEXT DEFAULT '',
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE SET NULL
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS app_settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_rooms_property ON rooms(property_id);",
    "CREATE INDEX IF NOT EXISTS idx_tenants_property_status ON tenants(property_id, status);",
    "CREATE INDEX IF NOT EXISTS idx_inquiries_status ON inquiries(status);",
    "CREATE INDEX IF NOT EXISTS idx_rent_records_month_status ON rent_records(billing_month, status);",
    "CREATE INDEX IF NOT EXISTS idx_maintenance_status ON maintenance_requests(status);",
    "CREATE INDEX IF NOT EXISTS idx_complaints_status ON complaints(status);",
)

DEFAULT_APP_SETTINGS: dict[str, str] = {
    "rent_due_day": "5",
    "late_fee_amount": "200",
    "late_fee_grace_days": "3",
    "late_fee_type": "Flat",
}


def _get_table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    rows = conn.execute(f"PRAGMA table_info({table});").fetchall()
    return {row["name"] for row in rows}


def _table_sql(conn: sqlite3.Connection, table: str) -> str:
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?;",
        (table,),
    ).fetchone()
    return str(row["sql"]) if row and row["sql"] else ""


def _add_column_if_missing(
    conn: sqlite3.Connection, table: str, column: str, definition: str
) -> None:
    if column not in _get_table_columns(conn, table):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition};")


def _migrate_check_constraints(conn: sqlite3.Connection) -> None:
    """Safely widen CHECK constraints on existing Phase 1 DBs without losing rows."""
    rooms_sql = _table_sql(conn, "rooms")
    if rooms_sql and "'Occupied'" not in rooms_sql:
        conn.execute("PRAGMA foreign_keys = OFF;")
        conn.execute(
            """
            CREATE TABLE rooms_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                property_id INTEGER NOT NULL,
                room_number TEXT NOT NULL,
                room_type TEXT NOT NULL,
                capacity INTEGER NOT NULL CHECK (capacity > 0),
                occupied_beds INTEGER NOT NULL DEFAULT 0 CHECK (occupied_beds >= 0 AND occupied_beds <= capacity),
                rent_amount REAL NOT NULL CHECK (rent_amount >= 0),
                amenities TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'Available'
                    CHECK (status IN ('Available', 'Partially Occupied', 'Occupied', 'Full', 'Maintenance')),
                is_sample INTEGER NOT NULL DEFAULT 0 CHECK (is_sample IN (0, 1)),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (property_id, room_number),
                FOREIGN KEY (property_id) REFERENCES properties(id) ON DELETE RESTRICT
            );
            """
        )
        old_cols = _get_table_columns(conn, "rooms")
        common = [
            c
            for c in [
                "id", "property_id", "room_number", "room_type", "capacity",
                "occupied_beds", "rent_amount", "amenities", "status",
                "is_sample", "created_at", "updated_at",
            ]
            if c in old_cols
        ]
        cols_csv = ", ".join(common)
        conn.execute(f"INSERT INTO rooms_new ({cols_csv}) SELECT {cols_csv} FROM rooms;")
        conn.execute("DROP TABLE rooms;")
        conn.execute("ALTER TABLE rooms_new RENAME TO rooms;")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_rooms_property ON rooms(property_id);")
        conn.execute("PRAGMA foreign_keys = ON;")

    inquiries_sql = _table_sql(conn, "inquiries")
    if inquiries_sql and "'Converted'" not in inquiries_sql:
        conn.execute("PRAGMA foreign_keys = OFF;")
        conn.execute(
            """
            CREATE TABLE inquiries_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                phone TEXT NOT NULL,
                email TEXT DEFAULT '',
                preferred_property_id INTEGER,
                preferred_room_type TEXT DEFAULT '',
                budget REAL DEFAULT 0 CHECK (budget >= 0),
                move_in_date TEXT DEFAULT '',
                occupants INTEGER NOT NULL DEFAULT 1 CHECK (occupants > 0),
                source TEXT DEFAULT 'Walk-in',
                visit_date TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'New'
                    CHECK (status IN (
                        'New', 'Contacted', 'Visit Scheduled', 'Interested',
                        'Booked', 'Converted', 'Lost', 'Rejected', 'Closed'
                    )),
                converted_tenant_id INTEGER,
                is_sample INTEGER NOT NULL DEFAULT 0 CHECK (is_sample IN (0, 1)),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (preferred_property_id) REFERENCES properties(id) ON DELETE SET NULL,
                FOREIGN KEY (converted_tenant_id) REFERENCES tenants(id) ON DELETE SET NULL
            );
            """
        )
        old_cols = _get_table_columns(conn, "inquiries")
        common = [
            c
            for c in [
                "id", "name", "phone", "email", "preferred_property_id",
                "preferred_room_type", "budget", "move_in_date", "occupants",
                "source", "visit_date", "notes", "status", "converted_tenant_id",
                "is_sample", "created_at", "updated_at",
            ]
            if c in old_cols
        ]
        cols_csv = ", ".join(common)
        conn.execute(
            f"INSERT INTO inquiries_new ({cols_csv}) SELECT {cols_csv} FROM inquiries;"
        )
        conn.execute("DROP TABLE inquiries;")
        conn.execute("ALTER TABLE inquiries_new RENAME TO inquiries;")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_inquiries_status ON inquiries(status);")
        conn.execute("PRAGMA foreign_keys = ON;")


def _run_migrations(conn: sqlite3.Connection) -> None:
    """Apply non-destructive schema upgrades for existing SQLite databases."""
    _add_column_if_missing(conn, "tenants", "id_proof", "TEXT DEFAULT ''")
    _add_column_if_missing(conn, "users", "tenant_id", "INTEGER")
    for table in (
        "properties",
        "rooms",
        "tenants",
        "inquiries",
        "rent_records",
        "payments",
        "maintenance_requests",
        "complaints",
    ):
        _add_column_if_missing(
            conn, table, "is_sample", "INTEGER NOT NULL DEFAULT 0"
        )
    _migrate_check_constraints(conn)

    for key, value in DEFAULT_APP_SETTINGS.items():
        conn.execute(
            "INSERT OR IGNORE INTO app_settings (key, value) VALUES (?, ?);",
            (key, value),
        )


def log_audit(
    action: str,
    entity_type: str,
    entity_id: str | int = "",
    details: str = "",
    user_role: str = "Admin",
    user_id: int | None = None,
) -> None:
    """Record an entry in audit_logs without interrupting primary workflows."""
    try:
        execute_query(
            """
            INSERT INTO audit_logs (user_id, user_role, action, entity_type, entity_id, details)
            VALUES (?, ?, ?, ?, ?, ?);
            """,
            (user_id, user_role, action, entity_type, str(entity_id), details),
        )
    except DatabaseError:
        pass


def init_db() -> None:
    """Create all database tables, indexes, and non-destructive migrations."""
    with get_connection() as conn:
        for statement in SCHEMA_STATEMENTS:
            conn.execute(statement)
        _run_migrations(conn)


def get_table_row_counts() -> dict[str, int]:
    """Return row counts for all core application tables."""
    tables = [
        "users",
        "properties",
        "rooms",
        "tenants",
        "inquiries",
        "rent_records",
        "payments",
        "maintenance_requests",
        "complaints",
        "messages",
        "audit_logs",
        "app_settings",
    ]
    counts: dict[str, int] = {}
    with get_connection() as conn:
        for table in tables:
            row = conn.execute(f"SELECT COUNT(*) AS cnt FROM {table};").fetchone()
            counts[table] = int(row["cnt"]) if row else 0
    return counts
