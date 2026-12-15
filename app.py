"""
app.py - Flask backend for CampusFind (College Lost-and-Found Portal).

Provides:
- Main HTML portal route (/)
- Public REST API endpoints for stats, browsing/searching items, submitting reports, and submitting claims
- Session-authenticated Admin API endpoints for reviewing reports, updating statuses, and verifying claims
"""

import os
from datetime import date, datetime, timedelta
from functools import wraps
from flask import Flask, jsonify, render_template, request, session
from werkzeug.security import check_password_hash

from db import get_db_connection, init_db

app = Flask(__name__)

# Secret key for Flask session cookies (use environment variable in production; fallback for local demo)
app.secret_key = os.environ.get("CAMPUSFIND_SECRET_KEY", "campusfind-local-demo-secret-key")

ALLOWED_CATEGORIES = {
    "Electronics",
    "Stationery & Books",
    "ID & Cards",
    "Bottles & Containers",
    "Accessories",
    "Other",
}

ALLOWED_STATUSES = {
    "Pending",
    "Approved",
    "Claim Submitted",
    "Returned",
    "Closed",
}

ALLOWED_CLAIM_STATUSES = {"Pending Review", "Verified", "Rejected"}


# Ensure the SQLite database and sample data exist when the app starts
init_db()


def admin_required(view_func):
    """Decorator to protect admin-only API endpoints using server-side Flask sessions."""

    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not session.get("admin_id"):
            return jsonify({"error": "Authentication required. Please sign in as staff."}), 401
        return view_func(*args, **kwargs)

    return wrapped


def serialize_public_item(row):
    """
    Convert a database row into a public-safe dictionary.
    Intentionally excludes private_notes and contact_info to protect privacy
    and prevent fraudulent claims.
    """
    return {
        "id": row["id"],
        "reference_code": row["reference_code"],
        "report_type": row["report_type"],
        "title": row["title"],
        "category": row["category"],
        "item_date": row["item_date"],
        "location": row["location"],
        "description": row["description"],
        "status": row["status"],
        "is_sample": bool(row["is_sample"]),
        "created_at": row["created_at"],
    }


def generate_reference_code(conn, prefix, table_name, column_name):
    """Generate a readable, unique reference code like CF-2026-0007 or CLM-2026-0002."""
    year = datetime.now().year
    row = conn.execute(f"SELECT MAX(id) AS max_id FROM {table_name}").fetchone()
    next_num = (row["max_id"] or 0) + 1
    while True:
        candidate = f"{prefix}-{year}-{next_num:04d}"
        exists = conn.execute(
            f"SELECT 1 FROM {table_name} WHERE {column_name} = ?", (candidate,)
        ).fetchone()
        if not exists:
            return candidate
        next_num += 1


# ---------------------------------------------------------------------------
# Web Page Route
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    """Serve the main CampusFind web application."""
    return render_template("index.html")


# ---------------------------------------------------------------------------
# Public API Endpoints
# ---------------------------------------------------------------------------
@app.route("/api/stats", methods=["GET"])
def get_stats():
    """Return summary counts for the Home page dashboard cards."""
    conn = get_db_connection()
    try:
        total = conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        lost = conn.execute(
            "SELECT COUNT(*) FROM items WHERE report_type = 'lost'"
        ).fetchone()[0]
        found = conn.execute(
            "SELECT COUNT(*) FROM items WHERE report_type = 'found'"
        ).fetchone()[0]
        returned = conn.execute(
            "SELECT COUNT(*) FROM items WHERE status = 'Returned'"
        ).fetchone()[0]
        return jsonify(
            {
                "total_reports": total,
                "lost_items": lost,
                "found_items": found,
                "returned_items": returned,
            }
        )
    finally:
        conn.close()


