"""
db.py - Clean, beginner-friendly database setup for CamFind (Software + Hardware Box).

Supports:
- SQLite (campusfind.db) locally in VS Code
- PostgreSQL (DATABASE_URL / POSTGRES_URL) on Vercel
"""

import json
import os
import sqlite3
import ssl
from datetime import datetime, timedelta
from urllib.parse import urlparse
from werkzeug.security import generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE_URL = os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_URL") or ""
IS_POSTGRES = DATABASE_URL.startswith("postgres://") or DATABASE_URL.startswith("postgresql://")

if os.environ.get("VERCEL"):
    DATABASE_PATH = "/tmp/campusfind.db"
    UPLOAD_FOLDER = "/tmp/uploads"
else:
    DATABASE_PATH = os.path.join(BASE_DIR, "campusfind.db")
    UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")

CAMPUS_LOCATION_OPTIONS = [
    "Main Library",
    "Central Canteen",
    "Main Academic Block",
    "Classroom Block",
    "Computer Laboratory",
    "Engineering Workshop",
    "Other Campus Area",
]


class DictRow(dict):
    """Dictionary row supporting dict key access."""
    pass


class CompatCursor:
    """Wraps a pg8000 cursor to accept SQLite-style '?' placeholders."""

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
    """Unified connection wrapper over SQLite and PostgreSQL."""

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
    """Return a PostgreSQL connection if DATABASE_URL is set, otherwise local SQLite."""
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
    """Insert a row and return its auto-generated integer id."""
    if conn.is_postgres:
        row = conn.execute(f"{sql.rstrip().rstrip(';')} RETURNING id", params).fetchone()
        return row["id"] if row else None
    cur = conn.execute(sql, params)
    return cur.lastrowid


