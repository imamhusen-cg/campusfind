"""
app.py - Flask backend for CampusFind (College Lost-and-Found Portal).

Features:
- Main HTML portal route (/)
- Secure multi-image upload (JPG, JPEG, PNG, WebP; max 5 MB each, max 3 per report)
  and safe image-serving route (/uploads/<filename>)
- Rule-based Smart Match Finder comparing Lost reports against Found reports
- Predefined Campus Map locations & counts (/api/locations)
- Recovery Analytics endpoint (/api/analytics)
- Privacy-first Claims and Session-authenticated Admin Demo endpoints
"""

import json
import os
import re
import uuid
from datetime import date, datetime, timedelta
from functools import wraps
from flask import (
    Flask,
    abort,
    jsonify,
    make_response,
    render_template,
    request,
    send_from_directory,
    session,
)
from werkzeug.security import check_password_hash

from db import CAMPUS_LOCATIONS, UPLOAD_FOLDER, get_db_connection, init_db

app = Flask(__name__)

# Secret key for Flask session cookies (use environment variable in production)
app.secret_key = os.environ.get("CAMPUSFIND_SECRET_KEY", "campusfind-local-demo-secret-key")

# Upload limits
MAX_IMAGES_PER_REPORT = 3
MAX_IMAGE_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB per image
ALLOWED_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
SAFE_FILENAME_REGEX = re.compile(r"^[a-f0-9]{32}\.(jpg|jpeg|png|webp)$")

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

COLOUR_WORDS = {
    "black", "blue", "red", "silver", "white", "grey", "gray", "green",
    "yellow", "brown", "navy", "pink", "orange", "purple", "gold", "clear",
}

STOPWORDS = {
    "the", "and", "for", "with", "near", "from", "this", "that", "have", "has",
    "was", "were", "into", "onto", "outside", "inside", "around", "about",
    "item", "lost", "found", "left", "small", "large", "medium",
}

# Ensure SQLite DB and upload folder exist on startup
init_db()


def admin_required(view_func):
    """Decorator to protect admin-only API endpoints using server-side Flask sessions."""

    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not session.get("admin_id"):
            return jsonify({"error": "Authentication required. Please sign in as staff."}), 401
        return view_func(*args, **kwargs)

    return wrapped


def parse_image_paths(raw_json):
    """Safely parse JSON array of image filenames."""
    try:
        paths = json.loads(raw_json or "[]")
        if isinstance(paths, list):
            return [p for p in paths if isinstance(p, str)]
    except (ValueError, TypeError):
        pass
    return []


def serialize_public_item(row):
    """
    Convert a database row into a public-safe dictionary.
    Intentionally excludes private_notes and contact_info to protect privacy.
    """
    filenames = parse_image_paths(row["image_paths"])
    return {
        "id": row["id"],
        "reference_code": row["reference_code"],
        "report_type": row["report_type"],
        "title": row["title"],
        "category": row["category"],
        "item_date": row["item_date"],
        "location": row["location"],
        "location_zone": row["location_zone"],
        "description": row["description"],
        "image_urls": [f"/uploads/{name}" for name in filenames],
        "status": row["status"],
        "is_sample": bool(row["is_sample"]),
        "created_at": row["created_at"],
    }


def generate_reference_code(conn, prefix, table_name, column_name):
    """Generate a unique reference code like CF-2026-0007 or CLM-2026-0002."""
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


def is_valid_image_bytes(header_bytes, ext):
    """Verify file magic bytes match the claimed image extension."""
    if ext in ("jpg", "jpeg"):
        return header_bytes.startswith(b"\xff\xd8\xff")
    if ext == "png":
        return header_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == "webp":
        return len(header_bytes) >= 12 and header_bytes[:4] == b"RIFF" and header_bytes[8:12] == b"WEBP"
    return False