@app.route("/api/items", methods=["GET"])
def list_items():
    """
    List and filter public item reports.
    Query params: q, type, category, status, sort (newest|oldest), limit
    """
    search_q = (request.args.get("q") or "").strip()
    report_type = (request.args.get("type") or "").strip().lower()
    category = (request.args.get("category") or "").strip()
    status = (request.args.get("status") or "").strip()
    sort_order = (request.args.get("sort") or "newest").strip().lower()
    limit_param = request.args.get("limit", type=int)

    clauses = []
    params = []

    if search_q:
        like_term = f"%{search_q}%"
        clauses.append(
            "(title LIKE ? OR description LIKE ? OR location LIKE ? OR reference_code LIKE ?)"
        )
        params.extend([like_term, like_term, like_term, like_term])

    if report_type in ("lost", "found"):
        clauses.append("report_type = ?")
        params.append(report_type)

    if category and category in ALLOWED_CATEGORIES:
        clauses.append("category = ?")
        params.append(category)

    if status and status in ALLOWED_STATUSES:
        clauses.append("status = ?")
        params.append(status)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    order_sql = "ORDER BY item_date ASC, id ASC" if sort_order == "oldest" else "ORDER BY item_date DESC, id DESC"
    limit_sql = f"LIMIT {max(1, min(limit_param, 100))}" if limit_param else ""

    sql = f"SELECT * FROM items {where_sql} {order_sql} {limit_sql}"

    conn = get_db_connection()
    try:
        rows = conn.execute(sql, params).fetchall()
        return jsonify({"items": [serialize_public_item(r) for r in rows]})
    finally:
        conn.close()


@app.route("/api/items/<int:item_id>", methods=["GET"])
def get_item_detail(item_id):
    """Return public details for a single item, without exposing private notes or claims."""
    conn = get_db_connection()
    try:
        row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if not row:
            return jsonify({"error": "Item not found."}), 404

        claim_count = conn.execute(
            "SELECT COUNT(*) FROM claims WHERE item_id = ?", (item_id,)
        ).fetchone()[0]

        data = serialize_public_item(row)
        data["claim_count"] = claim_count
        return jsonify({"item": data})
    finally:
        conn.close()


