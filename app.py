"""
app.py - Clean, streamlined Flask backend for CamFind (Hardware Drop Box + Web Portal).

Core Features:
- Item listings, search (including Drop Box keypad code), and filters
- Photo uploads (JPG/JPEG/PNG/WebP, max 3 images, 5 MB each) stored in DB
- Rule-based Smart Match Finder for Lost items
- Live Arduino Hardware Box integration (/api/hardware/event & /api/hardware/latest)
- Privacy-first ownership claims and Admin Demo management
"""

import json
import os
import re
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
from werkzeug.security import check_password_hash

from db import (
    CAMPUS_LOCATION_OPTIONS,
    IS_POSTGRES,
    UPLOAD_FOLDER,
    get_db_connection,
    init_db,
    insert_returning_id,
)

app = Flask(__name__)
app.secret_key = os.environ.get("CAMPUSFIND_SECRET_KEY", "campusfind-local-demo-secret-key")

MAX_IMAGES_PER_REPORT = 3
MAX_IMAGE_SIZE_BYTES = 5 * 1024 * 1024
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

ALLOWED_STATUSES = {"Pending", "Approved", "Claim Submitted", "Returned", "Closed"}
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

init_db()


def admin_required(view_func):
    """Protect admin endpoints using server-side Flask session cookies."""

    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not session.get("admin_id"):
            return jsonify({"error": "Please sign in as Admin first."}), 401
        return view_func(*args, **kwargs)

    return wrapped


def parse_image_paths(raw_json):
    try:
        paths = json.loads(raw_json or "[]")
        if isinstance(paths, list):
            return [p for p in paths if isinstance(p, str)]
    except (ValueError, TypeError):
        pass
    return []


def format_image_url(path):
    if path.startswith("sample/"):
        return f"/static/sample_images/{path[7:]}"
    return f"/uploads/{path}"


def serialize_item(row):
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
        "box_code": row["box_code"] or "",
        "image_urls": [format_image_url(name) for name in filenames],
        "status": row["status"],
        "is_sample": bool(row["is_sample"]),
        "created_at": row["created_at"],
    }


def generate_reference_code(conn, prefix, table_name, column_name):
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
    if ext in ("jpg", "jpeg"):
        return header_bytes.startswith(b"\xff\xd8\xff")
    if ext == "png":
        return header_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == "webp":
        return len(header_bytes) >= 12 and header_bytes[:4] == b"RIFF" and header_bytes[8:12] == b"WEBP"
    return False


def save_uploaded_images(files, conn):
    valid_files = [f for f in files if f and f.filename]
    if len(valid_files) > MAX_IMAGES_PER_REPORT:
        return [], f"Maximum {MAX_IMAGES_PER_REPORT} images allowed."

    saved = []
    os.makedirs(UPLOAD_FOLDER, exist_ok=True)
    mime_map = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}

    for f in valid_files:
        name = f.filename or ""
        ext = name.rsplit(".", 1)[1].lower() if "." in name else ""
        if ext not in ALLOWED_IMAGE_EXTENSIONS:
            return [], f"Unsupported format '{name}'. Use JPG, JPEG, PNG, or WebP."

        data = f.read()
        if not data or len(data) > MAX_IMAGE_SIZE_BYTES:
            return [], f"Image '{name}' must be between 1 byte and 5 MB."
        if not is_valid_image_bytes(data[:16], ext):
            return [], f"File '{name}' is not a valid {ext.upper()} image."

        safe_name = f"{uuid.uuid4().hex}.{ext}"
        conn.execute(
            "INSERT INTO uploaded_images (filename, content_type, data, created_at) VALUES (?, ?, ?, ?)",
            (safe_name, mime_map.get(ext, "application/octet-stream"), data, datetime.now().isoformat()),
        )
        if not os.environ.get("VERCEL"):
            with open(os.path.join(UPLOAD_FOLDER, safe_name), "wb") as out:
                out.write(data)
        saved.append(safe_name)

    return saved, None