def save_uploaded_images(files):
    """
    Validate and save up to MAX_IMAGES_PER_REPORT uploaded image files.
    Returns (saved_filenames, error_message).
    """
    valid_files = [f for f in files if f and f.filename]
    if len(valid_files) > MAX_IMAGES_PER_REPORT:
        return [], f"You can upload a maximum of {MAX_IMAGES_PER_REPORT} images per report."

    saved_filenames = []
    os.makedirs(UPLOAD_FOLDER, exist_ok=True)

    for file_obj in valid_files:
        original_name = file_obj.filename or ""
        if "." not in original_name:
            return [], f"Unsupported file '{original_name}'. Allowed formats: JPG, JPEG, PNG, WebP."

        ext = original_name.rsplit(".", 1)[1].lower()
        if ext not in ALLOWED_IMAGE_EXTENSIONS:
            return [], f"Unsupported format '.{ext}'. Allowed formats: JPG, JPEG, PNG, WebP."

        # Read bytes to check size and magic header reliably
        data = file_obj.read()
        if len(data) == 0:
            return [], f"File '{original_name}' is empty."
        if len(data) > MAX_IMAGE_SIZE_BYTES:
            return [], f"File '{original_name}' exceeds the 5 MB limit."
        if not is_valid_image_bytes(data[:16], ext):
            return [], f"File '{original_name}' does not appear to be a valid {ext.upper()} image."

        safe_name = f"{uuid.uuid4().hex}.{ext}"
        dest_path = os.path.join(UPLOAD_FOLDER, safe_name)
        with open(dest_path, "wb") as out:
            out.write(data)
        saved_filenames.append(safe_name)

    return saved_filenames, None


def extract_tokens(text):
    """Tokenize text into meaningful lowercase keywords."""
    words = re.findall(r"[a-z0-9]{3,}", (text or "").lower())
    return {w for w in words if w not in STOPWORDS}


def find_smart_matches(conn, lost_item):
    """
    Explainable rule-based matching engine in Python.
    Compares a Lost item against active Found items using category, keywords,
    colour words, approximate location/zone, and date proximity.
    """
    found_rows = conn.execute(
        """
        SELECT * FROM items
        WHERE report_type = 'found'
          AND status NOT IN ('Returned', 'Closed')
          AND id != ?
        ORDER BY item_date DESC, id DESC
        """,
        (lost_item["id"],),
    ).fetchall()

    lost_text = f"{lost_item['title']} {lost_item['description']}"
    lost_tokens = extract_tokens(lost_text)
    lost_colours = lost_tokens & COLOUR_WORDS
    lost_loc_tokens = extract_tokens(lost_item["location"])

    try:
        lost_date = date.fromisoformat(lost_item["item_date"])
    except ValueError:
        lost_date = None

    matches = []
    for found in found_rows:
        score = 0
        reasons = []

        # 1. Category match
        if found["category"] == lost_item["category"]:
            score += 35
            reasons.append("Same category")

        # 2. Colour match
        found_text = f"{found['title']} {found['description']}"
        found_tokens = extract_tokens(found_text)
        shared_colours = sorted(lost_colours & found_tokens)
        if shared_colours:
            score += 15
            reasons.append(f"similar colour ({', '.join(shared_colours)})")

        # 3. Description / title keyword overlap (excluding colours already counted)
        shared_keywords = sorted((lost_tokens & found_tokens) - COLOUR_WORDS)
        if shared_keywords:
            kw_points = min(30, len(shared_keywords) * 10)
            score += kw_points
            reasons.append(f"matching keywords ({', '.join(shared_keywords[:3])})")

        # 4. Location zone or location keyword match
        found_loc_tokens = extract_tokens(found["location"])
        if found["location_zone"] == lost_item["location_zone"]:
            score += 15
            reasons.append(f"nearby location ({found['location_zone']})")
        elif lost_loc_tokens & found_loc_tokens:
            score += 10
            reasons.append("similar location description")

        # 5. Date proximity (within 7 days)
        if lost_date:
            try:
                found_date = date.fromisoformat(found["item_date"])
                day_diff = abs((found_date - lost_date).days)
                if day_diff <= 7:
                    score += 10
                    reasons.append("reported within 7 days")
            except ValueError:
                pass

        if score >= 35:
            item_dict = serialize_public_item(found)
            item_dict["match_score"] = min(score, 100)
            # Format readable reason sentence
            if len(reasons) > 1:
                reason_text = ", ".join(reasons[:-1]) + " and " + reasons[-1]
            else:
                reason_text = reasons[0] if reasons else "Partial detail match"
            item_dict["match_reason"] = reason_text[0].upper() + reason_text[1:] + "."
            matches.append(item_dict)

    matches.sort(key=lambda m: m["match_score"], reverse=True)
    return matches[:5]