@app.route("/api/items", methods=["POST"])
def create_item():
    """Validate and store a new Lost or Found item report."""
    payload = request.get_json(silent=True) or {}

    report_type = (payload.get("report_type") or "").strip().lower()
    title = (payload.get("title") or "").strip()
    category = (payload.get("category") or "").strip()
    item_date = (payload.get("item_date") or "").strip()
    location = (payload.get("location") or "").strip()
    description = (payload.get("description") or "").strip()
    private_notes = (payload.get("private_notes") or "").strip()
    contact_info = (payload.get("contact_info") or "").strip()

    errors = {}

    if report_type not in ("lost", "found"):
        errors["report_type"] = "Please select whether the item was Lost or Found."
    if len(title) < 3 or len(title) > 100:
        errors["title"] = "Item name must be between 3 and 100 characters."
    if category not in ALLOWED_CATEGORIES:
        errors["category"] = "Please select a valid category."
    if not item_date:
        errors["item_date"] = "Please provide the date the item was lost or found."
    else:
        try:
            parsed_date = date.fromisoformat(item_date)
            if parsed_date > date.today():
                errors["item_date"] = "Date cannot be in the future."
        except ValueError:
            errors["item_date"] = "Please enter a valid date (YYYY-MM-DD)."
    if len(location) < 3 or len(location) > 120:
        errors["location"] = "Approximate location must be between 3 and 120 characters."
    if len(description) < 10 or len(description) > 600:
        errors["description"] = "Public description must be between 10 and 600 characters."
    if len(private_notes) > 400:
        errors["private_notes"] = "Private identifying details must be 400 characters or fewer."
    if len(contact_info) > 150:
        errors["contact_info"] = "Contact method must be 150 characters or fewer."

    if errors:
        return jsonify({"error": "Validation failed.", "fields": errors}), 400

    conn = get_db_connection()
    try:
        # Prevent accidental duplicate submissions within 2 minutes
        two_mins_ago = (datetime.now() - timedelta(minutes=2)).isoformat()
        duplicate = conn.execute(
            """
            SELECT reference_code FROM items
            WHERE report_type = ? AND LOWER(title) = LOWER(?)
              AND item_date = ? AND LOWER(location) = LOWER(?)
              AND created_at >= ?
            """,
            (report_type, title, item_date, location, two_mins_ago),
        ).fetchone()
        if duplicate:
            return (
                jsonify(
                    {
                        "error": f"A matching report ({duplicate['reference_code']}) was just submitted. Please check Browse Items."
                    }
                ),
                409,
            )

        reference_code = generate_reference_code(conn, "CF", "items", "reference_code")
        created_at = datetime.now().isoformat()

        cursor = conn.execute(
            """
            INSERT INTO items (
                reference_code, report_type, title, category, item_date,
                location, description, private_notes, contact_info,
                status, is_sample, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'Pending', 0, ?)
            """,
            (
                reference_code,
                report_type,
                title,
                category,
                item_date,
                location,
                description,
                private_notes,
                contact_info,
                created_at,
            ),
        )
        conn.commit()
        new_row = conn.execute(
            "SELECT * FROM items WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()

        return (
            jsonify(
                {
                    "message": "Report submitted successfully.",
                    "item": serialize_public_item(new_row),
                }
            ),
            201,
        )
    finally:
        conn.close()


@app.route("/api/items/<int:item_id>/claims", methods=["POST"])
def submit_claim(item_id):
    """Allow a student to submit a private ownership claim for a Found item."""
    payload = request.get_json(silent=True) or {}
    ownership_explanation = (payload.get("ownership_explanation") or "").strip()
    claimant_contact = (payload.get("claimant_contact") or "").strip()

    if len(ownership_explanation) < 12 or len(ownership_explanation) > 800:
        return (
            jsonify(
                {
                    "error": "Please provide at least 12 characters explaining how you can identify this item."
                }
            ),
            400,
        )
    if len(claimant_contact) > 150:
        return jsonify({"error": "Contact information must be 150 characters or fewer."}), 400

    conn = get_db_connection()
    try:
        item = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if not item:
            return jsonify({"error": "Item not found."}), 404
        if item["report_type"] != "found":
            return jsonify({"error": "Claims can only be submitted for Found items."}), 400
        if item["status"] in ("Returned", "Closed"):
            return (
                jsonify({"error": f"This item is already marked as {item['status']}."}),
                400,
            )

        claim_reference = generate_reference_code(conn, "CLM", "claims", "claim_reference")
        created_at = datetime.now().isoformat()

        conn.execute(
            """
            INSERT INTO claims (
                item_id, claim_reference, ownership_explanation,
                claimant_contact, status, created_at
            ) VALUES (?, ?, ?, ?, 'Pending Review', ?)
            """,
            (item_id, claim_reference, ownership_explanation, claimant_contact, created_at),
        )

        # Update item status to Claim Submitted if it was Pending or Approved
        if item["status"] in ("Pending", "Approved"):
            conn.execute(
                "UPDATE items SET status = 'Claim Submitted' WHERE id = ?", (item_id,)
            )

        conn.commit()
        return (
            jsonify(
                {
                    "message": "Claim submitted and pending staff verification.",
                    "claim_reference": claim_reference,
                }
            ),
            201,
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Admin Authentication & Protected Staff Endpoints
# ---------------------------------------------------------------------------
@app.route("/api/admin/session", methods=["GET"])
def admin_session_status():
    """Return current admin session state."""
    if session.get("admin_id"):
        return jsonify(
            {
                "authenticated": True,
                "username": session.get("admin_username"),
                "display_name": session.get("admin_name"),
                "role": session.get("admin_role"),
            }
        )
    return jsonify({"authenticated": False})


@app.route("/api/admin/login", methods=["POST"])
def admin_login():
    """Authenticate an admin/staff user using hashed password verification."""
    payload = request.get_json(silent=True) or {}
    username = (payload.get("username") or "").strip()
    password = payload.get("password") or ""

    if not username or not password:
        return jsonify({"error": "Username and password are required."}), 400

    conn = get_db_connection()
    try:
        admin = conn.execute(
            "SELECT * FROM admins WHERE username = ?", (username,)
        ).fetchone()
        if not admin or not check_password_hash(admin["password_hash"], password):
            return jsonify({"error": "Invalid staff username or password."}), 401

        session["admin_id"] = admin["id"]
        session["admin_username"] = admin["username"]
        session["admin_name"] = admin["display_name"]
        session["admin_role"] = admin["role"]

        return jsonify(
            {
                "authenticated": True,
                "username": admin["username"],
                "display_name": admin["display_name"],
                "role": admin["role"],
            }
        )
    finally:
        conn.close()


@app.route("/api/admin/logout", methods=["POST"])
def admin_logout():
    """Clear the admin session."""
    session.clear()
    return jsonify({"authenticated": False, "message": "Signed out."})


@app.route("/api/admin/items", methods=["GET"])
@admin_required
def admin_list_items():
    """Return all items including private notes & contact info for authorized staff."""
    status_filter = (request.args.get("status") or "").strip()
    type_filter = (request.args.get("type") or "").strip().lower()

    clauses = []
    params = []
    if status_filter and status_filter in ALLOWED_STATUSES:
        clauses.append("status = ?")
        params.append(status_filter)
    if type_filter in ("lost", "found"):
        clauses.append("report_type = ?")
        params.append(type_filter)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    conn = get_db_connection()
    try:
        rows = conn.execute(
            f"SELECT * FROM items {where_sql} ORDER BY id DESC", params
        ).fetchall()
        items = [dict(r) for r in rows]
        for item in items:
            item["is_sample"] = bool(item["is_sample"])
        return jsonify({"items": items})
    finally:
        conn.close()


@app.route("/api/admin/items/<int:item_id>/status", methods=["PATCH"])
@admin_required
def admin_update_item_status(item_id):
    """Update an item's workflow status (Pending, Approved, Claim Submitted, Returned, Closed)."""
    payload = request.get_json(silent=True) or {}
    new_status = (payload.get("status") or "").strip()

    if new_status not in ALLOWED_STATUSES:
        return jsonify({"error": "Invalid status value."}), 400

    conn = get_db_connection()
    try:
        existing = conn.execute("SELECT id FROM items WHERE id = ?", (item_id,)).fetchone()
        if not existing:
            return jsonify({"error": "Item not found."}), 404

        conn.execute(
            "UPDATE items SET status = ? WHERE id = ?", (new_status, item_id)
        )
        conn.commit()
        return jsonify({"message": f"Status updated to {new_status}.", "status": new_status})
    finally:
        conn.close()


@app.route("/api/admin/claims", methods=["GET"])
@admin_required
def admin_list_claims():
    """Return all ownership claims with linked item details for staff verification."""
    conn = get_db_connection()
    try:
        rows = conn.execute(
            """
            SELECT
                c.id,
                c.item_id,
                c.claim_reference,
                c.ownership_explanation,
                c.claimant_contact,
                c.status AS claim_status,
                c.created_at,
                i.reference_code AS item_reference,
                i.title AS item_title,
                i.status AS item_status,
                i.private_notes AS item_private_notes
            FROM claims c
            JOIN items i ON c.item_id = i.id
            ORDER BY c.id DESC
            """
        ).fetchall()
        return jsonify({"claims": [dict(r) for r in rows]})
    finally:
        conn.close()


@app.route("/api/admin/claims/<int:claim_id>", methods=["PATCH"])
@admin_required
def admin_review_claim(claim_id):
    """Review a claim (Verified or Rejected) and optionally mark the item Returned."""
    payload = request.get_json(silent=True) or {}
    new_claim_status = (payload.get("status") or "").strip()
    mark_returned = bool(payload.get("mark_returned", False))

    if new_claim_status not in ALLOWED_CLAIM_STATUSES:
        return jsonify({"error": "Invalid claim status."}), 400

    conn = get_db_connection()
    try:
        claim = conn.execute("SELECT * FROM claims WHERE id = ?", (claim_id,)).fetchone()
        if not claim:
            return jsonify({"error": "Claim not found."}), 404

        conn.execute(
            "UPDATE claims SET status = ? WHERE id = ?", (new_claim_status, claim_id)
        )

        if new_claim_status == "Verified" and mark_returned:
            conn.execute(
                "UPDATE items SET status = 'Returned' WHERE id = ?", (claim["item_id"],)
            )
        elif new_claim_status == "Rejected":
            # If no other pending/verified claims remain, revert item to Approved
            other_active = conn.execute(
                """
                SELECT COUNT(*) FROM claims
                WHERE item_id = ? AND id != ? AND status IN ('Pending Review', 'Verified')
                """,
                (claim["item_id"], claim_id),
            ).fetchone()[0]
            if other_active == 0:
                conn.execute(
                    """
                    UPDATE items SET status = 'Approved'
                    WHERE id = ? AND status = 'Claim Submitted'
                    """,
                    (claim["item_id"],),
                )

        conn.commit()
        return jsonify({"message": f"Claim updated to {new_claim_status}."})
    finally:
        conn.close()


if __name__ == "__main__":
    init_db()
    app.run(debug=True, host="127.0.0.1", port=5000)