def extract_tokens(text):
    words = re.findall(r"[a-z0-9]{3,}", (text or "").lower())
    return {w for w in words if w not in STOPWORDS}


def find_smart_matches(conn, lost_item):
    """Rule-based matching comparing a Lost item against active Found items."""
    found_rows = conn.execute(
        """
        SELECT * FROM items
        WHERE report_type = 'found' AND status NOT IN ('Returned', 'Closed') AND id != ?
        ORDER BY item_date DESC, id DESC
        """,
        (lost_item["id"],),
    ).fetchall()

    lost_tokens = extract_tokens(f"{lost_item['title']} {lost_item['description']}")
    lost_colours = lost_tokens & COLOUR_WORDS
    lost_loc = extract_tokens(lost_item["location"])

    matches = []
    for found in found_rows:
        score = 0
        reasons = []
        if found["category"] == lost_item["category"]:
            score += 35
            reasons.append("Same category")

        found_tokens = extract_tokens(f"{found['title']} {found['description']}")
        shared_colours = sorted(lost_colours & found_tokens)
        if shared_colours:
            score += 15
            reasons.append(f"similar colour ({', '.join(shared_colours)})")

        shared_kw = sorted((lost_tokens & found_tokens) - COLOUR_WORDS)
        if shared_kw:
            score += min(30, len(shared_kw) * 10)
            reasons.append(f"matching keywords ({', '.join(shared_kw[:3])})")

        if found["location_zone"] == lost_item["location_zone"] or (lost_loc & extract_tokens(found["location"])):
            score += 15
            reasons.append(f"nearby location ({found['location_zone']})")

        if score >= 35:
            d = serialize_item(found)
            d["match_score"] = min(score, 100)
            d["match_reason"] = ", ".join(reasons).capitalize() + "."
            matches.append(d)

    matches.sort(key=lambda m: m["match_score"], reverse=True)
    return matches[:4]