# ---------------------------------------------------------------------------
# Web Page & Safe Image Serving Routes
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    """Serve the main CampusFind web application."""
    return render_template("index.html")


@app.route("/uploads/<filename>")
def serve_uploaded_image(filename):
    """
    Safely serve uploaded item images from UPLOAD_FOLDER.
    Validates strict UUID filename format and sets nosniff header.
    """
    if not SAFE_FILENAME_REGEX.match(filename):
        abort(404)
    file_path = os.path.join(UPLOAD_FOLDER, filename)
    if not os.path.isfile(file_path):
        abort(404)

    response = make_response(send_from_directory(UPLOAD_FOLDER, filename, as_attachment=False))
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


# ---------------------------------------------------------------------------
# Public API Endpoints
# ---------------------------------------------------------------------------
@app.route("/api/stats", methods=["GET"])
def get_stats():
    """Return summary counts for the Home page dashboard cards."""
    conn = get_db_connection()
    try:
        total = conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        lost = conn.execute("SELECT COUNT(*) FROM items WHERE report_type = 'lost'").fetchone()[0]
        found = conn.execute("SELECT COUNT(*) FROM items WHERE report_type = 'found'").fetchone()[0]
        returned = conn.execute("SELECT COUNT(*) FROM items WHERE status = 'Returned'").fetchone()[0]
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


@app.route("/api/locations", methods=["GET"])
def get_campus_locations():
    """Return predefined campus locations and active Lost/Found counts per zone."""
    conn = get_db_connection()
    try:
        rows = conn.execute(
            """
            SELECT location_zone, report_type, COUNT(*) AS cnt
            FROM items
            WHERE status NOT IN ('Closed')
            GROUP BY location_zone, report_type
            """
        ).fetchall()

        counts = {zone: {"lost": 0, "found": 0} for zone in CAMPUS_LOCATIONS}
        for r in rows:
            zone = r["location_zone"]
            if zone in counts and r["report_type"] in ("lost", "found"):
                counts[zone][r["report_type"]] = r["cnt"]

        result = []
        for zone_key, coords in CAMPUS_LOCATIONS.items():
            result.append(
                {
                    "zone": zone_key,
                    "label": coords["label"],
                    "lat": coords["lat"],
                    "lng": coords["lng"],
                    "lost_count": counts[zone_key]["lost"],
                    "found_count": counts[zone_key]["found"],
                }
            )
        return jsonify({"locations": result})
    finally:
        conn.close()


