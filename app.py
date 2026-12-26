"""
app.py - Flask backend for CampusFind (College Lost-and-Found Portal).

Features:
- Secure multi-image upload (JPG, JPEG, PNG, WebP; max 5 MB each, max 3 per report)
- Rule-based Smart Match Finder comparing Lost reports against Found reports
- Recovery Analytics endpoint (/api/analytics)
- My Reports endpoint (/api/my-reports)
- Privacy-first Contact Owner & Finder Communication System:
  - Student session authentication (with clearly labelled classroom demo accounts)
  - Scenario A: Finder contacts Lost-item owner privately + in-app notification + replies
  - Scenario B: Claimant submits Found-item claim + admin notification + approval coordination
- Session-authenticated Admin Demo endpoints
"""

import json
import os
import re
import time
import uuid
from datetime import date, datetime, timedelta
from functools import wraps
from flask import (
    Flask,
    Response,
    abort,
    jsonify,
    make_response,
    render_template,
    request,
    send_from_directory,
    session,
)
from werkzeug.security import check_password_hash, generate_password_hash

from db import (
    CAMPUS_LOCATION_OPTIONS,
    IS_POSTGRES,
    UPLOAD_FOLDER,
    generate_random_alias,
    get_db_connection,
    init_db,
    insert_returning_id,
)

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

ALLOWED_COMMUNITY_CATEGORIES = {
    "Lost & Found",
    "Campus Questions",
    "General Discussion",
    "Suggestions",
}

