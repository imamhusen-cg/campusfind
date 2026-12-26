"""
db.py - Persistent database setup and connection helper for CampusFind.

Supports:
1. PostgreSQL (via DATABASE_URL or POSTGRES_URL) for persistent cloud/Vercel deployments.
2. SQLite (campusfind.db) for zero-config local execution in VS Code / Windows.

Note: On Vercel without DATABASE_URL configured, /tmp SQLite is ephemeral and resets
across cold starts. Configure DATABASE_URL (e.g., Neon Postgres) for true cloud persistence.
"""

import json
import os
import random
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

# Editable list of predefined campus locations for Lost/Found reports and filters.
CAMPUS_LOCATION_OPTIONS = [
    "Main Library",
    "Central Canteen",
    "Main Academic Block",
    "Classroom Block",
    "Computer Laboratory",
    "Engineering Workshop",
    "Other Campus Area",
]

ALIAS_ADJECTIVES = [
    "Blue", "Quiet", "Swift", "Amber", "Silver", "Calm", "Bright", "Clever",
    "Gentle", "Solar", "Teal", "Indigo", "Brisk", "Noble", "Lunar", "Crisp",
]
ALIAS_ANIMALS = [
    "Falcon", "Panda", "Otter", "Finch", "Lynx", "Koala", "Heron", "Fox",
    "Badger", "Sparrow", "Dolphin", "Owl", "Tiger", "Robin", "Deer", "Wolf",
]


def generate_random_alias():
    """Generate a friendly anonymous pseudonym such as BlueFalcon27 or QuietPanda14."""
    return f"{random.choice(ALIAS_ADJECTIVES)}{random.choice(ALIAS_ANIMALS)}{random.randint(10, 99)}"


class DictRow(dict):
    """Dictionary row supporting both key['col'] and attribute access."""
    pass


class CompatCursor:
    """Wraps a pg8000 cursor to accept SQLite-style '?' placeholders and return DictRow objects."""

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
    """Unified connection wrapper over SQLite and PostgreSQL (pg8000)."""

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
    """Create and return a database connection (PostgreSQL if DATABASE_URL is set, else SQLite)."""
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
    """Execute an INSERT statement and return the newly created row's integer id."""
    if conn.is_postgres:
        row = conn.execute(f"{sql.rstrip().rstrip(';')} RETURNING id", params).fetchone()
        return row["id"] if row else None
    cur = conn.execute(sql, params)
    return cur.lastrowid