@app.route("/api/analytics", methods=["GET"])
def get_analytics():
    """Return recovery analytics from SQLite without inventing statistics."""
    conn = get_db_connection()
    try:
        total_reports = conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        lost_items = conn.execute("SELECT COUNT(*) FROM items WHERE report_type = 'lost'").fetchone()[0]
        found_items = conn.execute("SELECT COUNT(*) FROM items WHERE report_type = 'found'").fetchone()[0]
        returned_items = conn.execute("SELECT COUNT(*) FROM items WHERE status = 'Returned'").fetchone()[0]
        pending_claims = conn.execute("SELECT COUNT(*) FROM claims WHERE status = 'Pending Review'").fetchone()[0]
        sample_records = conn.execute("SELECT COUNT(*) FROM items WHERE is_sample = 1").fetchone()[0]

        cat_rows = conn.execute(
            "SELECT category, COUNT(*) AS cnt FROM items GROUP BY category ORDER BY cnt DESC"
        ).fetchall()
        categories = {r["category"]: r["cnt"] for r in cat_rows}

        status_rows = conn.execute(
            "SELECT status, COUNT(*) AS cnt FROM items GROUP BY status"
        ).fetchall()
        statuses = {r["status"]: r["cnt"] for r in status_rows}

        # Calculate average recovery time in hours only when valid timestamps exist
        returned_rows = conn.execute(
            "SELECT created_at, returned_at FROM items WHERE status = 'Returned' AND returned_at IS NOT NULL"
        ).fetchall()
        durations_hours = []
        for r in returned_rows:
            try:
                created_dt = datetime.fromisoformat(r["created_at"])
                returned_dt = datetime.fromisoformat(r["returned_at"])
                diff_hours = (returned_dt - created_dt).total_seconds() / 3600.0
                if diff_hours >= 0:
                    durations_hours.append(diff_hours)
            except ValueError:
                continue

        avg_recovery_hours = (
            round(sum(durations_hours) / len(durations_hours), 1)
            if durations_hours
            else None
        )

        return jsonify(
            {
                "total_reports": total_reports,
                "lost_items": lost_items,
                "found_items": found_items,
                "returned_items": returned_items,
                "pending_claims": pending_claims,
                "sample_records": sample_records,
                "user_records": total_reports - sample_records,
                "categories": categories,
                "statuses": statuses,
                "avg_recovery_hours": avg_recovery_hours,
                "returned_with_timestamps": len(durations_hours),
            }
        )
    finally:
        conn.close()


@app.route("/api/items", methods=["GET"])
def list_items():
    """
    List and filter public item reports.
    Query params: q, type, category, status, zone, sort (newest|oldest), limit
    """
    search_q = (request.args.get("q") or "").strip()
    report_type = (request.args.get("type") or "").strip().lower()
    category = (request.args.get("category") or "").strip()
    status = (request.args.get("status") or "").strip()
    zone = (request.args.get("zone") or "").strip()
    sort_order = (request.args.get("sort") or "newest").strip().lower()
    limit_param = request.args.get("limit", type=int)

    clauses = []
    params = []

    if search_q:
        like_term = f"%{search_q}%"
        clauses.append(
            "(title LIKE ? OR description LIKE ? OR location LIKE ? OR location_zone LIKE ? OR reference_code LIKE ?)"
        )
        params.extend([like_term, like_term, like_term, like_term, like_term])

    if report_type in ("lost", "found"):
        clauses.append("report_type = ?")
        params.append(report_type)

    if category and category in ALLOWED_CATEGORIES:
        clauses.append("category = ?")
        params.append(category)

    if status and status in ALLOWED_STATUSES:
        clauses.append("status = ?")
        params.append(status)

    if zone and (zone in CAMPUS_LOCATIONS or zone == "Other Campus Area"):
        clauses.append("location_zone = ?")
        params.append(zone)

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


@app.route("/api/items/<int:item_id>/matches", methods=["GET"])
def get_item_matches(item_id):
    """Return rule-based Smart Match suggestions for a Lost item."""
    conn = get_db_connection()
    try:
        row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if not row:
            return jsonify({"error": "Item not found."}), 404
        if row["report_type"] != "lost":
            return jsonify({"matches": []})

        matches = find_smart_matches(conn, row)
        return jsonify({"matches": matches})
    finally:
        conn.close()


