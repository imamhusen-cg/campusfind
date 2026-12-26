"""
app.py - Zero-Admin Flask backend for CamFind (2-Way Hardware Drop Box + Web Portal).

Workflow:
1. Finder presses FOUND + 1-5 + # on the Arduino Drop Box -> /api/hardware/drop auto-publishes item!
2. Owner finds it in Browse Items -> clicks Claim -> /api/items/<id>/claim returns secret 4-digit Pickup Code!
3. Owner enters Pickup Code on Arduino keypad (C -> 4829 -> #) -> /api/hardware/verify-pickup
   verifies code, lights Green LED on box, and marks item Returned!
"""

import json
import os
import re
import uuid
from datetime import date, datetime
from flask import (
    Flask,
    Response,
    abort,
    jsonify,
    make_response,
    render_template,
    request,
    send_from_directory,
)

from db import (
    CAMPUS_LOCATION_OPTIONS,
    HARDWARE_PRESETS,
    IS_POSTGRES,
    UPLOAD_FOLDER,
    generate_pickup_code,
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


def serialize_public_item(row):
    """Never expose pickup_code in public listings."""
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
    found_rows = conn.execute(
        """
        SELECT * FROM items
        WHERE report_type = 'found' AND status = 'Active' AND id != ?
        ORDER BY item_date DESC, id DESC
        """,
        (lost_item["id"],),
    ).fetchall()

    lost_tokens = extract_tokens(f"{lost_item['title']} {lost_item['description']}")
    lost_colours = lost_tokens & COLOUR_WORDS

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

        if found["location_zone"] == lost_item["location_zone"]:
            score += 15
            reasons.append(f"nearby location ({found['location_zone']})")

        if score >= 35:
            d = serialize_public_item(found)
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
# 2-Way Hardware Drop Box Endpoints (Auto-Publish + Pickup Code Verify)
# ---------------------------------------------------------------------------
@app.route("/api/hardware/drop", methods=["POST"])
def hardware_auto_drop():
    """
    Called automatically by usb_bridge.py when a student presses FOUND/LOST + 1-5 + # on the Box.
    Zero admin work: immediately creates & publishes the listing in Browse Items!
    """
    payload = request.get_json(silent=True) or {}
    report_type = (payload.get("report_type") or "found").strip().lower()
    preset_code = (payload.get("preset_code") or "1").strip().upper()
    location_zone = (payload.get("location_zone") or "Main Academic Block").strip()

    if report_type not in ("lost", "found"):
        return jsonify({"error": "report_type must be lost or found."}), 400
    if not preset_code or not re.match(r"^[A-Z0-9\-]{1,16}$", preset_code):
        return jsonify({"error": "Invalid keypad code."}), 400

    # Map preset 1-5 to clean item name & category (fallback to Other if custom code)
    first_digit = preset_code[0]
    if preset_code in HARDWARE_PRESETS:
        title, category, desc = HARDWARE_PRESETS[preset_code]
    elif first_digit in HARDWARE_PRESETS:
        base_title, category, desc = HARDWARE_PRESETS[first_digit]
        title = f"{base_title} (Box #{preset_code})"
    else:
        title = f"Drop Box Item #{preset_code}"
        category = "Other"
        desc = f"Item submitted at the CamFind Hardware Box with code #{preset_code}."

    conn = get_db_connection()
    try:
        ref_code = generate_reference_code(conn, "CF", "items", "reference_code")
        pickup_code = generate_pickup_code(conn) if report_type == "found" else ""
        now_iso = datetime.now().isoformat()

        new_id = insert_returning_id(
            conn,
            """
            INSERT INTO items (
                reference_code, report_type, title, category, item_date,
                location, location_zone, description, box_code, pickup_code,
                image_paths, status, is_sample, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', 'Active', 0, ?)
            """,
            (
                ref_code,
                report_type,
                title,
                category,
                date.today().isoformat(),
                "CamFind Drop Box",
                location_zone if location_zone in set(CAMPUS_LOCATION_OPTIONS) else "Main Academic Block",
                desc,
                preset_code,
                pickup_code,
                now_iso,
            ),
        )

        summary = f"Auto-published from Box: {title} ({report_type.upper()} #{preset_code})"
        conn.execute(
            """
            INSERT INTO hardware_events (event_type, summary, item_id, acknowledged, created_at)
            VALUES ('DROP', ?, ?, 0, ?)
            """,
            (summary, new_id, now_iso),
        )
        conn.commit()

        row = conn.execute("SELECT * FROM items WHERE id = ?", (new_id,)).fetchone()
        return jsonify(
            {
                "message": summary,
                "item": serialize_public_item(row),
            }
        ), 201
    finally:
        conn.close()


@app.route("/api/hardware/verify-pickup", methods=["POST"])
def hardware_verify_pickup():
    """
    Called when the owner enters their 4-digit Pickup Code on the Arduino Box (C -> code -> #)
    or via the website Box Simulator. Verifies the code and marks the item Returned!
    """
    payload = request.get_json(silent=True) or {}
    pickup_code = (payload.get("pickup_code") or "").strip()

    if not re.match(r"^\d{4}$", pickup_code):
        return jsonify({"valid": False, "error": "Enter a valid 4-digit pickup code."}), 400

    conn = get_db_connection()
    try:
        item = conn.execute(
            """
            SELECT * FROM items
            WHERE pickup_code = ? AND report_type = 'found' AND status = 'Ready for Pickup'
            """,
            (pickup_code,),
        ).fetchone()

        if not item:
            return jsonify({"valid": False, "error": "Invalid or already used pickup code."}), 404

        now_iso = datetime.now().isoformat()
        conn.execute(
            "UPDATE items SET status = 'Returned', returned_at = ? WHERE id = ?",
            (now_iso, item["id"]),
        )
        summary = f"Pickup Verified on Box! {item['title']} ({item['reference_code']}) marked Returned."
        conn.execute(
            """
            INSERT INTO hardware_events (event_type, summary, item_id, acknowledged, created_at)
            VALUES ('RETURNED', ?, ?, 0, ?)
            """,
            (summary, item["id"], now_iso),
        )
        conn.commit()

        return jsonify(
            {
                "valid": True,
                "title": item["title"],
                "reference_code": item["reference_code"],
                "message": summary,
            }
        )
    finally:
        conn.close()


@app.route("/api/hardware/latest", methods=["GET"])
def get_latest_hardware_events():
    conn = get_db_connection()
    try:
        rows = conn.execute(
            """
            SELECT id, event_type, summary, item_id, created_at
            FROM hardware_events
            WHERE acknowledged = 0
            ORDER BY id DESC
            LIMIT 3
            """
        ).fetchall()
        return jsonify({"events": [dict(r) for r in rows]})
    finally:
        conn.close()


@app.route("/api/hardware/events/<int:event_id>/dismiss", methods=["POST"])
def dismiss_hardware_event(event_id):
    conn = get_db_connection()
    try:
        conn.execute("UPDATE hardware_events SET acknowledged = 1 WHERE id = ?", (event_id,))
        conn.commit()
        return jsonify({"ok": True})
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Public Item & Zero-Admin Instant Claim APIs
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

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    limit_sql = f"LIMIT {max(1, min(limit_param, 100))}" if limit_param else ""

    conn = get_db_connection()
    try:
        rows = conn.execute(
            f"SELECT * FROM items {where_sql} ORDER BY id DESC {limit_sql}",
            params,
        ).fetchall()
        return jsonify({"items": [serialize_public_item(r) for r in rows]})
    finally:
        conn.close()


@app.route("/api/items/<int:item_id>", methods=["GET"])
def get_item_detail(item_id):
    conn = get_db_connection()
    try:
        row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if not row:
            return jsonify({"error": "Item not found."}), 404
        data = serialize_public_item(row)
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

    conn = get_db_connection()
    try:
        saved_filenames, img_err = save_uploaded_images(uploaded_files, conn)
        if img_err:
            return jsonify({"error": img_err}), 400

        ref_code = generate_reference_code(conn, "CF", "items", "reference_code")
        pickup_code = generate_pickup_code(conn) if report_type == "found" else ""

        new_id = insert_returning_id(
            conn,
            """
            INSERT INTO items (
                reference_code, report_type, title, category, item_date,
                location, location_zone, description, box_code, pickup_code,
                image_paths, status, is_sample, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Active', 0, ?)
            """,
            (
                ref_code, report_type, title, category, item_date,
                location, location_zone, description, box_code, pickup_code,
                json.dumps(saved_filenames), datetime.now().isoformat(),
            ),
        )
        conn.commit()
        new_row = conn.execute("SELECT * FROM items WHERE id = ?", (new_id,)).fetchone()
        matches = find_smart_matches(conn, new_row) if report_type == "lost" else []

        return jsonify({"message": "Report published!", "item": serialize_public_item(new_row), "matches": matches}), 201
    finally:
        conn.close()


@app.route("/api/items/<int:item_id>/claim", methods=["POST"])
def claim_item(item_id):
    """
    Zero-Admin Claim: Owner provides brief identifying proof, item becomes 'Ready for Pickup',
    and the secret 4-digit Pickup Code is revealed ONLY to this claimant for Box verification!
    """
    payload = request.get_json(silent=True) or {}
    explanation = (payload.get("ownership_explanation") or "").strip()
    contact = (payload.get("claimant_contact") or "").strip()

    if len(explanation) < 5:
        return jsonify({"error": "Please enter a brief identifying detail (at least 5 characters)."}), 400

    conn = get_db_connection()
    try:
        item = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if not item:
            return jsonify({"error": "Item not found."}), 404
        if item["report_type"] != "found":
            return jsonify({"error": "Claims can only be made on Found items."}), 400
        if item["status"] != "Active":
            return jsonify({"error": f"This item is already '{item['status']}'."}), 400

        pickup_code = item["pickup_code"] or generate_pickup_code(conn)
        claim_ref = generate_reference_code(conn, "CLM", "claims", "claim_reference")

        conn.execute(
            """
            INSERT INTO claims (item_id, claim_reference, ownership_explanation, claimant_contact, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (item_id, claim_ref, explanation, contact, datetime.now().isoformat()),
        )
        conn.execute(
            "UPDATE items SET status = 'Ready for Pickup', pickup_code = ? WHERE id = ?",
            (pickup_code, item_id),
        )
        conn.commit()

        return jsonify(
            {
                "message": "Claim accepted! Use your 4-digit Pickup Code at the CamFind Box.",
                "claim_reference": claim_ref,
                "pickup_code": pickup_code,
            }
        ), 201
    finally:
        conn.close()


if __name__ == "__main__":
    init_db()
    app.run(debug=True, host="127.0.0.1", port=5000)