def init_db():
    """Create all tables (PostgreSQL or SQLite) and seed initial demo data."""
    os.makedirs(UPLOAD_FOLDER, exist_ok=True)
    conn = get_db_connection()
    pk = "SERIAL PRIMARY KEY" if conn.is_postgres else "INTEGER PRIMARY KEY AUTOINCREMENT"
    blob_type = "BYTEA" if conn.is_postgres else "BLOB"

    # 1. Student / User accounts table
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS users (
            id {pk},
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            display_name TEXT NOT NULL,
            community_alias TEXT NOT NULL DEFAULT 'CampusMember10',
            is_demo INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL
        );
        """
    )

    # 2. Items / Reports table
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
            private_notes TEXT DEFAULT '',
            contact_info TEXT DEFAULT '',
            box_code TEXT DEFAULT '',
            image_paths TEXT NOT NULL DEFAULT '[]',
            status TEXT NOT NULL DEFAULT 'Pending'
                CHECK(status IN ('Pending', 'Approved', 'Claim Submitted', 'Returned', 'Closed')),
            reporter_user_id INTEGER DEFAULT NULL REFERENCES users (id) ON DELETE SET NULL,
            is_sample INTEGER NOT NULL DEFAULT 0,
            is_archived INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            returned_at TEXT DEFAULT NULL
        );
        """
    )

    # 3. Persistent Uploaded Images table (survives refresh & serverless redeployment)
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

    # 4. Ownership Claims table
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS claims (
            id {pk},
            item_id INTEGER NOT NULL REFERENCES items (id) ON DELETE CASCADE,
            claim_reference TEXT UNIQUE NOT NULL,
            claimant_user_id INTEGER DEFAULT NULL REFERENCES users (id) ON DELETE SET NULL,
            ownership_explanation TEXT NOT NULL,
            supporting_info TEXT DEFAULT '',
            claimant_contact TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'Pending Review'
                CHECK(status IN ('Pending Review', 'Verified', 'Rejected')),
            created_at TEXT NOT NULL
        );
        """
    )

    # 5. Private Messages table
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS messages (
            id {pk},
            item_id INTEGER NOT NULL REFERENCES items (id) ON DELETE CASCADE,
            sender_user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            recipient_user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            message_type TEXT NOT NULL DEFAULT 'reply'
                CHECK(message_type IN ('found_notice', 'reply', 'collection_coord')),
            body TEXT NOT NULL,
            is_read INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        """
    )

    # 6. In-App Notifications table
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS notifications (
            id {pk},
            user_id INTEGER DEFAULT NULL REFERENCES users (id) ON DELETE CASCADE,
            for_admin INTEGER NOT NULL DEFAULT 0,
            item_id INTEGER DEFAULT NULL REFERENCES items (id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            message TEXT NOT NULL,
            is_read INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        """
    )

    # 7. Admin / Staff accounts table
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS admins (
            id {pk},
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'staff',
            display_name TEXT NOT NULL
        );
        """
    )

    # 8. CampusConnect: Anonymous Community Posts
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS community_posts (
            id {pk},
            author_alias TEXT NOT NULL,
            user_id INTEGER DEFAULT NULL REFERENCES users (id) ON DELETE SET NULL,
            category TEXT NOT NULL CHECK(category IN ('Lost & Found', 'Campus Questions', 'General Discussion', 'Suggestions')),
            title TEXT NOT NULL,
            body TEXT NOT NULL,
            helpful_count INTEGER NOT NULL DEFAULT 0,
            report_count INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'hidden', 'removed')),
            is_sample INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        """
    )

    # 9. CampusConnect: Threaded Comments & Replies
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS community_comments (
            id {pk},
            post_id INTEGER NOT NULL REFERENCES community_posts (id) ON DELETE CASCADE,
            parent_comment_id INTEGER DEFAULT NULL REFERENCES community_comments (id) ON DELETE CASCADE,
            author_alias TEXT NOT NULL,
            user_id INTEGER DEFAULT NULL REFERENCES users (id) ON DELETE SET NULL,
            body TEXT NOT NULL,
            report_count INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'hidden', 'removed')),
            created_at TEXT NOT NULL
        );
        """
    )

    # 10. CampusConnect: Moderation Reports
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS community_reports (
            id {pk},
            target_type TEXT NOT NULL CHECK(target_type IN ('post', 'comment')),
            target_id INTEGER NOT NULL,
            reason TEXT NOT NULL,
            reporter_alias TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """
    )

    now = datetime.now()

    # Seed Demo Student accounts
    demo_users = [
        ("student_a", "demo123", "Aarav (Demo Student A)", "BlueFalcon27"),
        ("student_b", "demo123", "Priya (Demo Student B)", "QuietPanda14"),
    ]
    for uname, pwd, dname, alias in demo_users:
        existing_u = conn.execute(
            "SELECT id FROM users WHERE username = ?", (uname,)
        ).fetchone()
        if not existing_u:
            conn.execute(
                """
                INSERT INTO users (username, password_hash, display_name, community_alias, is_demo, created_at)
                VALUES (?, ?, ?, ?, 1, ?)
                """,
                (uname, generate_password_hash(pwd), dname, alias, now.isoformat()),
            )

    student_a = conn.execute("SELECT id FROM users WHERE username = 'student_a'").fetchone()
    student_b = conn.execute("SELECT id FROM users WHERE username = 'student_b'").fetchone()
    student_a_id = student_a["id"] if student_a else None
    student_b_id = student_b["id"] if student_b else None

    # Seed default demo admin account
    existing_admin = conn.execute(
        "SELECT id FROM admins WHERE username = ?", ("dean_staff",)
    ).fetchone()
    if not existing_admin:
        conn.execute(
            """
            INSERT INTO admins (username, password_hash, role, display_name)
            VALUES (?, ?, ?, ?)
            """,
            (
                "dean_staff",
                generate_password_hash("campusfind-demo"),
                "Social Welfare Staff",
                "Dean's Office Staff (Demo)",
            ),
        )

    # Seed sample items if empty
    item_count = conn.execute("SELECT COUNT(*) AS cnt FROM items").fetchone()
    total_items = item_count["cnt"] if isinstance(item_count, dict) else item_count[0]
    if total_items == 0:
        today = now.date()
        sample_items = [
            {
                "reference_code": "CF-2026-0001",
                "report_type": "found",
                "title": "Black scientific calculator",
                "category": "Electronics",
                "item_date": (today - timedelta(days=1)).isoformat(),
                "location": "Bench outside Main Library reading room",
                "location_zone": "Main Library",
                "description": "Black non-programmable Casio scientific calculator found on a bench outside the main library reading room.",
                "private_notes": "Has a small scratched initial on the back battery cover and a faded blue sticker.",
                "contact_info": "Held at Social Welfare Desk (Sample)",
                "box_code": "1042",
                "image_paths": json.dumps(["sample/calculator.jpg"]),
                "status": "Approved",
                "reporter_user_id": student_b_id,
                "is_sample": 1,
                "created_at": (now - timedelta(days=1, hours=3)).isoformat(),
                "returned_at": None,
            },
            {
                "reference_code": "CF-2026-0002",
                "report_type": "lost",
                "title": "Blue insulated water bottle",
                "category": "Bottles & Containers",
                "item_date": (today - timedelta(days=2)).isoformat(),
                "location": "Central Canteen seating area",
                "location_zone": "Central Canteen",
                "description": "Matte blue stainless-steel water bottle (750 ml) left near the cafeteria seating area during lunch.",
                "private_notes": "Minor dent near the bottom rim and a black carabiner on the cap.",
                "contact_info": "Private contact omitted in sample",
                "image_paths": json.dumps(["sample/water_bottle.jpg"]),
                "status": "Approved",
                "reporter_user_id": student_a_id,
                "is_sample": 1,
                "created_at": (now - timedelta(days=2, hours=2)).isoformat(),
                "returned_at": None,
            },
            {
                "reference_code": "CF-2026-0003",
                "report_type": "found",
                "title": "Spiral-bound engineering notebook",
                "category": "Stationery & Books",
                "item_date": (today - timedelta(days=2)).isoformat(),
                "location": "Classroom B-204 (Academic Block)",
                "location_zone": "Classroom Block",
                "description": "Dark grey A4 spiral-bound notebook with circuit diagrams inside, found under a desk after the morning lecture.",
                "private_notes": "First page has handwritten subject title 'Digital Logic Design' in red ink.",
                "contact_info": "Held at Department Office (Sample)",
                "image_paths": json.dumps(["sample/notebook.jpg"]),
                "status": "Claim Submitted",
                "reporter_user_id": student_b_id,
                "is_sample": 1,
                "created_at": (now - timedelta(days=2, hours=5)).isoformat(),
                "returned_at": None,
            },
            {
                "reference_code": "CF-2026-0004",
                "report_type": "lost",
                "title": "Student ID card (details redacted)",
                "category": "ID & Cards",
                "item_date": (today - timedelta(days=3)).isoformat(),
                "location": "Main Academic Block Courtyard",
                "location_zone": "Main Academic Block",
                "description": "College student ID card in a clear plastic sleeve with a navy lanyard, misplaced while walking between blocks.",
                "private_notes": "Cardholder department and roll number verified privately at the Dean's office.",
                "contact_info": "Private contact omitted in sample",
                "image_paths": json.dumps(["sample/id_card.svg"]),
                "status": "Approved",
                "reporter_user_id": student_a_id,
                "is_sample": 1,
                "created_at": (now - timedelta(days=3, hours=1)).isoformat(),
                "returned_at": None,
            },
            {
                "reference_code": "CF-2026-0005",
                "report_type": "found",
                "title": "Silver USB flash drive (32GB)",
                "category": "Electronics",
                "item_date": (today - timedelta(days=4)).isoformat(),
                "location": "Computer Laboratory 2, Workstation #14",
                "location_zone": "Computer Laboratory",
                "description": "Compact silver metal USB flash drive found plugged into workstation #14 after the afternoon lab session.",
                "private_notes": "Contains a folder named 'CAD_MiniProject_Sem3' (verified by lab assistant).",
                "contact_info": "Held at Computer Lab 2 Desk (Sample)",
                "image_paths": json.dumps(["sample/usb_drive.jpg"]),
                "status": "Returned",
                "reporter_user_id": student_b_id,
                "is_sample": 1,
                "created_at": (now - timedelta(days=4, hours=8)).isoformat(),
                "returned_at": (now - timedelta(days=3, hours=14)).isoformat(),
            },
            {
                "reference_code": "CF-2026-0006",
                "report_type": "found",
                "title": "Foldable black umbrella",
                "category": "Accessories",
                "item_date": (today - timedelta(days=5)).isoformat(),
                "location": "Engineering Workshop Corridor",
                "location_zone": "Engineering Workshop",
                "description": "Compact black foldable umbrella with a wooden-style handle, left on the coat rack outside the workshop.",
                "private_notes": "Has a small tear on the velcro strap.",
                "contact_info": "Held at Security Desk (Sample)",
                "box_code": "2085",
                "image_paths": json.dumps(["sample/umbrella.jpg"]),
                "status": "Pending",
                "reporter_user_id": student_b_id,
                "is_sample": 1,
                "created_at": (now - timedelta(days=5)).isoformat(),
                "returned_at": None,
            },
        ]

        for item in sample_items:
            conn.execute(
                """
                INSERT INTO items (
                    reference_code, report_type, title, category, item_date,
                    location, location_zone, description, private_notes, contact_info,
                    box_code, image_paths, status, reporter_user_id, is_sample, created_at, returned_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item["reference_code"],
                    item["report_type"],
                    item["title"],
                    item["category"],
                    item["item_date"],
                    item["location"],
                    item["location_zone"],
                    item["description"],
                    item["private_notes"],
                    item["contact_info"],
                    item.get("box_code", ""),
                    item["image_paths"],
                    item["status"],
                    item["reporter_user_id"],
                    item["is_sample"],
                    item["created_at"],
                    item["returned_at"],
                ),
            )

        notebook_row = conn.execute(
            "SELECT id FROM items WHERE reference_code = ?", ("CF-2026-0003",)
        ).fetchone()
        if notebook_row:
            conn.execute(
                """
                INSERT INTO claims (
                    item_id, claim_reference, claimant_user_id, ownership_explanation,
                    supporting_info, claimant_contact, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    notebook_row["id"],
                    "CLM-2026-0001",
                    student_a_id,
                    "Sample claim: It has 'Digital Logic Design' written in red ink on the first page and a Karnaugh map on page 3.",
                    "Attended the 9:00 AM DLD lecture in B-204.",
                    "sample.student@college.edu (Sample)",
                    "Pending Review",
                    (now - timedelta(days=1)).isoformat(),
                ),
            )
            conn.execute(
                """
                INSERT INTO notifications (
                    user_id, for_admin, item_id, title, message, is_read, created_at
                ) VALUES (NULL, 1, ?, ?, ?, 0, ?)
                """,
                (
                    notebook_row["id"],
                    "New Claim Submitted (Sample)",
                    "Claim CLM-2026-0001 was submitted for CF-2026-0003 (Spiral-bound engineering notebook).",
                    (now - timedelta(days=1)).isoformat(),
                ),
            )

    # Seed sample CampusConnect community posts if empty
    comm_row = conn.execute("SELECT COUNT(*) AS cnt FROM community_posts").fetchone()
    comm_count = comm_row["cnt"] if isinstance(comm_row, dict) else comm_row[0]
    if comm_count == 0:
        sample_posts = [
            (
                "BlueFalcon27",
                student_a_id,
                "Lost & Found",
                "Tip: Check the Social Welfare Desk after 4 PM",
                "Most items found in morning lectures are logged at the Social Welfare Dean's office by late afternoon. Always check Browse Items with your item's category too.",
                4, 0, "active", 1, (now - timedelta(hours=18)).isoformat(),
            ),
            (
                "QuietPanda14",
                student_b_id,
                "Campus Questions",
                "Where do we submit items found in Computer Lab 2?",
                "If a lab assistant is not at the desk after evening hours, is it better to leave found USB drives at the Main Block security desk?",
                2, 0, "active", 1, (now - timedelta(hours=10)).isoformat(),
            ),
            (
                "SilverOtter42",
                None,
                "Suggestions",
                "Add a QR code poster for CampusFind near the Central Canteen",
                "A small QR code near the canteen notice board would help students quickly report misplaced bottles or calculators.",
                5, 0, "active", 1, (now - timedelta(hours=5)).isoformat(),
            ),
        ]
        for p in sample_posts:
            conn.execute(
                """
                INSERT INTO community_posts (
                    author_alias, user_id, category, title, body,
                    helpful_count, report_count, status, is_sample, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                p,
            )

        second_post = conn.execute(
            "SELECT id FROM community_posts WHERE title LIKE '%Computer Lab 2%'"
        ).fetchone()
        if second_post:
            c1_id = insert_returning_id(
                conn,
                """
                INSERT INTO community_comments (
                    post_id, parent_comment_id, author_alias, user_id, body, status, created_at
                ) VALUES (?, NULL, ?, ?, ?, 'active', ?)
                """,
                (
                    second_post["id"],
                    "BlueFalcon27",
                    student_a_id,
                    "Yes, the Main Block security desk holds after-hours items and hands them to the Social Welfare office the next morning.",
                    (now - timedelta(hours=8)).isoformat(),
                ),
            )
            conn.execute(
                """
                INSERT INTO community_comments (
                    post_id, parent_comment_id, author_alias, user_id, body, status, created_at
                ) VALUES (?, ?, ?, ?, ?, 'active', ?)
                """,
                (
                    second_post["id"],
                    c1_id,
                    "QuietPanda14",
                    student_b_id,
                    "Got it, thanks for confirming!",
                    (now - timedelta(hours=7)).isoformat(),
                ),
            )

    conn.commit()
    conn.close()


if __name__ == "__main__":
    init_db()
    backend = "PostgreSQL (DATABASE_URL)" if IS_POSTGRES else f"SQLite ({DATABASE_PATH})"
    print(f"Database initialized using: {backend}")