def init_db():
    """Create tables and seed sample data for CamFind."""
    os.makedirs(UPLOAD_FOLDER, exist_ok=True)
    conn = get_db_connection()
    pk = "SERIAL PRIMARY KEY" if conn.is_postgres else "INTEGER PRIMARY KEY AUTOINCREMENT"
    blob_type = "BYTEA" if conn.is_postgres else "BLOB"

    # 1. Items / Reports table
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
            image_paths TEXT NOT NULL DEFAULT '[]',
            status TEXT NOT NULL DEFAULT 'Approved'
                CHECK(status IN ('Pending', 'Approved', 'Claim Submitted', 'Returned', 'Closed')),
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

    # 3. Ownership Claims table
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS claims (
            id {pk},
            item_id INTEGER NOT NULL REFERENCES items (id) ON DELETE CASCADE,
            claim_reference TEXT UNIQUE NOT NULL,
            ownership_explanation TEXT NOT NULL,
            claimant_contact TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'Pending Review'
                CHECK(status IN ('Pending Review', 'Verified', 'Rejected')),
            created_at TEXT NOT NULL
        );
        """
    )

    # 4. Live Hardware Box Events table (populated by Arduino USB bridge or demo trigger)
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS hardware_events (
            id {pk},
            report_type TEXT NOT NULL CHECK(report_type IN ('lost', 'found')),
            box_code TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'Arduino USB',
            handled INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        """
    )

    # 5. Admin / Staff accounts table
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS admins (
            id {pk},
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            display_name TEXT NOT NULL
        );
        """
    )

    # Seed demo staff account
    existing_admin = conn.execute(
        "SELECT id FROM admins WHERE username = ?", ("dean_staff",)
    ).fetchone()
    if not existing_admin:
        conn.execute(
            "INSERT INTO admins (username, password_hash, display_name) VALUES (?, ?, ?)",
            ("dean_staff", generate_password_hash("campusfind-demo"), "Social Welfare Staff (Demo)"),
        )

    # Seed 6 realistic demonstration items if empty
    item_count = conn.execute("SELECT COUNT(*) AS cnt FROM items").fetchone()
    total_items = item_count["cnt"] if isinstance(item_count, dict) else item_count[0]
    if total_items == 0:
        now = datetime.now()
        today = now.date()
        sample_items = [
            (
                "CF-2026-0001", "found", "Black scientific calculator", "Electronics",
                (today - timedelta(days=1)).isoformat(),
                "Bench outside reading room", "Main Library",
                "Black Casio scientific calculator found on a bench outside the main library.",
                "1042", json.dumps(["sample/calculator.jpg"]), "Approved", 1,
                (now - timedelta(days=1, hours=3)).isoformat(), None,
            ),
            (
                "CF-2026-0002", "lost", "Blue insulated water bottle", "Bottles & Containers",
                (today - timedelta(days=2)).isoformat(),
                "Cafeteria seating area", "Central Canteen",
                "Matte blue stainless-steel water bottle (750 ml) left near the canteen tables.",
                "", json.dumps(["sample/water_bottle.jpg"]), "Approved", 1,
                (now - timedelta(days=2, hours=2)).isoformat(), None,
            ),
            (
                "CF-2026-0003", "found", "Spiral-bound engineering notebook", "Stationery & Books",
                (today - timedelta(days=2)).isoformat(),
                "Room B-204", "Classroom Block",
                "Dark grey A4 spiral notebook with circuit diagrams inside, found under a desk.",
                "", json.dumps(["sample/notebook.jpg"]), "Claim Submitted", 1,
                (now - timedelta(days=2, hours=5)).isoformat(), None,
            ),
            (
                "CF-2026-0004", "lost", "Student ID card (details redacted)", "ID & Cards",
                (today - timedelta(days=3)).isoformat(),
                "Main Block Courtyard", "Main Academic Block",
                "Student ID card in a clear sleeve with a navy lanyard, misplaced near main block.",
                "", json.dumps(["sample/id_card.svg"]), "Approved", 1,
                (now - timedelta(days=3, hours=1)).isoformat(), None,
            ),
            (
                "CF-2026-0005", "found", "Silver USB flash drive (32GB)", "Electronics",
                (today - timedelta(days=4)).isoformat(),
                "Lab 2, Workstation #14", "Computer Laboratory",
                "Compact silver metal USB drive found plugged into workstation #14.",
                "", json.dumps(["sample/usb_drive.jpg"]), "Returned", 1,
                (now - timedelta(days=4, hours=8)).isoformat(),
                (now - timedelta(days=3, hours=14)).isoformat(),
            ),
            (
                "CF-2026-0006", "found", "Foldable black umbrella", "Accessories",
                (today - timedelta(days=5)).isoformat(),
                "Workshop Corridor", "Engineering Workshop",
                "Compact black foldable umbrella left on the coat rack outside the workshop.",
                "2085", json.dumps(["sample/umbrella.jpg"]), "Pending", 1,
                (now - timedelta(days=5)).isoformat(), None,
            ),
        ]

        for it in sample_items:
            conn.execute(
                """
                INSERT INTO items (
                    reference_code, report_type, title, category, item_date,
                    location, location_zone, description, box_code, image_paths,
                    status, is_sample, created_at, returned_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                it,
            )

        notebook = conn.execute(
            "SELECT id FROM items WHERE reference_code = 'CF-2026-0003'"
        ).fetchone()
        if notebook:
            conn.execute(
                """
                INSERT INTO claims (item_id, claim_reference, ownership_explanation, claimant_contact, status, created_at)
                VALUES (?, ?, ?, ?, 'Pending Review', ?)
                """,
                (
                    notebook["id"],
                    "CLM-2026-0001",
                    "Sample claim: First page says 'Digital Logic Design' in red ink.",
                    "sample.student@college.edu",
                    (now - timedelta(days=1)).isoformat(),
                ),
            )

    conn.commit()
    conn.close()


if __name__ == "__main__":
    init_db()
    backend = "PostgreSQL (DATABASE_URL)" if IS_POSTGRES else f"SQLite ({DATABASE_PATH})"
    print(f"Database initialized using: {backend}")