@app.route("/api/items", methods=["POST"])
def create_item():
    """
    Validate and store a new Lost or Found item report.
    Supports multipart/form-data (with up to 3 image uploads) or application/json.
    """
    if request.content_type and "multipart/form-data" in request.content_type:
        payload = request.form
        uploaded_files = request.files.getlist("images")
    else:
        payload = request.get_json(silent=True) or {}
        uploaded_files = []

    report_type = (payload.get("report_type") or "").strip().lower()
    title = (payload.get("title") or "").strip()
    category = (payload.get("category") or "").strip()
    item_date = (payload.get("item_date") or "").strip()
    location_zone = (payload.get("location_zone") or "").strip()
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

    valid_zones = set(CAMPUS_LOCATIONS.keys()) | {"Other Campus Area"}
    if not location_zone:
        location_zone = "Main Academic Block"
    elif location_zone not in valid_zones:
        errors["location_zone"] = "Please select a valid campus location zone."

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

    # Validate & save uploaded images if any
    saved_filenames, img_error = save_uploaded_images(uploaded_files)
    if img_error:
        return jsonify({"error": img_error, "fields": {"images": img_error}}), 400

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
            # Clean up newly saved images on duplicate rejection
            for fn in saved_filenames:
                try:
                    os.remove(os.path.join(UPLOAD_FOLDER, fn))
                except OSError:
                    pass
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
                location, location_zone, description, private_notes, contact_info,
                image_paths, status, is_sample, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Pending', 0, ?)
            """,
            (
                reference_code,
                report_type,
                title,
                category,
                item_date,
                location,
                location_zone,
                description,
                private_notes,
                contact_info,
                json.dumps(saved_filenames),
                created_at,
            ),
        )
        conn.commit()
        new_row = conn.execute(
            "SELECT * FROM items WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()

        # Run Smart Match Finder if this is a Lost item
        smart_matches = find_smart_matches(conn, new_row) if report_type == "lost" else []

        return (
            jsonify(
                {
                    "message": "Report submitted successfully.",
                    "item": serialize_public_item(new_row),
                    "matches": smart_matches,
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
    supporting_info = (payload.get("supporting_info") or "").strip()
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
    if len(supporting_info) > 500:
        return jsonify({"error": "Supporting information must be 500 characters or fewer."}), 400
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
                supporting_info, claimant_contact, status, created_at
            ) VALUES (?, ?, ?, ?, ?, 'Pending Review', ?)
            """,
            (
                item_id,
                claim_reference,
                ownership_explanation,
                supporting_info,
                claimant_contact,
                created_at,
            ),
        )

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
    """Return all items including private notes, contact info, and image URLs for staff."""
    status_filter = (request.args.get("status") or "").strip()
    type_filter = (request.args.get("type") or "").strip().lower()
    search_q = (request.args.get("q") or "").strip()

    clauses = []
    params = []
    if status_filter and status_filter in ALLOWED_STATUSES:
        clauses.append("status = ?")
        params.append(status_filter)
    if type_filter in ("lost", "found"):
        clauses.append("report_type = ?")
        params.append(type_filter)
    if search_q:
        like_term = f"%{search_q}%"
        clauses.append("(title LIKE ? OR reference_code LIKE ? OR location LIKE ?)")
        params.extend([like_term, like_term, like_term])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    conn = get_db_connection()
    try:
        rows = conn.execute(
            f"SELECT * FROM items {where_sql} ORDER BY id DESC", params
        ).fetchall()
        items = []
        for r in rows:
            item = dict(r)
            item["is_sample"] = bool(item["is_sample"])
            item["image_urls"] = [f"/uploads/{name}" for name in parse_image_paths(r["image_paths"])]
            items.append(item)
        return jsonify({"items": items})
    finally:
        conn.close()


@app.route("/api/admin/items/<int:item_id>/status", methods=["PATCH"])
@admin_required
def admin_update_item_status(item_id):
    """Update an item's workflow status and record returned_at when marked Returned."""
    payload = request.get_json(silent=True) or {}
    new_status = (payload.get("status") or "").strip()

    if new_status not in ALLOWED_STATUSES:
        return jsonify({"error": "Invalid status value."}), 400

    conn = get_db_connection()
    try:
        existing = conn.execute("SELECT id, returned_at FROM items WHERE id = ?", (item_id,)).fetchone()
        if not existing:
            return jsonify({"error": "Item not found."}), 404

        if new_status == "Returned":
            returned_ts = existing["returned_at"] or datetime.now().isoformat()
            conn.execute(
                "UPDATE items SET status = ?, returned_at = ? WHERE id = ?",
                (new_status, returned_ts, item_id),
            )
        else:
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
                c.supporting_info,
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
                "UPDATE items SET status = 'Returned', returned_at = ? WHERE id = ?",
                (datetime.now().isoformat(), claim["item_id"]),
            )
        elif new_claim_status == "Rejected":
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
