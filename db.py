"""
db.py - SQLite database setup, connection helper, and sample data seeding for CampusFind.

Tables:
- users: Student/user accounts (hashed passwords) for authenticated private messaging & claims
- items: Lost and found item reports (with optional reporter_user_id)
- claims: Privacy-first ownership claims (linked to items and optional claimant_user_id)
- messages: Private owner-finder communication linked to items, sender, and recipient
- notifications: In-app notifications for students and administrators
- admins: Staff/administrator accounts (hashed passwords)
"""

import json
import os
import random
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

    # 1. Student / User accounts table (hashed passwords + stable community alias)
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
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
            reporter_user_id INTEGER DEFAULT NULL,
            is_sample INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            returned_at TEXT DEFAULT NULL,
            FOREIGN KEY (reporter_user_id) REFERENCES users (id) ON DELETE SET NULL
        );
        """
    )

    # 3. Ownership Claims table (private to staff and claimant)
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS claims (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_id INTEGER NOT NULL,
            claim_reference TEXT UNIQUE NOT NULL,
            claimant_user_id INTEGER DEFAULT NULL,
            ownership_explanation TEXT NOT NULL,
            supporting_info TEXT DEFAULT '',
            claimant_contact TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'Pending Review'
                CHECK(status IN ('Pending Review', 'Verified', 'Rejected')),
            created_at TEXT NOT NULL,
            FOREIGN KEY (item_id) REFERENCES items (id) ON DELETE CASCADE,
            FOREIGN KEY (claimant_user_id) REFERENCES users (id) ON DELETE SET NULL
        );
        """
    )

    # 4. Private Messages table (Owner <-> Finder communication)
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_id INTEGER NOT NULL,
            sender_user_id INTEGER NOT NULL,
            recipient_user_id INTEGER NOT NULL,
            message_type TEXT NOT NULL DEFAULT 'reply'
                CHECK(message_type IN ('found_notice', 'reply', 'collection_coord')),
            body TEXT NOT NULL,
            is_read INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            FOREIGN KEY (item_id) REFERENCES items (id) ON DELETE CASCADE,
            FOREIGN KEY (sender_user_id) REFERENCES users (id) ON DELETE CASCADE,
            FOREIGN KEY (recipient_user_id) REFERENCES users (id) ON DELETE CASCADE
        );
        """
    )

    # 5. In-App Notifications table (for students and administrators)
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER DEFAULT NULL,
            for_admin INTEGER NOT NULL DEFAULT 0,
            item_id INTEGER DEFAULT NULL,
            title TEXT NOT NULL,
            message TEXT NOT NULL,
            is_read INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
            FOREIGN KEY (item_id) REFERENCES items (id) ON DELETE CASCADE
        );
        """
    )

    # 6. Admin / Staff accounts table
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

    # 7. CampusConnect: Anonymous Community Posts
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS community_posts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            author_alias TEXT NOT NULL,
            user_id INTEGER DEFAULT NULL,
            category TEXT NOT NULL CHECK(category IN ('Lost & Found', 'Campus Questions', 'General Discussion', 'Suggestions')),
            title TEXT NOT NULL,
            body TEXT NOT NULL,
            helpful_count INTEGER NOT NULL DEFAULT 0,
            report_count INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'hidden', 'removed')),
            is_sample INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE SET NULL
        );
        """
    )

    # 8. CampusConnect: Threaded Comments & Replies
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS community_comments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            post_id INTEGER NOT NULL,
            parent_comment_id INTEGER DEFAULT NULL,
            author_alias TEXT NOT NULL,
            user_id INTEGER DEFAULT NULL,
            body TEXT NOT NULL,
            report_count INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'hidden', 'removed')),
            created_at TEXT NOT NULL,
            FOREIGN KEY (post_id) REFERENCES community_posts (id) ON DELETE CASCADE,
            FOREIGN KEY (parent_comment_id) REFERENCES community_comments (id) ON DELETE CASCADE,
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE SET NULL
        );
        """
    )

    # 9. CampusConnect: Moderation Reports
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS community_reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            target_type TEXT NOT NULL CHECK(target_type IN ('post', 'comment')),
            target_id INTEGER NOT NULL,
            reason TEXT NOT NULL,
            reporter_alias TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """
    )

    now = datetime.now()

    # Seed two clearly labelled Demo Student accounts for classroom demonstration
    demo_users = [
        ("student_a", "demo123", "Aarav (Demo Student A)", "BlueFalcon27"),
        ("student_b", "demo123", "Priya (Demo Student B)", "QuietPanda14"),
    ]
    for uname, pwd, dname, alias in demo_users:
        existing_u = cursor.execute(
            "SELECT id FROM users WHERE username = ?", (uname,)
        ).fetchone()
        if not existing_u:
            cursor.execute(
                """
                INSERT INTO users (username, password_hash, display_name, community_alias, is_demo, created_at)
                VALUES (?, ?, ?, ?, 1, ?)
                """,
                (uname, generate_password_hash(pwd), dname, alias, now.isoformat()),
            )

    student_a = cursor.execute(
        "SELECT id FROM users WHERE username = 'student_a'"
    ).fetchone()
    student_b = cursor.execute(
        "SELECT id FROM users WHERE username = 'student_b'"
    ).fetchone()
    student_a_id = student_a["id"] if student_a else None
    student_b_id = student_b["id"] if student_b else None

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
                "image_paths": json.dumps(["sample/umbrella.jpg"]),
                "status": "Pending",
                "reporter_user_id": student_b_id,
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
                    image_paths, status, reporter_user_id, is_sample, created_at, returned_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    item["reporter_user_id"],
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
            cursor.execute(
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
    community_count = cursor.execute("SELECT COUNT(*) FROM community_posts").fetchone()[0]
    if community_count == 0:
        sample_posts = [
            (
                "BlueFalcon27",
                student_a_id,
                "Lost & Found",
                "Tip: Check the Social Welfare Desk after 4 PM",
                "Most items found in morning lectures are logged at the Social Welfare Dean's office by late afternoon. Always check Browse Items with your item's category too.",
                4,
                0,
                "active",
                1,
                (now - timedelta(hours=18)).isoformat(),
            ),
            (
                "QuietPanda14",
                student_b_id,
                "Campus Questions",
                "Where do we submit items found in Computer Lab 2?",
                "If a lab assistant is not at the desk after evening hours, is it better to leave found USB drives at the Main Block security desk?",
                2,
                0,
                "active",
                1,
                (now - timedelta(hours=10)).isoformat(),
            ),
            (
                "SilverOtter42",
                None,
                "Suggestions",
                "Add a QR code poster for CampusFind near the Central Canteen",
                "A small QR code near the canteen notice board would help students quickly report misplaced bottles or calculators.",
                5,
                0,
                "active",
                1,
                (now - timedelta(hours=5)).isoformat(),
            ),
        ]
        for p in sample_posts:
            cursor.execute(
                """
                INSERT INTO community_posts (
                    author_alias, user_id, category, title, body,
                    helpful_count, report_count, status, is_sample, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                p,
            )

        second_post = cursor.execute(
            "SELECT id FROM community_posts WHERE title LIKE '%Computer Lab 2%'"
        ).fetchone()
        if second_post:
            c1 = cursor.execute(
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
            cursor.execute(
                """
                INSERT INTO community_comments (
                    post_id, parent_comment_id, author_alias, user_id, body, status, created_at
                ) VALUES (?, ?, ?, ?, ?, 'active', ?)
                """,
                (
                    second_post["id"],
                    c1.lastrowid,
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
    print(f"Database initialized at: {DATABASE_PATH}")
    print(f"Upload folder ready at: {UPLOAD_FOLDER}")
