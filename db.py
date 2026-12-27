"""
db.py - Database setup for CamFind (Hidden-Zone Auto-Match + 2-Way Hardware Box).

Supports:
- SQLite (campusfind.db) locally in VS Code
- PostgreSQL (DATABASE_URL / POSTGRES_URL) on Vercel
"""

import json
import os
import random
import sqlite3
import ssl
from datetime import datetime, timedelta
from urllib.parse import urlparse

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE_URL = os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_URL") or ""
IS_POSTGRES = DATABASE_URL.startswith("postgres://") or DATABASE_URL.startswith("postgresql://")

if os.environ.get("VERCEL"):
    DATABASE_PATH = "/tmp/campusfind.db"
    UPLOAD_FOLDER = "/tmp/uploads"
else:
    DATABASE_PATH = os.path.join(BASE_DIR, "campusfind.db")
    UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")

# Zone keypad mapping (1-5 on hardware keypad) + extra web zones
HARDWARE_ZONES = {
    "1": "Main Library",
    "2": "Central Canteen",
    "3": "Main Academic Block",
    "4": "Computer Laboratory",
    "5": "Classroom Block",
}

CAMPUS_LOCATION_OPTIONS = [
    "Main Library",
    "Central Canteen",
    "Main Academic Block",
    "Computer Laboratory",
    "Classroom Block",
    "Engineering Workshop",
    "Other Campus Area",
]

# Item keypad mapping (1-5 on hardware keypad)
HARDWARE_PRESETS = {
    "1": ("Pen / Stationery", "Stationery & Books", "Stationery item logged via the CamFind Box."),
    "2": ("Calculator / Electronics", "Electronics", "Electronic item logged via the CamFind Box."),
    "3": ("Water Bottle", "Bottles & Containers", "Water bottle logged via the CamFind Box."),
    "4": ("ID Card / Keys", "ID & Cards", "ID card or keys logged via the CamFind Box."),
    "5": ("Campus Item", "Other", "Item logged via the CamFind Box."),
}


class DictRow(dict):
    pass


class CompatCursor:
    def __init__(self, raw_cursor, is_postgres=False):
        self._cur = raw_cursor
        self._is_pg = is_postgres

    def execute(self, sql, params=()):
        if self._is_pg:
            sql = sql.replace("?", "%s")
        self._cur.execute(sql, tuple(params) if params else ())
        return self

    def fetchone(self):
        row = self._cur.fetchone()
        if row is None:
            return None
        if self._is_pg:
            cols = [d[0] for d in self._cur.description]
            return DictRow(zip(cols, row))
        return row

    def fetchall(self):
        rows = self._cur.fetchall()
        if self._is_pg:
            cols = [d[0] for d in self._cur.description]
            return [DictRow(zip(cols, r)) for r in rows]
        return rows

    @property
    def lastrowid(self):
        return getattr(self._cur, "lastrowid", None)


class CompatConnection:
    def __init__(self, raw_conn, is_postgres=False):
        self._conn = raw_conn
        self.is_postgres = is_postgres

    def cursor(self):
        return CompatCursor(self._conn.cursor(), self.is_postgres)

    def execute(self, sql, params=()):
        cur = self.cursor()
        cur.execute(sql, params)
        return cur

    def commit(self):
        self._conn.commit()

    def close(self):
        self._conn.close()


def get_db_connection():
    if IS_POSTGRES:
        import pg8000.dbapi

        parsed = urlparse(DATABASE_URL)
        use_ssl = "sslmode=require" in DATABASE_URL or (parsed.hostname not in ("localhost", "127.0.0.1"))
        ssl_ctx = ssl.create_default_context() if use_ssl else None
        raw_conn = pg8000.dbapi.connect(
            user=parsed.username,
            password=parsed.password,
            host=parsed.hostname,
            port=parsed.port or 5432,
            database=(parsed.path or "").lstrip("/"),
            ssl_context=ssl_ctx,
        )
        return CompatConnection(raw_conn, is_postgres=True)

    raw_conn = sqlite3.connect(DATABASE_PATH)
    raw_conn.row_factory = sqlite3.Row
    raw_conn.execute("PRAGMA foreign_keys = ON;")
    return CompatConnection(raw_conn, is_postgres=False)


def insert_returning_id(conn, sql, params):
    if conn.is_postgres:
        row = conn.execute(f"{sql.rstrip().rstrip(';')} RETURNING id", params).fetchone()
        return row["id"] if row else None
    cur = conn.execute(sql, params)
    return cur.lastrowid


def generate_pickup_code(conn):
    """Generate a unique 4-digit pickup code (1000-9999) for box verification."""
    while True:
        code = str(random.randint(1000, 9999))
        exists = conn.execute(
            "SELECT 1 FROM items WHERE pickup_code = ? AND status != 'Returned'",
            (code,),
        ).fetchone()
        if not exists:
            return code