EMAIL_REGEX = re.compile(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+")
PHONE_OR_LONG_ID_REGEX = re.compile(r"(?<!\d)(?:\+?\d[\d\s\-]{8,}\d|\d{10,})(?!\d)")

# In-memory rate-limit tracker for prototype community actions
RATE_LIMIT_TRACKER = {}

COLOUR_WORDS = {
    "black", "blue", "red", "silver", "white", "grey", "gray", "green",
    "yellow", "brown", "navy", "pink", "orange", "purple", "gold", "clear",
}

STOPWORDS = {
    "the", "and", "for", "with", "near", "from", "this", "that", "have", "has",
    "was", "were", "into", "onto", "outside", "inside", "around", "about",
    "item", "lost", "found", "left", "small", "large", "medium",
}

COLLECTION_DESK_TEXT = (
    "Recommended collection location: College Lost-and-Found Desk / "
    "Social Welfare Dean's Office (subject to college approval)."
)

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


def user_required(view_func):
    """Decorator to protect student/user messaging and inbox endpoints."""

    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            return jsonify({"error": "Please sign in as a student to send or view private messages."}), 401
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


def format_image_url(path):
    """Map stored image path to either /static/sample_images/ or /uploads/."""
    if path.startswith("sample/"):
        return f"/static/sample_images/{path[7:]}"
    return f"/uploads/{path}"


def serialize_public_item(row):
    """
    Convert a database row into a public-safe dictionary.
    Intentionally excludes private_notes, contact_info, and personal user info.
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
        "image_urls": [format_image_url(name) for name in filenames],
        "box_code": row["box_code"] or "",
        "status": row["status"],
        "has_owner_account": bool(row["reporter_user_id"]),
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


def save_uploaded_images(files, conn):
    """
    Validate and save up to MAX_IMAGES_PER_REPORT uploaded image files
    into the persistent database (uploaded_images table) and local cache folder.
    """
    valid_files = [f for f in files if f and f.filename]
    if len(valid_files) > MAX_IMAGES_PER_REPORT:
        return [], f"You can upload a maximum of {MAX_IMAGES_PER_REPORT} images per report."

    saved_filenames = []
    os.makedirs(UPLOAD_FOLDER, exist_ok=True)
    mime_map = {
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "png": "image/png",
        "webp": "image/webp",
    }

    for file_obj in valid_files:
        original_name = file_obj.filename or ""
        if "." not in original_name:
            return [], f"Unsupported file '{original_name}'. Allowed formats: JPG, JPEG, PNG, WebP."

        ext = original_name.rsplit(".", 1)[1].lower()
        if ext not in ALLOWED_IMAGE_EXTENSIONS:
            return [], f"Unsupported format '.{ext}'. Allowed formats: JPG, JPEG, PNG, WebP."

        data = file_obj.read()
        if len(data) == 0:
            return [], f"File '{original_name}' is empty."
        if len(data) > MAX_IMAGE_SIZE_BYTES:
            return [], f"File '{original_name}' exceeds the 5 MB limit."
        if not is_valid_image_bytes(data[:16], ext):
            return [], f"File '{original_name}' does not appear to be a valid {ext.upper()} image."

        safe_name = f"{uuid.uuid4().hex}.{ext}"
        content_type = mime_map.get(ext, "application/octet-stream")

        # Store in persistent database (survives refresh & serverless redeployment)
        conn.execute(
            """
            INSERT INTO uploaded_images (filename, content_type, data, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (safe_name, content_type, data, datetime.now().isoformat()),
        )

        # Also write to local disk folder when running locally
        if not os.environ.get("VERCEL"):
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
    """Explainable rule-based matching engine in Python."""
    found_rows = conn.execute(
        """
        SELECT * FROM items
        WHERE report_type = 'found'
          AND is_archived = 0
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

        if found["category"] == lost_item["category"]:
            score += 35
            reasons.append("Same category")

        found_text = f"{found['title']} {found['description']}"
        found_tokens = extract_tokens(found_text)
        shared_colours = sorted(lost_colours & found_tokens)
        if shared_colours:
            score += 15
            reasons.append(f"similar colour ({', '.join(shared_colours)})")

        shared_keywords = sorted((lost_tokens & found_tokens) - COLOUR_WORDS)
        if shared_keywords:
            kw_points = min(30, len(shared_keywords) * 10)
            score += kw_points
            reasons.append(f"matching keywords ({', '.join(shared_keywords[:3])})")

        found_loc_tokens = extract_tokens(found["location"])
        if found["location_zone"] == lost_item["location_zone"]:
            score += 15
            reasons.append(f"nearby location ({found['location_zone']})")
        elif lost_loc_tokens & found_loc_tokens:
            score += 10
            reasons.append("similar location description")

        if lost_date:
            try:
                found_date = date.fromisoformat(found["item_date"])
                if abs((found_date - lost_date).days) <= 7:
                    score += 10
                    reasons.append("reported within 7 days")
            except ValueError:
                pass

        if score >= 35:
            item_dict = serialize_public_item(found)
            item_dict["match_score"] = min(score, 100)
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
    Safely serve uploaded item images from the persistent database (uploaded_images)
    with local disk fallback.
    """
    if not SAFE_FILENAME_REGEX.match(filename):
        abort(404)

    conn = get_db_connection()
    try:
        row = conn.execute(
            "SELECT content_type, data FROM uploaded_images WHERE filename = ?",
            (filename,),
        ).fetchone()
        if row:
            resp = Response(bytes(row["data"]), mimetype=row["content_type"])
            resp.headers["X-Content-Type-Options"] = "nosniff"
            resp.headers["Cache-Control"] = "public, max-age=86400"
            return resp
    finally:
        conn.close()

    file_path = os.path.join(UPLOAD_FOLDER, filename)
    if not os.path.isfile(file_path):
        abort(404)

    response = make_response(send_from_directory(UPLOAD_FOLDER, filename, as_attachment=False))
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.route("/api/health", methods=["GET"])
def health_check():
    """Report active database backend and cloud persistence status."""
    on_vercel = bool(os.environ.get("VERCEL"))
    return jsonify(
        {
            "status": "ok",
            "database": "postgresql" if IS_POSTGRES else "sqlite",
            "persistent_cloud": IS_POSTGRES or (not on_vercel),
            "ephemeral_warning": on_vercel and not IS_POSTGRES,
        }
    )


# ---------------------------------------------------------------------------
# Student Authentication (Classroom Demo & Session Auth)
# ---------------------------------------------------------------------------
@app.route("/api/auth/session", methods=["GET"])
def student_session_status():
    """Return current student login status and unread inbox count."""
    uid = session.get("user_id")
    if not uid:
        return jsonify({"authenticated": False, "unread_count": 0})

    conn = get_db_connection()
    try:
        unread_msgs = conn.execute(
            "SELECT COUNT(*) AS cnt FROM messages WHERE recipient_user_id = ? AND is_read = 0",
            (uid,),
        ).fetchone()["cnt"]
        unread_notifs = conn.execute(
            "SELECT COUNT(*) AS cnt FROM notifications WHERE user_id = ? AND is_read = 0",
            (uid,),
        ).fetchone()["cnt"]
        user_row = conn.execute(
            "SELECT community_alias FROM users WHERE id = ?", (uid,)
        ).fetchone()
        return jsonify(
            {
                "authenticated": True,
                "id": uid,
                "username": session.get("user_username"),
                "display_name": session.get("user_name"),
                "community_alias": user_row["community_alias"] if user_row else session.get("community_alias"),
                "is_demo": bool(session.get("user_is_demo", True)),
                "unread_count": unread_msgs + unread_notifs,
            }
        )
    finally:
        conn.close()


@app.route("/api/auth/login", methods=["POST"])
def student_login():
    """Authenticate a student user using hashed password verification."""
    payload = request.get_json(silent=True) or {}
    username = (payload.get("username") or "").strip()
    password = payload.get("password") or ""

    if not username or not password:
        return jsonify({"error": "Username and password are required."}), 400

    conn = get_db_connection()
    try:
        user = conn.execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()
        if not user or not check_password_hash(user["password_hash"], password):
            return jsonify({"error": "Invalid student username or password."}), 401

        session["user_id"] = user["id"]
        session["user_username"] = user["username"]
        session["user_name"] = user["display_name"]
        session["user_is_demo"] = bool(user["is_demo"])

        return jsonify(
            {
                "authenticated": True,
                "id": user["id"],
                "username": user["username"],
                "display_name": user["display_name"],
                "is_demo": bool(user["is_demo"]),
            }
        )
    finally:
        conn.close()


@app.route("/api/auth/register", methods=["POST"])
def student_register():
    """Register a new student account for private inbox & claim tracking."""
    payload = request.get_json(silent=True) or {}
    username = (payload.get("username") or "").strip().lower()
    display_name = (payload.get("display_name") or "").strip()
    password = payload.get("password") or ""

    if not re.match(r"^[a-z0-9_]{3,24}$", username):
        return jsonify({"error": "Username must be 3-24 lowercase letters, numbers, or underscores."}), 400
    if len(display_name) < 2 or len(display_name) > 50:
        return jsonify({"error": "Display name must be 2-50 characters."}), 400
    if len(password) < 6:
        return jsonify({"error": "Password must be at least 6 characters."}), 400

    conn = get_db_connection()
    try:
        exists = conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone()
        if exists:
            return jsonify({"error": "That username is already taken."}), 409

        uid = insert_returning_id(
            conn,
            """
            INSERT INTO users (username, password_hash, display_name, community_alias, is_demo, created_at)
            VALUES (?, ?, ?, ?, 0, ?)
            """,
            (
                username,
                generate_password_hash(password),
                display_name,
                generate_random_alias(),
                datetime.now().isoformat(),
            ),
        )
        conn.commit()
        session["user_id"] = uid
        session["user_username"] = username
        session["user_name"] = display_name
        session["user_is_demo"] = False

        return (
            jsonify(
                {
                    "authenticated": True,
                    "id": uid,
                    "username": username,
                    "display_name": display_name,
                    "is_demo": False,
                }
            ),
            201,
        )
    finally:
        conn.close()


@app.route("/api/auth/logout", methods=["POST"])
def student_logout():
    """Sign out the current student user."""
    for key in ("user_id", "user_username", "user_name", "user_is_demo"):
        session.pop(key, None)
    return jsonify({"authenticated": False})


# ---------------------------------------------------------------------------
# Public API Endpoints
# ---------------------------------------------------------------------------
@app.route("/api/stats", methods=["GET"])
def get_stats():
    """Return summary counts for the Home page dashboard cards."""
    conn = get_db_connection()
    try:
        total = conn.execute("SELECT COUNT(*) AS cnt FROM items WHERE is_archived = 0").fetchone()["cnt"]
        lost = conn.execute("SELECT COUNT(*) AS cnt FROM items WHERE is_archived = 0 AND report_type = 'lost'").fetchone()["cnt"]
        found = conn.execute("SELECT COUNT(*) AS cnt FROM items WHERE is_archived = 0 AND report_type = 'found'").fetchone()["cnt"]
        returned = conn.execute("SELECT COUNT(*) AS cnt FROM items WHERE status = 'Returned'").fetchone()["cnt"]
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


@app.route("/api/my-reports", methods=["GET"])
def get_my_reports():
    """Return reports submitted by the signed-in student or in the current session."""
    uid = session.get("user_id")
    session_refs = session.get("my_report_refs") or []

    if not uid and not session_refs:
        return jsonify({"items": [], "authenticated": False})

    clauses = []
    params = []
    if uid:
        clauses.append("reporter_user_id = ?")
        params.append(uid)
    if session_refs:
        placeholders = ",".join("?" for _ in session_refs)
        clauses.append(f"reference_code IN ({placeholders})")
        params.extend(session_refs)

    where_sql = " OR ".join(clauses)
    conn = get_db_connection()
    try:
        rows = conn.execute(
            f"SELECT * FROM items WHERE is_archived = 0 AND ({where_sql}) ORDER BY id DESC",
            params,
        ).fetchall()
        return jsonify(
            {
                "items": [serialize_public_item(r) for r in rows],
                "authenticated": bool(uid),
            }
        )
    finally:
        conn.close()


@app.route("/api/analytics", methods=["GET"])
def get_analytics():
    """
    Return filtered recovery analytics computed directly from the persistent database.
    Supports query params: start_date, end_date, category, type.
    Never exposes private claim details or personal user info.
    """
    start_date = (request.args.get("start_date") or "").strip()
    end_date = (request.args.get("end_date") or "").strip()
    category = (request.args.get("category") or "").strip()
    report_type = (request.args.get("type") or "").strip().lower()

    clauses = ["(is_archived = 0 OR status = 'Returned')"]
    params = []

    if start_date:
        clauses.append("item_date >= ?")
        params.append(start_date)
    if end_date:
        clauses.append("item_date <= ?")
        params.append(end_date)
    if category and category in ALLOWED_CATEGORIES:
        clauses.append("category = ?")
        params.append(category)
    if report_type in ("lost", "found"):
        clauses.append("report_type = ?")
        params.append(report_type)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    conn = get_db_connection()
    try:
        rows = conn.execute(
            f"""
            SELECT id, reference_code, report_type, title, category, item_date,
                   status, is_sample, created_at, returned_at
            FROM items
            {where_sql}
            ORDER BY item_date ASC, id ASC
            """,
            params,
        ).fetchall()

        total_reports = len(rows)
        lost_items = sum(1 for r in rows if r["report_type"] == "lost")
        found_items = sum(1 for r in rows if r["report_type"] == "found")
        returned_items = sum(1 for r in rows if r["status"] == "Returned")
        pending_reports = sum(1 for r in rows if r["status"] == "Pending")
        closed_items = sum(1 for r in rows if r["status"] == "Closed")
        sample_records = sum(1 for r in rows if r["is_sample"])

        # Recovery rate = Returned / (Returned + Closed) * 100 (excludes active unresolved reports)
        resolved_denominator = returned_items + closed_items
        recovery_rate = (
            round((returned_items / resolved_denominator) * 100, 1)
            if resolved_denominator > 0
            else None
        )

        # Category & Status distributions
        categories = {}
        statuses = {s: 0 for s in ("Pending", "Approved", "Claim Submitted", "Returned", "Closed")}
        monthly_map = {}
        durations_hours = []

        for r in rows:
            cat = r["category"]
            categories[cat] = categories.get(cat, 0) + 1

            st = r["status"]
            statuses[st] = statuses.get(st, 0) + 1

            # Monthly submitted count (using item_date YYYY-MM)
            sub_month = (r["item_date"] or r["created_at"] or "")[:7]
            if sub_month:
                if sub_month not in monthly_map:
                    monthly_map[sub_month] = {"month": sub_month, "submitted": 0, "returned": 0}
                monthly_map[sub_month]["submitted"] += 1

            if r["status"] == "Returned":
                ret_month = (r["returned_at"] or r["item_date"] or "")[:7]
                if ret_month:
                    if ret_month not in monthly_map:
                        monthly_map[ret_month] = {"month": ret_month, "submitted": 0, "returned": 0}
                    monthly_map[ret_month]["returned"] += 1

                if r["returned_at"] and r["created_at"]:
                    try:
                        created_dt = datetime.fromisoformat(r["created_at"])
                        returned_dt = datetime.fromisoformat(r["returned_at"])
                        diff_hours = (returned_dt - created_dt).total_seconds() / 3600.0
                        if diff_hours >= 0:
                            durations_hours.append(diff_hours)
                    except ValueError:
                        pass

        monthly_trend = [monthly_map[m] for m in sorted(monthly_map.keys())]
        avg_recovery_hours = (
            round(sum(durations_hours) / len(durations_hours), 1)
            if durations_hours
            else None
        )

        # Public-safe recent activity (latest submissions & returns, no private claim details)
        activity_rows = sorted(
            rows,
            key=lambda r: (r["returned_at"] or r["created_at"] or ""),
            reverse=True,
        )[:8]
        recent_activity = [
            {
                "id": r["id"],
                "reference_code": r["reference_code"],
                "title": r["title"],
                "report_type": r["report_type"],
                "category": r["category"],
                "status": r["status"],
                "is_sample": bool(r["is_sample"]),
                "activity_time": r["returned_at"] or r["created_at"],
                "activity_type": "Marked Returned" if r["status"] == "Returned" and r["returned_at"] else "Report Submitted",
            }
            for r in activity_rows
        ]

        return jsonify(
            {
                "total_reports": total_reports,
                "lost_items": lost_items,
                "found_items": found_items,
                "returned_items": returned_items,
                "pending_reports": pending_reports,
                "closed_items": closed_items,
                "resolved_denominator": resolved_denominator,
                "recovery_rate": recovery_rate,
                "sample_records": sample_records,
                "user_records": total_reports - sample_records,
                "categories": categories,
                "statuses": statuses,
                "monthly_trend": monthly_trend,
                "recent_activity": recent_activity,
                "avg_recovery_hours": avg_recovery_hours,
                "returned_with_timestamps": len(durations_hours),
            }
        )
    finally:
        conn.close()


@app.route("/api/items", methods=["GET"])
def list_items():
    """List and filter public item reports."""
    search_q = (request.args.get("q") or "").strip()
    report_type = (request.args.get("type") or "").strip().lower()
    category = (request.args.get("category") or "").strip()
    status = (request.args.get("status") or "").strip()
    zone = (request.args.get("zone") or "").strip()
    sort_order = (request.args.get("sort") or "newest").strip().lower()
    limit_param = request.args.get("limit", type=int)

    clauses = ["is_archived = 0"]
    params = []

    if search_q:
        like_term = f"%{search_q}%"
        clauses.append(
            "(title LIKE ? OR description LIKE ? OR location LIKE ? OR location_zone LIKE ? OR reference_code LIKE ? OR box_code LIKE ?)"
        )
        params.extend([like_term, like_term, like_term, like_term, like_term, like_term])

    if report_type in ("lost", "found"):
        clauses.append("report_type = ?")
        params.append(report_type)

    if category and category in ALLOWED_CATEGORIES:
        clauses.append("category = ?")
        params.append(category)

    if status and status in ALLOWED_STATUSES:
        clauses.append("status = ?")
        params.append(status)

    if zone and zone in CAMPUS_LOCATION_OPTIONS:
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
            "SELECT COUNT(*) AS cnt FROM claims WHERE item_id = ?", (item_id,)
        ).fetchone()["cnt"]

        data = serialize_public_item(row)
        data["claim_count"] = claim_count
        return jsonify({"item": data})
    finally:
        conn.close()


def cleanup_unused_images(conn, filenames):
    """Safely remove user-uploaded images from DB and disk when no longer referenced."""
    for fn in filenames:
        if not fn or fn.startswith("sample/"):
            continue
        conn.execute("DELETE FROM uploaded_images WHERE filename = ?", (fn,))
        disk_path = os.path.join(UPLOAD_FOLDER, fn)
        if os.path.isfile(disk_path):
            try:
                os.remove(disk_path)
            except OSError:
                pass


@app.route("/api/items/<int:item_id>", methods=["PATCH"])
@user_required
def update_user_item(item_id):
    """
    Allow an authenticated student to edit ONLY their own active report.
    Enforces ownership and restricts editing of Returned, Closed, or Claim Submitted items.
    """
    uid = session.get("user_id")
    if request.content_type and "multipart/form-data" in request.content_type:
        payload = request.form
        uploaded_files = request.files.getlist("images")
        remove_raw = payload.get("remove_images") or "[]"
    else:
        payload = request.get_json(silent=True) or {}
        uploaded_files = []
        remove_raw = json.dumps(payload.get("remove_images") or [])

    conn = get_db_connection()
    try:
        item = conn.execute(
            "SELECT * FROM items WHERE id = ? AND is_archived = 0", (item_id,)
        ).fetchone()
        if not item:
            return jsonify({"error": "Report not found."}), 404
        if item["reporter_user_id"] != uid:
            return jsonify({"error": "You are not authorized to edit another student's report."}), 403
        if item["status"] in ("Returned", "Closed", "Claim Submitted"):
            return (
                jsonify(
                    {
                        "error": f"Reports marked '{item['status']}' cannot be edited directly. Please request staff assistance."
                    }
                ),
                400,
            )

        title = (payload.get("title") or item["title"]).strip()
        category = (payload.get("category") or item["category"]).strip()
        item_date = (payload.get("item_date") or item["item_date"]).strip()
        location_zone = (payload.get("location_zone") or item["location_zone"]).strip()
        location = (payload.get("location") or item["location"]).strip()
        description = (payload.get("description") or item["description"]).strip()
        private_notes = (payload.get("private_notes") if "private_notes" in payload else item["private_notes"] or "").strip()
        contact_info = (payload.get("contact_info") if "contact_info" in payload else item["contact_info"] or "").strip()
        box_code = (payload.get("box_code") if "box_code" in payload else item["box_code"] or "").strip().upper()

        errors = {}
        if len(title) < 3 or len(title) > 100:
            errors["title"] = "Item name must be between 3 and 100 characters."
        if category not in ALLOWED_CATEGORIES:
            errors["category"] = "Please select a valid category."
        try:
            if date.fromisoformat(item_date) > date.today():
                errors["item_date"] = "Date cannot be in the future."
        except ValueError:
            errors["item_date"] = "Please enter a valid date (YYYY-MM-DD)."
        if location_zone not in set(CAMPUS_LOCATION_OPTIONS):
            errors["location_zone"] = "Please select a valid campus location."
        if len(location) < 3 or len(location) > 120:
            errors["location"] = "Approximate location must be between 3 and 120 characters."
        if len(description) < 10 or len(description) > 600:
            errors["description"] = "Public description must be between 10 and 600 characters."
        if box_code and not re.match(r"^[A-Z0-9\-]{1,16}$", box_code):
            errors["box_code"] = "Drop Box code may use only letters A-Z, numbers 0-9, and dashes (max 16)."
        if errors:
            return jsonify({"error": "Validation failed.", "fields": errors}), 400

        existing_paths = parse_image_paths(item["image_paths"])
        try:
            to_remove = set(json.loads(remove_raw))
        except (ValueError, TypeError):
            to_remove = set()

        kept_paths = [p for p in existing_paths if p not in to_remove and format_image_url(p) not in to_remove]
        removed_paths = [p for p in existing_paths if p not in kept_paths]

        valid_new_files = [f for f in uploaded_files if f and f.filename]
        if len(kept_paths) + len(valid_new_files) > MAX_IMAGES_PER_REPORT:
            return (
                jsonify(
                    {
                        "error": f"Total images cannot exceed {MAX_IMAGES_PER_REPORT} per report."
                    }
                ),
                400,
            )

        new_filenames, img_err = save_uploaded_images(valid_new_files, conn)
        if img_err:
            return jsonify({"error": img_err}), 400

        final_paths = kept_paths + new_filenames
        conn.execute(
            """
            UPDATE items
            SET title = ?, category = ?, item_date = ?, location_zone = ?,
                location = ?, description = ?, private_notes = ?, contact_info = ?,
                box_code = ?, image_paths = ?
            WHERE id = ? AND reporter_user_id = ?
            """,
            (
                title,
                category,
                item_date,
                location_zone,
                location,
                description,
                private_notes,
                contact_info,
                box_code,
                json.dumps(final_paths),
                item_id,
                uid,
            ),
        )
        cleanup_unused_images(conn, removed_paths)
        conn.commit()

        updated_row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        return jsonify({"message": "Report updated successfully.", "item": serialize_public_item(updated_row)})
    finally:
        conn.close()


@app.route("/api/items/<int:item_id>", methods=["DELETE"])
@user_required
def delete_user_item(item_id):
    """
    Allow an authenticated student to delete ONLY their own report.
    - Blocks deletion of Returned reports to preserve recovery analytics.
    - Soft-archives if related claims or messages exist; hard-deletes otherwise.
    """
    uid = session.get("user_id")
    conn = get_db_connection()
    try:
        item = conn.execute(
            "SELECT * FROM items WHERE id = ? AND is_archived = 0", (item_id,)
        ).fetchone()
        if not item:
            return jsonify({"error": "Report not found."}), 404
        if item["reporter_user_id"] != uid:
            return jsonify({"error": "You are not authorized to delete another student's report."}), 403
        if item["status"] == "Returned":
            return (
                jsonify(
                    {
                        "error": "Returned reports are preserved for recovery analytics and cannot be deleted. Request staff assistance if needed."
                    }
                ),
                400,
            )

        claim_cnt = conn.execute(
            "SELECT COUNT(*) AS cnt FROM claims WHERE item_id = ?", (item_id,)
        ).fetchone()["cnt"]
        msg_cnt = conn.execute(
            "SELECT COUNT(*) AS cnt FROM messages WHERE item_id = ?", (item_id,)
        ).fetchone()["cnt"]

        if claim_cnt > 0 or msg_cnt > 0 or item["status"] == "Claim Submitted":
            conn.execute(
                "UPDATE items SET is_archived = 1, status = 'Closed' WHERE id = ? AND reporter_user_id = ?",
                (item_id, uid),
            )
            conn.commit()
            return jsonify(
                {
                    "archived": True,
                    "message": "Report archived and removed from active listings (related claims/messages retained for audit).",
                }
            )

        paths = parse_image_paths(item["image_paths"])
        conn.execute("DELETE FROM items WHERE id = ? AND reporter_user_id = ?", (item_id, uid))
        cleanup_unused_images(conn, paths)
        conn.commit()
        return jsonify({"archived": False, "message": "Report deleted permanently."})
    finally:
        conn.close()


@app.route("/api/items/<int:item_id>/outcome", methods=["PATCH"])
@user_required
def mark_user_item_outcome(item_id):
    """Allow the report owner to mark their active report as Recovered (Returned) or Closed."""
    uid = session.get("user_id")
    payload = request.get_json(silent=True) or {}
    outcome = (payload.get("outcome") or "").strip()
    if outcome not in ("Returned", "Closed"):
        return jsonify({"error": "Outcome must be Returned or Closed."}), 400

    conn = get_db_connection()
    try:
        item = conn.execute(
            "SELECT * FROM items WHERE id = ? AND is_archived = 0", (item_id,)
        ).fetchone()
        if not item:
            return jsonify({"error": "Report not found."}), 404
        if item["reporter_user_id"] != uid:
            return jsonify({"error": "You are not authorized to update another student's report."}), 403
        if item["status"] == "Returned":
            return jsonify({"error": "This report is already marked as Returned."}), 400

        if outcome == "Returned":
            conn.execute(
                "UPDATE items SET status = 'Returned', returned_at = ? WHERE id = ? AND reporter_user_id = ?",
                (datetime.now().isoformat(), item_id, uid),
            )
        else:
            conn.execute(
                "UPDATE items SET status = 'Closed' WHERE id = ? AND reporter_user_id = ?",
                (item_id, uid),
            )
        conn.commit()
        return jsonify({"message": f"Report marked as {outcome}.", "status": outcome})
    finally:
        conn.close()


@app.route("/api/items/<int:item_id>/staff-assistance", methods=["POST"])
@user_required
def request_staff_assistance(item_id):
    """Notify administrators when a student requests help with a locked/disputed/returned report."""
    uid = session.get("user_id")
    payload = request.get_json(silent=True) or {}
    note = (payload.get("note") or "Student requested staff assistance with this report.").strip()[:300]

    conn = get_db_connection()
    try:
        item = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if not item:
            return jsonify({"error": "Report not found."}), 404
        if item["reporter_user_id"] != uid:
            return jsonify({"error": "You can only request assistance for your own report."}), 403

        conn.execute(
            """
            INSERT INTO notifications (user_id, for_admin, item_id, title, message, is_read, created_at)
            VALUES (NULL, 1, ?, ?, ?, 0, ?)
            """,
            (
                item_id,
                f"Staff Assistance Requested: {item['reference_code']}",
                f"Report owner requested staff help for {item['reference_code']} ({item['title']}): {note}",
                datetime.now().isoformat(),
            ),
        )
        conn.commit()
        return jsonify({"message": "Staff assistance request sent to the administrator."}), 201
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
    """Validate and store a new Lost or Found item report."""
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
    box_code = (payload.get("box_code") or "").strip().upper()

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

    valid_zones = set(CAMPUS_LOCATION_OPTIONS)
    if not location_zone:
        location_zone = "Main Academic Block"
    elif location_zone not in valid_zones:
        errors["location_zone"] = "Please select a valid campus location."

    if len(location) < 3 or len(location) > 120:
        errors["location"] = "Approximate location must be between 3 and 120 characters."
    if len(description) < 10 or len(description) > 600:
        errors["description"] = "Public description must be between 10 and 600 characters."
    if len(private_notes) > 400:
        errors["private_notes"] = "Private identifying details must be 400 characters or fewer."
    if len(contact_info) > 150:
        errors["contact_info"] = "Contact method must be 150 characters or fewer."
    if box_code and not re.match(r"^[A-Z0-9\-]{1,16}$", box_code):
        errors["box_code"] = "Drop Box keypad code may use only letters, numbers, and dashes (max 16)."

    if errors:
        return jsonify({"error": "Validation failed.", "fields": errors}), 400

    conn = get_db_connection()
    try:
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

        saved_filenames, img_error = save_uploaded_images(uploaded_files, conn)
        if img_error:
            return jsonify({"error": img_error, "fields": {"images": img_error}}), 400

        reference_code = generate_reference_code(conn, "CF", "items", "reference_code")
        created_at = datetime.now().isoformat()
        reporter_user_id = session.get("user_id")

        new_item_id = insert_returning_id(
            conn,
            """
            INSERT INTO items (
                reference_code, report_type, title, category, item_date,
                location, location_zone, description, private_notes, contact_info,
                box_code, image_paths, status, reporter_user_id, is_sample, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Pending', ?, 0, ?)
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
                box_code,
                json.dumps(saved_filenames),
                reporter_user_id,
                created_at,
            ),
        )
        conn.commit()
        my_refs = list(session.get("my_report_refs") or [])
        my_refs.append(reference_code)
        session["my_report_refs"] = my_refs

        new_row = conn.execute(
            "SELECT * FROM items WHERE id = ?", (new_item_id,)
        ).fetchone()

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


# ---------------------------------------------------------------------------
# Scenario A: Finder Contacts Lost-Item Owner Privately
# ---------------------------------------------------------------------------
@app.route("/api/items/<int:item_id>/found-message", methods=["POST"])
@user_required
def send_found_item_message(item_id):
    """
    Scenario A: A student who found a lost item sends a private message
    explaining where and when they found it. Delivered to the owner's Inbox
    with an in-app notification.
    """
    payload = request.get_json(silent=True) or {}
    body = (payload.get("body") or "").strip()

    if len(body) < 10 or len(body) > 800:
        return (
            jsonify(
                {
                    "error": "Please write at least 10 characters explaining where and when you found the item."
                }
            ),
            400,
        )

    sender_id = session.get("user_id")
    sender_name = session.get("user_name") or "A student"

    conn = get_db_connection()
    try:
        item = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if not item:
            return jsonify({"error": "Item not found."}), 404
        if item["report_type"] != "lost":
            return jsonify({"error": "Found-item notices can only be sent for Lost item listings."}), 400
        if item["status"] in ("Returned", "Closed"):
            return jsonify({"error": f"This item is already marked as {item['status']}."}), 400

        recipient_id = item["reporter_user_id"]
        if not recipient_id:
            return (
                jsonify(
                    {
                        "error": "This report was submitted without a student account. Please hand the item in at the Social Welfare Dean's Office."
                    }
                ),
                400,
            )
        if recipient_id == sender_id:
            return jsonify({"error": "You cannot send a found-item message to your own report."}), 400

        now_iso = datetime.now().isoformat()
        conn.execute(
            """
            INSERT INTO messages (
                item_id, sender_user_id, recipient_user_id, message_type, body, is_read, created_at
            ) VALUES (?, ?, ?, 'found_notice', ?, 0, ?)
            """,
            (item_id, sender_id, recipient_id, body, now_iso),
        )

        # Create in-app notification for the item's owner
        conn.execute(
            """
            INSERT INTO notifications (
                user_id, for_admin, item_id, title, message, is_read, created_at
            ) VALUES (?, 0, ?, ?, ?, 0, ?)
            """,
            (
                recipient_id,
                item_id,
                f"Someone may have found your {item['title']}",
                f"{sender_name} sent a private message on {item['reference_code']}. Open your Inbox to reply and coordinate collection.",
                now_iso,
            ),
        )

        conn.commit()
        return (
            jsonify(
                {
                    "message": "Your private message has been delivered to the owner's Inbox.",
                    "collection_note": COLLECTION_DESK_TEXT,
                }
            ),
            201,
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Scenario B: Claimant Submits Claim for Found Item (Notifies Admin)
# ---------------------------------------------------------------------------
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

    claimant_user_id = session.get("user_id")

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
        now_iso = datetime.now().isoformat()

        conn.execute(
            """
            INSERT INTO claims (
                item_id, claim_reference, claimant_user_id, ownership_explanation,
                supporting_info, claimant_contact, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'Pending Review', ?)
            """,
            (
                item_id,
                claim_reference,
                claimant_user_id,
                ownership_explanation,
                supporting_info,
                claimant_contact,
                now_iso,
            ),
        )

        if item["status"] in ("Pending", "Approved"):
            conn.execute(
                "UPDATE items SET status = 'Claim Submitted' WHERE id = ?", (item_id,)
            )

        # Notify administrator of the new claim request
        conn.execute(
            """
            INSERT INTO notifications (
                user_id, for_admin, item_id, title, message, is_read, created_at
            ) VALUES (NULL, 1, ?, ?, ?, 0, ?)
            """,
            (
                item_id,
                f"New Claim: {claim_reference}",
                f"A ownership claim ({claim_reference}) was submitted for {item['reference_code']} ({item['title']}).",
                now_iso,
            ),
        )

        conn.commit()
        return (
            jsonify(
                {
                    "message": "Claim submitted and administrator notified for verification.",
                    "claim_reference": claim_reference,
                    "collection_note": COLLECTION_DESK_TEXT,
                }
            ),
            201,
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Private Student Inbox, Replies & Notifications (Authorized Users Only)
# ---------------------------------------------------------------------------
@app.route("/api/inbox", methods=["GET"])
@user_required
def get_user_inbox():
    """
    Return ONLY the authenticated user's own notifications, message threads, and claims.
    Enforces server-side authorization so users cannot see other students' messages.
    """
    uid = session.get("user_id")
    conn = get_db_connection()
    try:
        notifs = conn.execute(
            """
            SELECT id, item_id, title, message, is_read, created_at
            FROM notifications
            WHERE user_id = ?
            ORDER BY id DESC
            LIMIT 30
            """,
            (uid,),
        ).fetchall()

        msg_rows = conn.execute(
            """
            SELECT
                m.id,
                m.item_id,
                m.sender_user_id,
                m.recipient_user_id,
                m.message_type,
                m.body,
                m.is_read,
                m.created_at,
                i.reference_code AS item_reference,
                i.title AS item_title,
                i.status AS item_status,
                i.report_type AS item_type,
                i.location_zone AS item_zone,
                i.image_paths AS item_image_paths,
                su.community_alias AS sender_alias,
                ru.community_alias AS recipient_alias
            FROM messages m
            JOIN items i ON m.item_id = i.id
            JOIN users su ON m.sender_user_id = su.id
            JOIN users ru ON m.recipient_user_id = ru.id
            WHERE m.sender_user_id = ? OR m.recipient_user_id = ?
            ORDER BY m.id ASC
            """,
            (uid, uid),
        ).fetchall()

        # Group messages into conversation threads by (item_id, other_user_id)
        threads_map = {}
        for r in msg_rows:
            other_id = r["recipient_user_id"] if r["sender_user_id"] == uid else r["sender_user_id"]
            other_alias = r["recipient_alias"] if r["sender_user_id"] == uid else r["sender_alias"]
            thread_key = f"{r['item_id']}:{other_id}"

            if thread_key not in threads_map:
                imgs = parse_image_paths(r["item_image_paths"])
                threads_map[thread_key] = {
                    "thread_key": thread_key,
                    "item_id": r["item_id"],
                    "item_reference": r["item_reference"],
                    "item_title": r["item_title"],
                    "item_status": r["item_status"],
                    "item_type": r["item_type"],
                    "item_zone": r["item_zone"],
                    "item_image_url": format_image_url(imgs[0]) if imgs else None,
                    "other_user_id": other_id,
                    "other_user_alias": other_alias,
                    "unread_count": 0,
                    "last_message": "",
                    "last_timestamp": r["created_at"],
                    "messages": [],
                }

            is_unread = (r["recipient_user_id"] == uid) and (not bool(r["is_read"]))
            if is_unread:
                threads_map[thread_key]["unread_count"] += 1

            threads_map[thread_key]["last_message"] = r["body"]
            threads_map[thread_key]["last_timestamp"] = r["created_at"]
            threads_map[thread_key]["messages"].append(
                {
                    "id": r["id"],
                    "is_mine": r["sender_user_id"] == uid,
                    "sender_alias": r["sender_alias"],
                    "message_type": r["message_type"],
                    "body": r["body"],
                    "is_read": bool(r["is_read"]),
                    "created_at": r["created_at"],
                }
            )

        threads = list(threads_map.values())
        threads.reverse()  # Newest threads first

        claim_rows = conn.execute(
            """
            SELECT
                c.claim_reference,
                c.status AS claim_status,
                c.created_at,
                i.id AS item_id,
                i.reference_code AS item_reference,
                i.title AS item_title,
                i.status AS item_status
            FROM claims c
            JOIN items i ON c.item_id = i.id
            WHERE c.claimant_user_id = ?
            ORDER BY c.id DESC
            """,
            (uid,),
        ).fetchall()

        return jsonify(
            {
                "notifications": [dict(n) for n in notifs],
                "threads": threads,
                "my_claims": [dict(c) for c in claim_rows],
                "collection_note": COLLECTION_DESK_TEXT,
            }
        )
    finally:
        conn.close()


@app.route("/api/messages/reply", methods=["POST"])
@user_required
def reply_to_thread():
    """Allow an authorized participant in an item thread to send a private reply."""
    payload = request.get_json(silent=True) or {}
    item_id = payload.get("item_id")
    recipient_user_id = payload.get("recipient_user_id")
    body = (payload.get("body") or "").strip()

    if not item_id or not recipient_user_id:
        return jsonify({"error": "Missing item or recipient reference."}), 400
    if len(body) < 2 or len(body) > 800:
        return jsonify({"error": "Reply must be between 2 and 800 characters."}), 400

    uid = session.get("user_id")
    sender_name = session.get("user_name") or "Student"
    if uid == recipient_user_id:
        return jsonify({"error": "Cannot reply to yourself."}), 400

    conn = get_db_connection()
    try:
        item = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if not item:
            return jsonify({"error": "Item not found."}), 404

        # Server-side authorization: user must already be part of a thread on this item
        existing_participant = conn.execute(
            """
            SELECT 1 FROM messages
            WHERE item_id = ?
              AND ((sender_user_id = ? AND recipient_user_id = ?)
                OR (sender_user_id = ? AND recipient_user_id = ?))
            LIMIT 1
            """,
            (item_id, uid, recipient_user_id, recipient_user_id, uid),
        ).fetchone()

        if not existing_participant:
            return jsonify({"error": "You are not authorized to message in this conversation."}), 403

        now_iso = datetime.now().isoformat()
        conn.execute(
            """
            INSERT INTO messages (
                item_id, sender_user_id, recipient_user_id, message_type, body, is_read, created_at
            ) VALUES (?, ?, ?, 'reply', ?, 0, ?)
            """,
            (item_id, uid, recipient_user_id, body, now_iso),
        )

        conn.execute(
            """
            INSERT INTO notifications (
                user_id, for_admin, item_id, title, message, is_read, created_at
            ) VALUES (?, 0, ?, ?, ?, 0, ?)
            """,
            (
                recipient_user_id,
                item_id,
                f"New reply on {item['reference_code']}",
                f"{sender_name} replied regarding '{item['title']}'.",
                now_iso,
            ),
        )

        conn.commit()
        return jsonify({"message": "Reply sent."}), 201
    finally:
        conn.close()


@app.route("/api/inbox/read", methods=["POST"])
@user_required
def mark_inbox_read():
    """Mark all notifications and received messages for the current user as read."""
    uid = session.get("user_id")
    conn = get_db_connection()
    try:
        conn.execute("UPDATE notifications SET is_read = 1 WHERE user_id = ?", (uid,))
        conn.execute("UPDATE messages SET is_read = 1 WHERE recipient_user_id = ?", (uid,))
        conn.commit()
        return jsonify({"ok": True})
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
    """Clear the admin session keys."""
    for key in ("admin_id", "admin_username", "admin_name", "admin_role"):
        session.pop(key, None)
    return jsonify({"authenticated": False, "message": "Signed out."})


@app.route("/api/admin/notifications", methods=["GET"])
@admin_required
def admin_list_notifications():
    """Return admin notifications (e.g., new claim submissions)."""
    conn = get_db_connection()
    try:
        rows = conn.execute(
            """
            SELECT id, item_id, title, message, is_read, created_at
            FROM notifications
            WHERE for_admin = 1
            ORDER BY id DESC
            LIMIT 25
            """
        ).fetchall()
        return jsonify({"notifications": [dict(r) for r in rows]})
    finally:
        conn.close()


@app.route("/api/admin/notifications/read", methods=["POST"])
@admin_required
def admin_mark_notifications_read():
    """Mark all admin notifications as read."""
    conn = get_db_connection()
    try:
        conn.execute("UPDATE notifications SET is_read = 1 WHERE for_admin = 1")
        conn.commit()
        return jsonify({"ok": True})
    finally:
        conn.close()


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
        clauses.append("(title LIKE ? OR reference_code LIKE ? OR location LIKE ? OR box_code LIKE ?)")
        params.extend([like_term, like_term, like_term, like_term])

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
            item["image_urls"] = [format_image_url(name) for name in parse_image_paths(r["image_paths"])]
            items.append(item)
        return jsonify({"items": items})
    finally:
        conn.close()


@app.route("/api/admin/dropbox-entry", methods=["POST"])
@admin_required
def admin_create_dropbox_entry():
    """
    Allow authorized staff to manually log a physical CamFind Drop Box note
    (with its 4x4 keypad code) directly onto the portal as an Approved report.
    """
    payload = request.get_json(silent=True) or {}
    report_type = (payload.get("report_type") or "").strip().lower()
    box_code = (payload.get("box_code") or "").strip().upper()
    title = (payload.get("title") or "").strip()
    category = (payload.get("category") or "").strip()
    location_zone = (payload.get("location_zone") or "Main Academic Block").strip()
    location = (payload.get("location") or "").strip()
    description = (payload.get("description") or "").strip()
    item_date = (payload.get("item_date") or date.today().isoformat()).strip()

    if report_type not in ("lost", "found"):
        return jsonify({"error": "Select Lost (Red LED) or Found (Green LED)."}), 400
    if not box_code or not re.match(r"^[A-Z0-9\-]{1,16}$", box_code):
        return jsonify({"error": "Enter a valid Drop Box keypad code (1-16 chars, e.g. 1042)."}), 400
    if len(title) < 3 or len(title) > 100:
        return jsonify({"error": "Item name must be 3-100 characters."}), 400
    if category not in ALLOWED_CATEGORIES:
        return jsonify({"error": "Please select a valid category."}), 400
    if location_zone not in set(CAMPUS_LOCATION_OPTIONS):
        location_zone = "Main Academic Block"
    if len(location) < 3 or len(location) > 120:
        return jsonify({"error": "Approximate location must be 3-120 characters."}), 400
    if len(description) < 10 or len(description) > 600:
        return jsonify({"error": "Description must be 10-600 characters."}), 400

    conn = get_db_connection()
    try:
        ref_code = generate_reference_code(conn, "CF", "items", "reference_code")
        now_iso = datetime.now().isoformat()
        new_id = insert_returning_id(
            conn,
            """
            INSERT INTO items (
                reference_code, report_type, title, category, item_date,
                location, location_zone, description, private_notes, contact_info,
                box_code, image_paths, status, reporter_user_id, is_sample, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', 'Approved', NULL, 0, ?)
            """,
            (
                ref_code,
                report_type,
                title,
                category,
                item_date,
                location,
                location_zone,
                description,
                f"Logged manually from physical CamFind Drop Box (Keypad Code #{box_code}).",
                "Logged at Social Welfare Desk from Drop Box",
                box_code,
                now_iso,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM items WHERE id = ?", (new_id,)).fetchone()
        return jsonify(
            {
                "message": f"Drop Box entry #{box_code} logged as {ref_code}.",
                "item": serialize_public_item(row),
            }
        ), 201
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
                c.claimant_user_id,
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
    """Review a claim (Verified or Rejected), notify claimant, and enable collection coordination."""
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

        item = conn.execute("SELECT * FROM items WHERE id = ?", (claim["item_id"],)).fetchone()
        now_iso = datetime.now().isoformat()

        conn.execute(
            "UPDATE claims SET status = ? WHERE id = ?", (new_claim_status, claim_id)
        )

        if new_claim_status == "Verified":
            if mark_returned:
                conn.execute(
                    "UPDATE items SET status = 'Returned', returned_at = ? WHERE id = ?",
                    (now_iso, claim["item_id"]),
                )
            if claim["claimant_user_id"]:
                conn.execute(
                    """
                    INSERT INTO notifications (
                        user_id, for_admin, item_id, title, message, is_read, created_at
                    ) VALUES (?, 0, ?, ?, ?, 0, ?)
                    """,
                    (
                        claim["claimant_user_id"],
                        claim["item_id"],
                        f"Claim Approved: {claim['claim_reference']}",
                        f"Your ownership claim for {item['reference_code']} ({item['title']}) was approved! {COLLECTION_DESK_TEXT}",
                        now_iso,
                    ),
                )
                # Open a coordination thread between finder and claimant if both have user accounts
                if item and item["reporter_user_id"] and item["reporter_user_id"] != claim["claimant_user_id"]:
                    conn.execute(
                        """
                        INSERT INTO messages (
                            item_id, sender_user_id, recipient_user_id, message_type, body, is_read, created_at
                        ) VALUES (?, ?, ?, 'collection_coord', ?, 0, ?)
                        """,
                        (
                            item["id"],
                            item["reporter_user_id"],
                            claim["claimant_user_id"],
                            f"Staff verified claim {claim['claim_reference']}. You can use this thread to coordinate handover at the College Lost-and-Found Desk / Social Welfare Dean's Office (subject to college approval).",
                            now_iso,
                        ),
                    )
        elif new_claim_status == "Rejected":
            other_active = conn.execute(
                """
                SELECT COUNT(*) AS cnt FROM claims
                WHERE item_id = ? AND id != ? AND status IN ('Pending Review', 'Verified')
                """,
                (claim["item_id"], claim_id),
            ).fetchone()["cnt"]
            if other_active == 0:
                conn.execute(
                    """
                    UPDATE items SET status = 'Approved'
                    WHERE id = ? AND status = 'Claim Submitted'
                    """,
                    (claim["item_id"],),
                )
            if claim["claimant_user_id"]:
                conn.execute(
                    """
                    INSERT INTO notifications (
                        user_id, for_admin, item_id, title, message, is_read, created_at
                    ) VALUES (?, 0, ?, ?, ?, 0, ?)
                    """,
                    (
                        claim["claimant_user_id"],
                        claim["item_id"],
                        f"Claim Update: {claim['claim_reference']}",
                        f"Your claim for {item['reference_code']} ({item['title']}) could not be verified by staff.",
                        now_iso,
                    ),
                )

        conn.commit()
        return jsonify({"message": f"Claim updated to {new_claim_status}."})
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# CampusConnect: Anonymous Campus Community
# ---------------------------------------------------------------------------
def get_or_create_community_alias(conn):
    """
    Return a stable pseudonym for the current user.
    If signed in, uses the user's stored community_alias; otherwise uses a session alias.
    """
    uid = session.get("user_id")
    if uid:
        row = conn.execute("SELECT community_alias FROM users WHERE id = ?", (uid,)).fetchone()
        if row and row["community_alias"]:
            return row["community_alias"]

    if not session.get("community_alias"):
        session["community_alias"] = generate_random_alias()
    return session["community_alias"]


def contains_private_pii(text):
    """Check if text appears to contain an email address, phone number, or long ID number."""
    if EMAIL_REGEX.search(text or ""):
        return "For privacy, please do not post email addresses in public community discussions."
    if PHONE_OR_LONG_ID_REGEX.search(text or ""):
        return "For privacy, please do not post phone numbers or long ID numbers in public community discussions."
    return None


def check_rate_limit(action_name, cooldown_seconds):
    """Simple per-client rate limiter to prevent spam."""
    actor = f"u:{session.get('user_id')}" if session.get("user_id") else f"ip:{request.remote_addr}:{session.get('community_alias', '')}"
    key = f"{actor}:{action_name}"
    now_ts = time.time()
    last_ts = RATE_LIMIT_TRACKER.get(key, 0)
    if now_ts - last_ts < cooldown_seconds:
        wait_sec = int(cooldown_seconds - (now_ts - last_ts)) + 1
        return f"Please wait {wait_sec} seconds before posting again."
    RATE_LIMIT_TRACKER[key] = now_ts
    return None


@app.route("/api/community/alias", methods=["GET"])
def get_community_alias():
    """Return the current user's stable anonymous pseudonym."""
    conn = get_db_connection()
    try:
        alias = get_or_create_community_alias(conn)
        return jsonify({"alias": alias})
    finally:
        conn.close()


@app.route("/api/community/posts", methods=["GET"])
def list_community_posts():
    """List active anonymous community posts with threaded comments."""
    q = (request.args.get("q") or "").strip()
    category = (request.args.get("category") or "").strip()
    sort_by = (request.args.get("sort") or "newest").strip().lower()

    clauses = ["status = 'active'"]
    params = []
    if q:
        like_term = f"%{q}%"
        clauses.append("(title LIKE ? OR body LIKE ? OR author_alias LIKE ?)")
        params.extend([like_term, like_term, like_term])
    if category and category in ALLOWED_COMMUNITY_CATEGORIES:
        clauses.append("category = ?")
        params.append(category)

    where_sql = f"WHERE {' AND '.join(clauses)}"
    order_sql = (
        "ORDER BY helpful_count DESC, id DESC"
        if sort_by == "helpful"
        else "ORDER BY id DESC"
    )

    conn = get_db_connection()
    try:
        alias = get_or_create_community_alias(conn)
        helpful_set = set(session.get("helpful_posts") or [])

        post_rows = conn.execute(
            f"""
            SELECT id, author_alias, category, title, body, helpful_count, is_sample, created_at
            FROM community_posts
            {where_sql}
            {order_sql}
            """,
            params,
        ).fetchall()

        post_ids = [r["id"] for r in post_rows]
        comments_by_post = {pid: [] for pid in post_ids}

        if post_ids:
            placeholders = ",".join("?" for _ in post_ids)
            comment_rows = conn.execute(
                f"""
                SELECT id, post_id, parent_comment_id, author_alias, body, created_at
                FROM community_comments
                WHERE post_id IN ({placeholders}) AND status = 'active'
                ORDER BY id ASC
                """,
                post_ids,
            ).fetchall()
            for cr in comment_rows:
                comments_by_post[cr["post_id"]].append(dict(cr))

        posts = []
        for r in post_rows:
            d = dict(r)
            d["is_sample"] = bool(d["is_sample"])
            d["user_marked_helpful"] = d["id"] in helpful_set
            d["comments"] = comments_by_post.get(d["id"], [])
            posts.append(d)

        return jsonify({"alias": alias, "posts": posts})
    finally:
        conn.close()


@app.route("/api/community/posts", methods=["POST"])
def create_community_post():
    """Create a new anonymous community post with PII and rate-limit checks."""
    rate_err = check_rate_limit("community_post", 10)
    if rate_err:
        return jsonify({"error": rate_err}), 429

    payload = request.get_json(silent=True) or {}
    category = (payload.get("category") or "").strip()
    title = (payload.get("title") or "").strip()
    body = (payload.get("body") or "").strip()

    if category not in ALLOWED_COMMUNITY_CATEGORIES:
        return jsonify({"error": "Please select a valid community category."}), 400
    if len(title) < 4 or len(title) > 120:
        return jsonify({"error": "Post title must be between 4 and 120 characters."}), 400
    if len(body) < 10 or len(body) > 1000:
        return jsonify({"error": "Post content must be between 10 and 1000 characters."}), 400

    pii_err = contains_private_pii(f"{title} {body}")
    if pii_err:
        return jsonify({"error": pii_err}), 400

    conn = get_db_connection()
    try:
        alias = get_or_create_community_alias(conn)
        uid = session.get("user_id")
        now_iso = datetime.now().isoformat()

        new_post_id = insert_returning_id(
            conn,
            """
            INSERT INTO community_posts (
                author_alias, user_id, category, title, body, helpful_count, report_count, status, is_sample, created_at
            ) VALUES (?, ?, ?, ?, ?, 0, 0, 'active', 0, ?)
            """,
            (alias, uid, category, title, body, now_iso),
        )
        conn.commit()
        return jsonify({"message": "Post published anonymously.", "id": new_post_id, "alias": alias}), 201
    finally:
        conn.close()


@app.route("/api/community/posts/<int:post_id>/helpful", methods=["POST"])
def mark_post_helpful(post_id):
    """Mark a community post as helpful (once per session)."""
    helpful_posts = list(session.get("helpful_posts") or [])
    if post_id in helpful_posts:
        return jsonify({"error": "You have already marked this post as helpful."}), 400

    conn = get_db_connection()
    try:
        post = conn.execute(
            "SELECT id FROM community_posts WHERE id = ? AND status = 'active'", (post_id,)
        ).fetchone()
        if not post:
            return jsonify({"error": "Post not found."}), 404

        conn.execute(
            "UPDATE community_posts SET helpful_count = helpful_count + 1 WHERE id = ?",
            (post_id,),
        )
        conn.commit()
        helpful_posts.append(post_id)
        session["helpful_posts"] = helpful_posts
        return jsonify({"message": "Marked as helpful."})
    finally:
        conn.close()


@app.route("/api/community/posts/<int:post_id>/comments", methods=["POST"])
def create_community_comment(post_id):
    """Add a comment or threaded reply to an active community post."""
    rate_err = check_rate_limit("community_comment", 4)
    if rate_err:
        return jsonify({"error": rate_err}), 429

    payload = request.get_json(silent=True) or {}
    body = (payload.get("body") or "").strip()
    parent_comment_id = payload.get("parent_comment_id")

    if len(body) < 2 or len(body) > 600:
        return jsonify({"error": "Comment must be between 2 and 600 characters."}), 400

    pii_err = contains_private_pii(body)
    if pii_err:
        return jsonify({"error": pii_err}), 400

    conn = get_db_connection()
    try:
        post = conn.execute(
            "SELECT id FROM community_posts WHERE id = ? AND status = 'active'", (post_id,)
        ).fetchone()
        if not post:
            return jsonify({"error": "Post not found."}), 404

        if parent_comment_id is not None:
            parent = conn.execute(
                "SELECT id FROM community_comments WHERE id = ? AND post_id = ? AND status = 'active'",
                (parent_comment_id, post_id),
            ).fetchone()
            if not parent:
                return jsonify({"error": "Parent comment not found."}), 404

        alias = get_or_create_community_alias(conn)
        uid = session.get("user_id")
        now_iso = datetime.now().isoformat()

        conn.execute(
            """
            INSERT INTO community_comments (
                post_id, parent_comment_id, author_alias, user_id, body, report_count, status, created_at
            ) VALUES (?, ?, ?, ?, ?, 0, 'active', ?)
            """,
            (post_id, parent_comment_id, alias, uid, body, now_iso),
        )
        conn.commit()
        return jsonify({"message": "Comment added.", "alias": alias}), 201
    finally:
        conn.close()


@app.route("/api/community/report", methods=["POST"])
def report_community_content():
    """Allow users to report inappropriate community posts or comments."""
    payload = request.get_json(silent=True) or {}
    target_type = (payload.get("target_type") or "").strip().lower()
    target_id = payload.get("target_id")
    reason = (payload.get("reason") or "").strip()

    if target_type not in ("post", "comment") or not target_id:
        return jsonify({"error": "Invalid report target."}), 400
    if len(reason) < 5 or len(reason) > 300:
        return jsonify({"error": "Please provide a brief reason (5-300 characters)."}), 400

    conn = get_db_connection()
    try:
        table = "community_posts" if target_type == "post" else "community_comments"
        exists = conn.execute(f"SELECT id FROM {table} WHERE id = ?", (target_id,)).fetchone()
        if not exists:
            return jsonify({"error": "Target content not found."}), 404

        alias = get_or_create_community_alias(conn)
        now_iso = datetime.now().isoformat()

        conn.execute(
            """
            INSERT INTO community_reports (target_type, target_id, reason, reporter_alias, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (target_type, target_id, reason, alias, now_iso),
        )
        conn.execute(
            f"UPDATE {table} SET report_count = report_count + 1 WHERE id = ?",
            (target_id,),
        )
        conn.commit()
        return jsonify({"message": "Report submitted to administrators for moderation."}), 201
    finally:
        conn.close()


@app.route("/api/admin/community", methods=["GET"])
@admin_required
def admin_list_community():
    """Return community posts, reported comments, and moderation reports for staff."""
    conn = get_db_connection()
    try:
        posts = conn.execute(
            """
            SELECT id, author_alias, category, title, body, helpful_count, report_count, status, is_sample, created_at
            FROM community_posts
            ORDER BY report_count DESC, id DESC
            """
        ).fetchall()
        comments = conn.execute(
            """
            SELECT id, post_id, author_alias, body, report_count, status, created_at
            FROM community_comments
            WHERE report_count > 0 OR status != 'active'
            ORDER BY report_count DESC, id DESC
            """
        ).fetchall()
        reports = conn.execute(
            """
            SELECT id, target_type, target_id, reason, reporter_alias, created_at
            FROM community_reports
            ORDER BY id DESC
            LIMIT 30
            """
        ).fetchall()
        return jsonify(
            {
                "posts": [dict(p) for p in posts],
                "comments": [dict(c) for c in comments],
                "reports": [dict(r) for r in reports],
            }
        )
    finally:
        conn.close()


@app.route("/api/admin/community/<target_type>/<int:target_id>", methods=["PATCH"])
@admin_required
def admin_moderate_community(target_type, target_id):
    """Hide, remove, or restore a community post or comment."""
    if target_type not in ("post", "comment"):
        return jsonify({"error": "Invalid target type."}), 400

    payload = request.get_json(silent=True) or {}
    new_status = (payload.get("status") or "").strip().lower()
    if new_status not in ("active", "hidden", "removed"):
        return jsonify({"error": "Status must be active, hidden, or removed."}), 400

    table = "community_posts" if target_type == "post" else "community_comments"
    conn = get_db_connection()
    try:
        exists = conn.execute(f"SELECT id FROM {table} WHERE id = ?", (target_id,)).fetchone()
        if not exists:
            return jsonify({"error": "Content not found."}), 404

        conn.execute(f"UPDATE {table} SET status = ? WHERE id = ?", (new_status, target_id))
        conn.commit()
        return jsonify({"message": f"Community {target_type} marked as {new_status}."})
    finally:
        conn.close()


if __name__ == "__main__":
    init_db()
    app.run(debug=True, host="127.0.0.1", port=5000)