# ---------------------------------------------------------------------------
# Web & Image Routes
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/uploads/<filename>")
def serve_uploaded_image(filename):
    if not SAFE_FILENAME_REGEX.match(filename):
        abort(404)
    conn = get_db_connection()
    try:
        row = conn.execute(
            "SELECT content_type, data FROM uploaded_images WHERE filename = ?", (filename,)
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
    resp = make_response(send_from_directory(UPLOAD_FOLDER, filename, as_attachment=False))
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


@app.route("/api/health", methods=["GET"])
def health_check():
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
# Live Hardware Box Endpoints (Arduino USB Bridge -> Website)
# ---------------------------------------------------------------------------
@app.route("/api/hardware/event", methods=["POST"])
def receive_hardware_event():
    """
    Receive a live event from hardware/usb_bridge.py (or demo trigger).
    Payload: { "report_type": "lost"|"found", "box_code": "1055", "source": "Arduino USB" }
    """
    payload = request.get_json(silent=True) or {}
    report_type = (payload.get("report_type") or "").strip().lower()
    box_code = (payload.get("box_code") or "").strip().upper()
    source = (payload.get("source") or "Arduino USB").strip()[:40]

    if report_type not in ("lost", "found"):
        return jsonify({"error": "report_type must be lost or found."}), 400
    if not box_code or not re.match(r"^[A-Z0-9\-]{1,16}$", box_code):
        return jsonify({"error": "Invalid keypad code."}), 400

    conn = get_db_connection()
    try:
        new_id = insert_returning_id(
            conn,
            """
            INSERT INTO hardware_events (report_type, box_code, source, handled, created_at)
            VALUES (?, ?, ?, 0, ?)
            """,
            (report_type, box_code, source, datetime.now().isoformat()),
        )
        conn.commit()
        return jsonify(
            {
                "id": new_id,
                "report_type": report_type,
                "box_code": box_code,
                "source": source,
                "message": f"Hardware signal received: {report_type.upper()} #{box_code}",
            }
        ), 201
    finally:
        conn.close()


@app.route("/api/hardware/latest", methods=["GET"])
def get_latest_hardware_events():
    """Return unhandled signals from the Arduino Drop Box for live UI updates."""
    conn = get_db_connection()
    try:
        rows = conn.execute(
            """
            SELECT id, report_type, box_code, source, created_at
            FROM hardware_events
            WHERE handled = 0
            ORDER BY id DESC
            LIMIT 5
            """
        ).fetchall()
        return jsonify({"events": [dict(r) for r in rows]})
    finally:
        conn.close()


@app.route("/api/hardware/events/<int:event_id>/dismiss", methods=["POST"])
def dismiss_hardware_event(event_id):
    conn = get_db_connection()
    try:
        conn.execute("UPDATE hardware_events SET handled = 1 WHERE id = ?", (event_id,))
        conn.commit()
        return jsonify({"ok": True})
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Public Item & Claim APIs
# ---------------------------------------------------------------------------
@app.route("/api/stats", methods=["GET"])
def get_stats():
    conn = get_db_connection()
    try:
        total = conn.execute("SELECT COUNT(*) AS cnt FROM items").fetchone()["cnt"]
        lost = conn.execute("SELECT COUNT(*) AS cnt FROM items WHERE report_type = 'lost'").fetchone()["cnt"]
        found = conn.execute("SELECT COUNT(*) AS cnt FROM items WHERE report_type = 'found'").fetchone()["cnt"]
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


@app.route("/api/items", methods=["GET"])
def list_items():
    search_q = (request.args.get("q") or "").strip()
    report_type = (request.args.get("type") or "").strip().lower()
    category = (request.args.get("category") or "").strip()
    status = (request.args.get("status") or "").strip()
    limit_param = request.args.get("limit", type=int)

    clauses = []
    params = []

    if search_q:
        like = f"%{search_q}%"
        clauses.append("(title LIKE ? OR description LIKE ? OR location LIKE ? OR location_zone LIKE ? OR reference_code LIKE ? OR box_code LIKE ?)")
        params.extend([like, like, like, like, like, like])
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
    limit_sql = f"LIMIT {max(1, min(limit_param, 100))}" if limit_param else ""

    conn = get_db_connection()
    try:
        rows = conn.execute(
            f"SELECT * FROM items {where_sql} ORDER BY item_date DESC, id DESC {limit_sql}",
            params,
        ).fetchall()
        return jsonify({"items": [serialize_item(r) for r in rows]})
    finally:
        conn.close()


@app.route("/api/items/<int:item_id>", methods=["GET"])
def get_item_detail(item_id):
    conn = get_db_connection()
    try:
        row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if not row:
            return jsonify({"error": "Item not found."}), 404
        data = serialize_item(row)
        data["matches"] = find_smart_matches(conn, row) if row["report_type"] == "lost" else []
        return jsonify({"item": data})
    finally:
        conn.close()


@app.route("/api/items", methods=["POST"])
def create_item():
    if request.content_type and "multipart/form-data" in request.content_type:
        payload = request.form
        uploaded_files = request.files.getlist("images")
    else:
        payload = request.get_json(silent=True) or {}
        uploaded_files = []

    report_type = (payload.get("report_type") or "").strip().lower()
    title = (payload.get("title") or "").strip()
    category = (payload.get("category") or "").strip()
    item_date = (payload.get("item_date") or date.today().isoformat()).strip()
    location_zone = (payload.get("location_zone") or "Main Academic Block").strip()
    location = (payload.get("location") or "").strip()
    description = (payload.get("description") or "").strip()
    box_code = (payload.get("box_code") or "").strip().upper()

    if report_type not in ("lost", "found"):
        return jsonify({"error": "Please select Lost or Found."}), 400
    if len(title) < 2 or len(title) > 100:
        return jsonify({"error": "Item name must be 2-100 characters."}), 400
    if category not in ALLOWED_CATEGORIES:
        return jsonify({"error": "Please select a valid category."}), 400
    if location_zone not in set(CAMPUS_LOCATION_OPTIONS):
        location_zone = "Main Academic Block"
    if len(location) < 2 or len(location) > 120:
        return jsonify({"error": "Please enter the campus spot."}), 400
    if len(description) < 5 or len(description) > 600:
        return jsonify({"error": "Please enter a brief description (5+ characters)."}), 400
    if box_code and not re.match(r"^[A-Z0-9\-]{1,16}$", box_code):
        return jsonify({"error": "Drop Box code may only use A-Z, 0-9, and dashes."}), 400

    conn = get_db_connection()
    try:
        saved_filenames, img_err = save_uploaded_images(uploaded_files, conn)
        if img_err:
            return jsonify({"error": img_err}), 400

        ref_code = generate_reference_code(conn, "CF", "items", "reference_code")
        new_id = insert_returning_id(
            conn,
            """
            INSERT INTO items (
                reference_code, report_type, title, category, item_date,
                location, location_zone, description, box_code, image_paths,
                status, is_sample, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Approved', 0, ?)
            """,
            (
                ref_code, report_type, title, category, item_date,
                location, location_zone, description, box_code,
                json.dumps(saved_filenames), datetime.now().isoformat(),
            ),
        )

        # Mark any matching pending hardware box signal as handled
        if box_code:
            conn.execute(
                "UPDATE hardware_events SET handled = 1 WHERE box_code = ?",
                (box_code,),
            )

        conn.commit()
        new_row = conn.execute("SELECT * FROM items WHERE id = ?", (new_id,)).fetchone()
        matches = find_smart_matches(conn, new_row) if report_type == "lost" else []

        return jsonify({"message": "Report published!", "item": serialize_item(new_row), "matches": matches}), 201
    finally:
        conn.close()


@app.route("/api/items/<int:item_id>/claims", methods=["POST"])
def submit_claim(item_id):
    payload = request.get_json(silent=True) or {}
    explanation = (payload.get("ownership_explanation") or "").strip()
    contact = (payload.get("claimant_contact") or "").strip()

    if len(explanation) < 8:
        return jsonify({"error": "Please describe how you can identify this item (8+ characters)."}), 400

    conn = get_db_connection()
    try:
        item = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if not item:
            return jsonify({"error": "Item not found."}), 404
        if item["report_type"] != "found":
            return jsonify({"error": "Claims can only be submitted for Found items."}), 400
        if item["status"] in ("Returned", "Closed"):
            return jsonify({"error": f"This item is already {item['status']}."}), 400

        claim_ref = generate_reference_code(conn, "CLM", "claims", "claim_reference")
        conn.execute(
            """
            INSERT INTO claims (item_id, claim_reference, ownership_explanation, claimant_contact, status, created_at)
            VALUES (?, ?, ?, ?, 'Pending Review', ?)
            """,
            (item_id, claim_ref, explanation, contact, datetime.now().isoformat()),
        )
        conn.execute("UPDATE items SET status = 'Claim Submitted' WHERE id = ?", (item_id,))
        conn.commit()
        return jsonify({"message": "Claim submitted for staff verification.", "claim_reference": claim_ref}), 201
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Admin Routes
# ---------------------------------------------------------------------------
@app.route("/api/admin/session", methods=["GET"])
def admin_session():
    if session.get("admin_id"):
        return jsonify({"authenticated": True, "display_name": session.get("admin_name")})
    return jsonify({"authenticated": False})


@app.route("/api/admin/login", methods=["POST"])
def admin_login():
    payload = request.get_json(silent=True) or {}
    username = (payload.get("username") or "").strip()
    password = payload.get("password") or ""

    conn = get_db_connection()
    try:
        admin = conn.execute("SELECT * FROM admins WHERE username = ?", (username,)).fetchone()
        if not admin or not check_password_hash(admin["password_hash"], password):
            return jsonify({"error": "Invalid username or password."}), 401
        session["admin_id"] = admin["id"]
        session["admin_name"] = admin["display_name"]
        return jsonify({"authenticated": True, "display_name": admin["display_name"]})
    finally:
        conn.close()


@app.route("/api/admin/logout", methods=["POST"])
def admin_logout():
    session.pop("admin_id", None)
    session.pop("admin_name", None)
    return jsonify({"authenticated": False})


@app.route("/api/admin/items", methods=["GET"])
@admin_required
def admin_list_items():
    conn = get_db_connection()
    try:
        rows = conn.execute("SELECT * FROM items ORDER BY id DESC").fetchall()
        return jsonify({"items": [serialize_item(r) for r in rows]})
    finally:
        conn.close()


@app.route("/api/admin/items/<int:item_id>/status", methods=["PATCH"])
@admin_required
def admin_update_status(item_id):
    payload = request.get_json(silent=True) or {}
    new_status = (payload.get("status") or "").strip()
    if new_status not in ALLOWED_STATUSES:
        return jsonify({"error": "Invalid status."}), 400

    conn = get_db_connection()
    try:
        if new_status == "Returned":
            conn.execute(
                "UPDATE items SET status = ?, returned_at = ? WHERE id = ?",
                (new_status, datetime.now().isoformat(), item_id),
            )
        else:
            conn.execute("UPDATE items SET status = ? WHERE id = ?", (new_status, item_id))
        conn.commit()
        return jsonify({"message": f"Updated to {new_status}."})
    finally:
        conn.close()


@app.route("/api/admin/items/<int:item_id>", methods=["DELETE"])
@admin_required
def admin_delete_item(item_id):
    conn = get_db_connection()
    try:
        row = conn.execute("SELECT image_paths FROM items WHERE id = ?", (item_id,)).fetchone()
        if not row:
            return jsonify({"error": "Item not found."}), 404
        for fn in parse_image_paths(row["image_paths"]):
            if not fn.startswith("sample/"):
                conn.execute("DELETE FROM uploaded_images WHERE filename = ?", (fn,))
        conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
        conn.commit()
        return jsonify({"message": "Item deleted."})
    finally:
        conn.close()


@app.route("/api/admin/claims", methods=["GET"])
@admin_required
def admin_list_claims():
    conn = get_db_connection()
    try:
        rows = conn.execute(
            """
            SELECT c.id, c.item_id, c.claim_reference, c.ownership_explanation,
                   c.claimant_contact, c.status AS claim_status, c.created_at,
                   i.reference_code AS item_reference, i.title AS item_title, i.box_code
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
    payload = request.get_json(silent=True) or {}
    new_status = (payload.get("status") or "").strip()
    if new_status not in ALLOWED_CLAIM_STATUSES:
        return jsonify({"error": "Invalid claim status."}), 400

    conn = get_db_connection()
    try:
        claim = conn.execute("SELECT * FROM claims WHERE id = ?", (claim_id,)).fetchone()
        if not claim:
            return jsonify({"error": "Claim not found."}), 404

        conn.execute("UPDATE claims SET status = ? WHERE id = ?", (new_status, claim_id))
        if new_status == "Verified":
            conn.execute(
                "UPDATE items SET status = 'Returned', returned_at = ? WHERE id = ?",
                (datetime.now().isoformat(), claim["item_id"]),
            )
        elif new_status == "Rejected":
            conn.execute(
                "UPDATE items SET status = 'Approved' WHERE id = ? AND status = 'Claim Submitted'",
                (claim["item_id"],),
            )
        conn.commit()
        return jsonify({"message": f"Claim marked {new_status}."})
    finally:
        conn.close()


if __name__ == "__main__":
    init_db()
    app.run(debug=True, host="127.0.0.1", port=5000)