def init_db():
    os.makedirs(UPLOAD_FOLDER, exist_ok=True)
    conn = get_db_connection()
    pk = "SERIAL PRIMARY KEY" if conn.is_postgres else "INTEGER PRIMARY KEY AUTOINCREMENT"
    blob_type = "BYTEA" if conn.is_postgres else "BLOB"

    # 1. Items table (location_zone, roll_no, and pickup_code are hidden from public listings)
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS items (
            id {pk},
            reference_code TEXT UNIQUE NOT NULL,
            report_type TEXT NOT NULL CHECK(report_type IN ('lost', 'found')),
            title TEXT NOT NULL,
            category TEXT NOT NULL,
            item_date TEXT NOT NULL,
            location TEXT NOT NULL,
            location_zone TEXT NOT NULL DEFAULT 'Main Academic Block',
            description TEXT NOT NULL,
            box_code TEXT DEFAULT '',
            roll_no TEXT DEFAULT '',
            pickup_code TEXT DEFAULT '',
            matched_item_id INTEGER DEFAULT NULL,
            failed_attempts INTEGER NOT NULL DEFAULT 0,
            image_paths TEXT NOT NULL DEFAULT '[]',
            status TEXT NOT NULL DEFAULT 'Active'
                CHECK(status IN ('Active', 'Match Found', 'Ready for Pickup', 'Returned', 'Locked')),
            is_sample INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            returned_at TEXT DEFAULT NULL
        );
        """
    )

    # 2. Persistent Uploaded Images table
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS uploaded_images (
            filename TEXT PRIMARY KEY,
            content_type TEXT NOT NULL,
            data {blob_type} NOT NULL,
            created_at TEXT NOT NULL
        );
        """
    )

    # 3. Claims table (stores claimant Roll No. & guessed zone for anti-cheat audit)
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS claims (
            id {pk},
            item_id INTEGER NOT NULL REFERENCES items (id) ON DELETE CASCADE,
            claim_reference TEXT UNIQUE NOT NULL,
            roll_no TEXT NOT NULL,
            claimed_zone TEXT NOT NULL,
            ownership_explanation TEXT NOT NULL,
            claimant_contact TEXT DEFAULT '',
            created_at TEXT NOT NULL
        );
        """
    )

    # 4. Live Hardware Box Events table
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS hardware_events (
            id {pk},
            event_type TEXT NOT NULL,
            summary TEXT NOT NULL,
            item_id INTEGER DEFAULT NULL,
            acknowledged INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        """
    )

    # Seed realistic sample items if empty (public descriptions omit hidden zone)
    item_count = conn.execute("SELECT COUNT(*) AS cnt FROM items").fetchone()
    total_items = item_count["cnt"] if isinstance(item_count, dict) else item_count[0]
    if total_items == 0:
        now = datetime.now()
        today = now.date()
        sample_items = [
            (
                "CF-2026-0001", "found", "Black scientific calculator", "Electronics",
                (today - timedelta(days=1)).isoformat(),
                "CamFind Drop Box", "Main Library",
                "Black Casio scientific calculator dropped at the CamFind Box. Verify campus zone to claim.",
                "2", "", "4182", json.dumps(["sample/calculator.jpg"]), "Active", 1,
                (now - timedelta(days=1, hours=3)).isoformat(), None,
            ),
            (
                "CF-2026-0002", "lost", "Blue insulated water bottle", "Bottles & Containers",
                (today - timedelta(days=2)).isoformat(),
                "Online Report", "Central Canteen",
                "Matte blue stainless-steel water bottle (750 ml) reported lost on campus.",
                "", "23CS018", "", json.dumps(["sample/water_bottle.jpg"]), "Active", 1,
                (now - timedelta(days=2, hours=2)).isoformat(), None,
            ),
            (
                "CF-2026-0003", "found", "Spiral-bound engineering notebook", "Stationery & Books",
                (today - timedelta(days=2)).isoformat(),
                "CamFind Drop Box", "Classroom Block",
                "Dark grey A4 spiral notebook with circuit diagrams inside.",
                "1", "", "5294", json.dumps(["sample/notebook.jpg"]), "Active", 1,
                (now - timedelta(days=2, hours=5)).isoformat(), None,
            ),
            (
                "CF-2026-0004", "lost", "Student ID card (details redacted)", "ID & Cards",
                (today - timedelta(days=3)).isoformat(),
                "Online Report", "Main Academic Block",
                "Student ID card in a clear sleeve with a navy lanyard.",
                "", "23EC042", "", json.dumps(["sample/id_card.svg"]), "Active", 1,
                (now - timedelta(days=3, hours=1)).isoformat(), None,
            ),
            (
                "CF-2026-0005", "found", "Silver USB flash drive (32GB)", "Electronics",
                (today - timedelta(days=4)).isoformat(),
                "CamFind Drop Box", "Computer Laboratory",
                "Compact silver metal USB drive returned to verified owner.",
                "2", "", "7731", json.dumps(["sample/usb_drive.jpg"]), "Returned", 1,
                (now - timedelta(days=4, hours=8)).isoformat(),
                (now - timedelta(days=3, hours=14)).isoformat(),
            ),
        ]

        for it in sample_items:
            conn.execute(
                """
                INSERT INTO items (
                    reference_code, report_type, title, category, item_date,
                    location, location_zone, description, box_code, roll_no, pickup_code,
                    image_paths, status, is_sample, created_at, returned_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                it,
            )

    conn.commit()
    conn.close()


if __name__ == "__main__":
    init_db()
    backend = "PostgreSQL (DATABASE_URL)" if IS_POSTGRES else f"SQLite ({DATABASE_PATH})"
    print(f"Database initialized using: {backend}")
