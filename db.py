"""
db.py - SQLite database setup, connection helper, and sample data seeding for CampusFind.

Includes support for:
- Multiple uploaded image paths per item (stored as JSON array of safe filenames)
- Predefined campus location zones for the Leaflet map
- Returned timestamps for recovery analytics
- Privacy-first claims with supporting information
"""

import json
import os
import sqlite3
from datetime import datetime, timedelta
from werkzeug.security import generate_password_hash

# Store the SQLite database file in /tmp on Vercel (serverless read-only root),
# or in the project root directory when running locally.
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if os.environ.get("VERCEL"):
    DATABASE_PATH = "/tmp/campusfind.db"
    UPLOAD_FOLDER = "/tmp/uploads"
else:
    DATABASE_PATH = os.path.join(BASE_DIR, "campusfind.db")
    UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")

# Predefined approximate campus coordinates (no live student GPS is ever collected)
CAMPUS_LOCATIONS = {
    "Main Library": {"lat": 12.9718, "lng": 77.5948, "label": "Main Library"},
    "Central Canteen": {"lat": 12.9724, "lng": 77.5936, "label": "Central Canteen / Cafeteria"},
    "Main Academic Block": {"lat": 12.9712, "lng": 77.5939, "label": "Main Academic Block"},
    "Classroom Block": {"lat": 12.9707, "lng": 77.5952, "label": "Classroom Block (B-Wing)"},
    "Computer Laboratory": {"lat": 12.9721, "lng": 77.5958, "label": "Computer Laboratory"},
    "Engineering Workshop": {"lat": 12.9705, "lng": 77.5929, "label": "Engineering Workshop"},
}


def get_db_connection():
    """Create and return a SQLite connection with row_factory enabled."""
    conn = sqlite3.connect(DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db():
    """Create database tables if they do not exist and seed initial demo data."""
    os.makedirs(UPLOAD_FOLDER, exist_ok=True)
    conn = get_db_connection()
    cursor = conn.cursor()

    # 1. Items / Reports table
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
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
            image_paths TEXT NOT NULL DEFAULT '[]',
            status TEXT NOT NULL DEFAULT 'Pending'
                CHECK(status IN ('Pending', 'Approved', 'Claim Submitted', 'Returned', 'Closed')),
            is_sample INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            returned_at TEXT DEFAULT NULL
        );
        """
    )

    # 2. Ownership Claims table (private to staff)
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS claims (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_id INTEGER NOT NULL,
            claim_reference TEXT UNIQUE NOT NULL,
            ownership_explanation TEXT NOT NULL,
            supporting_info TEXT DEFAULT '',
            claimant_contact TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'Pending Review'
                CHECK(status IN ('Pending Review', 'Verified', 'Rejected')),
            created_at TEXT NOT NULL,
            FOREIGN KEY (item_id) REFERENCES items (id) ON DELETE CASCADE
        );
        """
    )

    # 3. Admin / Staff accounts table (passwords stored as secure hashes)
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS admins (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'staff',
            display_name TEXT NOT NULL
        );
        """
    )

    # Seed default demo admin account if none exists
    existing_admin = cursor.execute(
        "SELECT id FROM admins WHERE username = ?", ("dean_staff",)
    ).fetchone()
    if not existing_admin:
        cursor.execute(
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

    # Seed realistic demonstration items only if the items table is empty
    item_count = cursor.execute("SELECT COUNT(*) FROM items").fetchone()[0]
    if item_count == 0:
        now = datetime.now()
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
                "image_paths": json.dumps([]),
                "status": "Approved",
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
                "image_paths": json.dumps([]),
                "status": "Approved",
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
                "image_paths": json.dumps([]),
                "status": "Claim Submitted",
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
                "image_paths": json.dumps([]),
                "status": "Approved",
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
                "image_paths": json.dumps([]),
                "status": "Returned",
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
                "image_paths": json.dumps([]),
                "status": "Pending",
                "is_sample": 1,
                "created_at": (now - timedelta(days=5)).isoformat(),
                "returned_at": None,
            },
        ]

        for item in sample_items:
            cursor.execute(
                """
                INSERT INTO items (
                    reference_code, report_type, title, category, item_date,
                    location, location_zone, description, private_notes, contact_info,
                    image_paths, status, is_sample, created_at, returned_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    item["image_paths"],
                    item["status"],
                    item["is_sample"],
                    item["created_at"],
                    item["returned_at"],
                ),
            )

        notebook_row = cursor.execute(
            "SELECT id FROM items WHERE reference_code = ?", ("CF-2026-0003",)
        ).fetchone()
        if notebook_row:
            cursor.execute(
                """
                INSERT INTO claims (
                    item_id, claim_reference, ownership_explanation,
                    supporting_info, claimant_contact, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    notebook_row["id"],
                    "CLM-2026-0001",
                    "Sample claim: It has 'Digital Logic Design' written in red ink on the first page and a Karnaugh map on page 3.",
                    "Attended the 9:00 AM DLD lecture in B-204.",
                    "sample.student@college.edu (Sample)",
                    "Pending Review",
                    (now - timedelta(days=1)).isoformat(),
                ),
            )

    conn.commit()
    conn.close()


if __name__ == "__main__":
    init_db()
    print(f"Database initialized at: {DATABASE_PATH}")
    print(f"Upload folder ready at: {UPLOAD_FOLDER}")
