"""
app.py - Zero-Admin Flask backend for CamFind (Hidden-Zone Auto-Match + 2-Way Hardware Box).

Workflow:
1. LOST MAN (Box or Website): Reports item + hidden Campus Zone + Roll No.
   - Public listing hides Campus Zone & Roll No.
2. FOUND MAN (Box or Website): Drops item + hidden Campus Zone.
   - System auto-checks for a matching active Lost report (same Category + same hidden Zone).
   - If matched: links both items ('Match Found') and unlocks the 4-digit Pickup Code for the Lost Man!
3. CLAIMING MAN (If no pre-match yet): Opens Found item -> enters Roll No. + hidden Campus Zone + detail.
   - Wrong zone increments failed_attempts (2 wrong guesses -> 'Locked').
   - Right zone -> sets status 'Ready for Pickup' and reveals the 4-digit Pickup Code!
4. BOX PICKUP: Owner presses C -> 4-digit Pickup Code -> # on the Arduino Box.
   - /api/hardware/verify-pickup lights Green LED on box and marks item (and linked Lost report) 'Returned'!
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
    HARDWARE_ZONES,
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
MAX_CLAIM_ATTEMPTS = 2

ALLOWED_CATEGORIES = {
    "Electronics",
    "Stationery & Books",
    "ID & Cards",
    "Bottles & Containers",
    "Accessories",
    "Other",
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
    """
    Privacy-First Public Serializer:
    NEVER exposes hidden location_zone, roll_no, or pickup_code on public endpoints!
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
        "description": row["description"],
        "box_code": row["box_code"] or "",
        "failed_attempts": int(row["failed_attempts"] or 0),
        "zone_hidden": True,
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


def resolve_zone_input(raw_zone):
    """Map hardware zone key '1'-'5' or zone name to a canonical campus zone."""
    val = (raw_zone or "").strip()
    if val in HARDWARE_ZONES:
        return HARDWARE_ZONES[val]
    for option in CAMPUS_LOCATION_OPTIONS:
        if option.lower() == val.lower():
            return option
    return None


def try_auto_match(conn, item_row):
    """
    Hidden-Zone Auto-Match Engine:
    Pairs an Active Lost item and an Active Found item that share the same
    Category AND the exact same hidden Campus Zone.
    Returns matched_pair dict or None.
    """
    opposite_type = "lost" if item_row["report_type"] == "found" else "found"
    candidate = conn.execute(
        """
        SELECT * FROM items
        WHERE report_type = ?
          AND status = 'Active'
          AND category = ?
          AND LOWER(location_zone) = LOWER(?)
          AND matched_item_id IS NULL
          AND id != ?
        ORDER BY is_sample ASC, id DESC
        LIMIT 1
        """,
        (opposite_type, item_row["category"], item_row["location_zone"], item_row["id"]),
    ).fetchone()

    if not candidate:
        return None

    found_item = item_row if item_row["report_type"] == "found" else candidate
    lost_item = candidate if item_row["report_type"] == "found" else item_row

    pickup_code = found_item["pickup_code"] or generate_pickup_code(conn)

    conn.execute(
        """
        UPDATE items
        SET status = 'Match Found', matched_item_id = ?, pickup_code = ?
        WHERE id = ?
        """,
        (lost_item["id"], pickup_code, found_item["id"]),
    )
    conn.execute(
        """
        UPDATE items
        SET status = 'Match Found', matched_item_id = ?
        WHERE id = ?
        """,
        (found_item["id"], lost_item["id"]),
    )

    summary = (
        f"Auto-Match! {lost_item['reference_code']} matched {found_item['reference_code']} "
        f"({found_item['title']}). Owner can collect at Box!"
    )
    conn.execute(
        """
        INSERT INTO hardware_events (event_type, summary, item_id, acknowledged, created_at)
        VALUES ('MATCH', ?, ?, 0, ?)
        """,
        (summary, found_item["id"], datetime.now().isoformat()),
    )

    return {
        "lost_id": lost_item["id"],
        "lost_ref": lost_item["reference_code"],
        "lost_roll_no": lost_item["roll_no"] or "",
        "found_id": found_item["id"],
        "found_ref": found_item["reference_code"],
        "pickup_code": pickup_code,
        "summary": summary,
    }


# ---------------------------------------------------------------------------
# Web & Image Routes
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/hardware-guide")
def hardware_guide():
    return render_template("hardware_guide.html")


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
    conn = get_db_connection()
    try:
        cnt = conn.execute("SELECT COUNT(*) AS cnt FROM items").fetchone()["cnt"]
    finally:
        conn.close()
    return jsonify(
        {
            "status": "ok",
            "database": "postgresql" if IS_POSTGRES else "sqlite",
            "items_count": cnt,
            "persistent_cloud": IS_POSTGRES or (not on_vercel),
            "ephemeral_warning": on_vercel and not IS_POSTGRES,
        }
    )


# ---------------------------------------------------------------------------
# 2-Way Hardware Drop Box Endpoints (Auto-Publish + Hidden Zone + Auto-Match)
# ---------------------------------------------------------------------------
@app.route("/api/hardware/drop", methods=["POST"])
def hardware_auto_drop():
    """
    Called by usb_bridge.py or the Home Box Simulator:
    - FOUND mode: report_type='found', preset_code='1-5', zone_code='1-5'
    - LOST mode:  report_type='lost',  preset_code='1-5', zone_code='1-5', roll_no='3045'
    Automatically publishes item (with Campus Zone hidden!) and checks Auto-Match!
    """
    payload = request.get_json(silent=True) or {}
    report_type = (payload.get("report_type") or "found").strip().lower()
    preset_code = (payload.get("preset_code") or "1").strip().upper()
    raw_zone = payload.get("zone_code") or payload.get("location_zone") or "1"
    roll_no = (payload.get("roll_no") or "").strip().upper()

    if report_type not in ("lost", "found"):
        return jsonify({"error": "report_type must be lost or found."}), 400
    if not preset_code or not re.match(r"^[A-Z0-9\-]{1,16}$", preset_code):
        return jsonify({"error": "Invalid item keypad code."}), 400

    location_zone = resolve_zone_input(str(raw_zone))
    if not location_zone:
        return jsonify({"error": "Invalid campus zone (choose 1-5)."}), 400

    if report_type == "lost" and not re.match(r"^[A-Z0-9\-]{3,20}$", roll_no):
        return jsonify({"error": "Lost reports require a valid Student Roll No. (3+ chars)."}), 400

    first_digit = preset_code[0]
    if first_digit in HARDWARE_PRESETS:
        title, category, desc = HARDWARE_PRESETS[first_digit]
    else:
        title = f"Drop Box Item #{preset_code}"
        category = "Other"
        desc = "Item logged via the CamFind Hardware Box."

    public_location = "CamFind Drop Box" if report_type == "found" else "Logged via CamFind Box"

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
                location, location_zone, description, box_code, roll_no, pickup_code,
                image_paths, status, is_sample, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', 'Active', 0, ?)
            """,
            (
                ref_code,
                report_type,
                title,
                category,
                date.today().isoformat(),
                public_location,
                location_zone,
                desc,
                first_digit,
                roll_no if report_type == "lost" else "",
                pickup_code,
                now_iso,
            ),
        )

        summary = f"Box {report_type.upper()}: {title} ({ref_code}) auto-published!"
        conn.execute(
            """
            INSERT INTO hardware_events (event_type, summary, item_id, acknowledged, created_at)
            VALUES ('DROP', ?, ?, 0, ?)
            """,
            (summary, new_id, now_iso),
        )

        created_row = conn.execute("SELECT * FROM items WHERE id = ?", (new_id,)).fetchone()
        matched_pair = try_auto_match(conn, created_row)
        conn.commit()

        final_row = conn.execute("SELECT * FROM items WHERE id = ?", (new_id,)).fetchone()
        response_data = {
            "message": matched_pair["summary"] if matched_pair else summary,
            "matched": bool(matched_pair),
            "item": serialize_public_item(final_row),
        }
        # Only reveal pickup_code immediately if the LOST owner themselves just submitted & matched
        if matched_pair and report_type == "lost":
            response_data["pickup_code"] = matched_pair["pickup_code"]
        elif matched_pair and report_type == "found":
            response_data["matched_roll_no"] = matched_pair["lost_roll_no"]

        return jsonify(response_data), 201
    finally:
        conn.close()


@app.route("/api/hardware/verify-pickup", methods=["POST"])
def hardware_verify_pickup():
    """
    Called when the owner enters their 4-digit Pickup Code on the Arduino Box (C -> code -> #)
    or via the Home Box Simulator. Verifies the code and marks the item (and linked Lost report) Returned!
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
            WHERE pickup_code = ?
              AND report_type = 'found'
              AND status IN ('Ready for Pickup', 'Match Found')
            """,
            (pickup_code,),
        ).fetchone()

        if not item:
            return jsonify({"valid": False, "error": "Invalid, unclaimed, or already used pickup code."}), 404

        now_iso = datetime.now().isoformat()
        conn.execute(
            "UPDATE items SET status = 'Returned', returned_at = ? WHERE id = ?",
            (now_iso, item["id"]),
        )
        if item["matched_item_id"]:
            conn.execute(
                "UPDATE items SET status = 'Returned', returned_at = ? WHERE id = ?",
                (now_iso, item["matched_item_id"]),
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
# Lost Man Roll-No Match Lookup (Check My Pickup Code)
# ---------------------------------------------------------------------------
@app.route("/api/my-matches", methods=["GET"])
def check_my_matches():
    """
    Allows the Lost Man to enter their Roll No. (e.g. 3045 or 23CS045) to see
    their Lost reports and retrieve the 4-digit Pickup Code if Auto-Matched!
    """
    roll_no = (request.args.get("roll_no") or "").strip().upper()
    if len(roll_no) < 3:
        return jsonify({"error": "Enter your Student Roll No. (at least 3 characters)."}), 400

    conn = get_db_connection()
    try:
        lost_rows = conn.execute(
            """
            SELECT * FROM items
            WHERE report_type = 'lost' AND UPPER(roll_no) = ?
            ORDER BY id DESC
            """,
            (roll_no,),
        ).fetchall()

        results = []
        for lost in lost_rows:
            entry = serialize_public_item(lost)
            entry["pickup_code"] = None
            entry["matched_found_ref"] = None
            entry["matched_found_title"] = None

            if lost["matched_item_id"]:
                found = conn.execute("SELECT * FROM items WHERE id = ?", (lost["matched_item_id"],)).fetchone()
                if found:
                    entry["matched_found_ref"] = found["reference_code"]
                    entry["matched_found_title"] = found["title"]
                    if found["status"] in ("Match Found", "Ready for Pickup"):
                        entry["pickup_code"] = found["pickup_code"]
            results.append(entry)

        return jsonify({"roll_no": roll_no, "reports": results})
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Public Item & Hidden-Zone Claim APIs
# ---------------------------------------------------------------------------
@app.route("/api/stats", methods=["GET"])
def get_stats():
    conn = get_db_connection()
    try:
        total = conn.execute("SELECT COUNT(*) AS cnt FROM items").fetchone()["cnt"]
        lost = conn.execute("SELECT COUNT(*) AS cnt FROM items WHERE report_type = 'lost'").fetchone()["cnt"]
        found = conn.execute("SELECT COUNT(*) AS cnt FROM items WHERE report_type = 'found'").fetchone()["cnt"]
        returned = conn.execute("SELECT COUNT(*) AS cnt FROM items WHERE status = 'Returned'").fetchone()["cnt"]
        active = conn.execute("SELECT COUNT(*) AS cnt FROM items WHERE status IN ('Active', 'Match Found', 'Ready for Pickup')").fetchone()["cnt"]
        recovery_rate = round((returned / total) * 100) if total > 0 else 0
        return jsonify(
            {
                "total_reports": total,
                "lost_items": lost,
                "found_items": found,
                "returned_items": returned,
                "active_items": active,
                "recovery_rate": recovery_rate,
            }
        )
    finally:
        conn.close()


@app.route("/api/items", methods=["GET"])
def list_items():
    search_q = (request.args.get("q") or "").strip()
    report_type = (request.args.get("type") or "").strip().lower()
    category = (request.args.get("category") or "").strip()
    status_filter = (request.args.get("status") or "").strip()
    sort_dir = (request.args.get("sort") or "newest").strip().lower()
    limit_param = request.args.get("limit", type=int)

    clauses = []
    params = []

    # Note: Do NOT search location_zone publicly so attackers cannot probe hidden zones via ?q=
    if search_q:
        like = f"%{search_q}%"
        clauses.append("(title LIKE ? OR description LIKE ? OR location LIKE ? OR reference_code LIKE ? OR box_code LIKE ?)")
        params.extend([like, like, like, like, like])
    if report_type in ("lost", "found"):
        clauses.append("report_type = ?")
        params.append(report_type)
    if category and category in ALLOWED_CATEGORIES:
        clauses.append("category = ?")
        params.append(category)
    if status_filter in ("Active", "Match Found", "Ready for Pickup", "Returned", "Locked"):
        clauses.append("status = ?")
        params.append(status_filter)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    order_sql = "ORDER BY id ASC" if sort_dir == "oldest" else "ORDER BY id DESC"
    limit_sql = f"LIMIT {max(1, min(limit_param, 100))}" if limit_param else ""

    conn = get_db_connection()
    try:
        rows = conn.execute(
            f"SELECT * FROM items {where_sql} {order_sql} {limit_sql}",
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
        return jsonify({"item": serialize_public_item(row)})
    finally:
        conn.close()


@app.route("/api/items/<int:item_id>", methods=["DELETE"])
def delete_item(item_id):
    """Delete a mistakenly submitted item and clean up related events/images."""
    conn = get_db_connection()
    try:
        row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if not row:
            return jsonify({"error": "Item not found."}), 404

        conn.execute("UPDATE items SET matched_item_id = NULL WHERE matched_item_id = ?", (item_id,))
        conn.execute("DELETE FROM hardware_events WHERE item_id = ?", (item_id,))
        conn.execute("DELETE FROM items WHERE id = ?", (item_id,))

        for fname in parse_image_paths(row["image_paths"]):
            if not fname.startswith("sample/"):
                conn.execute("DELETE FROM uploaded_images WHERE filename = ?", (fname,))
                local_path = os.path.join(UPLOAD_FOLDER, fname)
                if os.path.isfile(local_path):
                    try:
                        os.remove(local_path)
                    except OSError:
                        pass

        conn.commit()
        return jsonify({"deleted": True, "id": item_id, "message": f"Deleted {row['reference_code']}."})
    finally:
        conn.close()


@app.route("/api/items/<int:item_id>/return", methods=["POST"])
def mark_item_returned(item_id):
    """Mark an item (and any matched pair) as Returned directly from the portal."""
    conn = get_db_connection()
    try:
        row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if not row:
            return jsonify({"error": "Item not found."}), 404
        if row["status"] == "Returned":
            return jsonify({"item": serialize_public_item(row), "message": "Already marked Returned."})

        now_iso = datetime.now().isoformat()
        conn.execute(
            "UPDATE items SET status = 'Returned', returned_at = ? WHERE id = ?",
            (now_iso, item_id),
        )
        if row["matched_item_id"]:
            conn.execute(
                "UPDATE items SET status = 'Returned', returned_at = ? WHERE id = ?",
                (now_iso, row["matched_item_id"]),
            )
        conn.commit()
        updated = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        return jsonify({"item": serialize_public_item(updated), "message": f"{row['reference_code']} marked Returned."})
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
    location_zone = resolve_zone_input(payload.get("location_zone") or "")
    roll_no = (payload.get("roll_no") or "").strip().upper()
    description = (payload.get("description") or "").strip()
    box_code = (payload.get("box_code") or "").strip().upper()

    if report_type not in ("lost", "found"):
        return jsonify({"error": "Please select Lost or Found."}), 400
    if len(title) < 2 or len(title) > 100:
        return jsonify({"error": "Item name must be 2-100 characters."}), 400
    if category not in ALLOWED_CATEGORIES:
        return jsonify({"error": "Please select a valid category."}), 400
    if not location_zone:
        return jsonify({"error": "Please select a valid Campus Zone (kept hidden for verification)."}), 400
    if report_type == "lost" and not re.match(r"^[A-Z0-9\-]{3,20}$", roll_no):
        return jsonify({"error": "Enter your Roll No. (3-20 characters) so Auto-Match can notify you."}), 400
    if len(description) < 5 or len(description) > 600:
        return jsonify({"error": "Please enter a brief description (5+ characters, avoid leaking the exact zone!)."}), 400

    public_location = "Online Report (Zone Hidden)"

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
                location, location_zone, description, box_code, roll_no, pickup_code,
                image_paths, status, is_sample, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Active', 0, ?)
            """,
            (
                ref_code, report_type, title, category, item_date,
                public_location, location_zone, description, box_code,
                roll_no if report_type == "lost" else "", pickup_code,
                json.dumps(saved_filenames), datetime.now().isoformat(),
            ),
        )
        created_row = conn.execute("SELECT * FROM items WHERE id = ?", (new_id,)).fetchone()
        matched_pair = try_auto_match(conn, created_row)
        conn.commit()

        final_row = conn.execute("SELECT * FROM items WHERE id = ?", (new_id,)).fetchone()
        resp = {
            "message": matched_pair["summary"] if matched_pair else "Report published! Hidden Campus Zone saved safely.",
            "matched": bool(matched_pair),
            "item": serialize_public_item(final_row),
        }
        if matched_pair and report_type == "lost":
            resp["pickup_code"] = matched_pair["pickup_code"]
            resp["matched_found_ref"] = matched_pair["found_ref"]
        return jsonify(resp), 201
    finally:
        conn.close()


@app.route("/api/items/<int:item_id>/claim", methods=["POST"])
def claim_item(item_id):
    """
    Hidden-Zone Anti-Cheat Claim:
    Claimant must enter Roll No., select the hidden Campus Zone where it was lost,
    and enter a brief detail.
    - Wrong Zone -> increments failed_attempts (Locked after 2 wrong guesses!)
    - Right Zone -> status becomes 'Ready for Pickup' and 4-digit Pickup Code is revealed!
    """
    payload = request.get_json(silent=True) or {}
    roll_no = (payload.get("roll_no") or "").strip().upper()
    claimed_zone = resolve_zone_input(payload.get("claimed_zone") or "")
    explanation = (payload.get("ownership_explanation") or "").strip()
    contact = (payload.get("claimant_contact") or "").strip()

    if not re.match(r"^[A-Z0-9\-]{3,20}$", roll_no):
        return jsonify({"error": "Please enter a valid Student Roll No. (3-20 chars)."}), 400
    if not claimed_zone:
        return jsonify({"error": "Please select the Campus Zone where you lost this item."}), 400
    if len(explanation) < 4:
        return jsonify({"error": "Please enter a brief identifying detail (at least 4 characters)."}), 400

    conn = get_db_connection()
    try:
        item = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if not item:
            return jsonify({"error": "Item not found."}), 404
        if item["report_type"] != "found":
            return jsonify({"error": "Claims can only be made on Found items."}), 400
        if item["status"] == "Locked" or int(item["failed_attempts"] or 0) >= MAX_CLAIM_ATTEMPTS:
            return jsonify(
                {
                    "error": "This item is LOCKED after 2 wrong zone guesses. Please verify ownership at the campus desk.",
                    "locked": True,
                }
            ), 429
        if item["status"] != "Active":
            return jsonify({"error": f"This item is already '{item['status']}'."}), 400

        # Check hidden Campus Zone
        if claimed_zone.lower() != (item["location_zone"] or "").lower():
            new_attempts = int(item["failed_attempts"] or 0) + 1
            if new_attempts >= MAX_CLAIM_ATTEMPTS:
                conn.execute(
                    "UPDATE items SET failed_attempts = ?, status = 'Locked' WHERE id = ?",
                    (new_attempts, item_id),
                )
                conn.commit()
                return jsonify(
                    {
                        "error": f"Wrong campus zone! Attempt {new_attempts} of {MAX_CLAIM_ATTEMPTS} — Roll No. {roll_no} logged. Item is now LOCKED.",
                        "locked": True,
                        "failed_attempts": new_attempts,
                    }
                ), 403

            conn.execute(
                "UPDATE items SET failed_attempts = ? WHERE id = ?",
                (new_attempts, item_id),
            )
            conn.commit()
            return jsonify(
                {
                    "error": f"Wrong campus zone! Attempt {new_attempts} of {MAX_CLAIM_ATTEMPTS} — Roll No. {roll_no} logged. 1 attempt remaining.",
                    "locked": False,
                    "failed_attempts": new_attempts,
                }
            ), 403

        # Hidden zone matched! Reveal 4-digit Pickup Code
        pickup_code = item["pickup_code"] or generate_pickup_code(conn)
        claim_ref = generate_reference_code(conn, "CLM", "claims", "claim_reference")

        conn.execute(
            """
            INSERT INTO claims (item_id, claim_reference, roll_no, claimed_zone, ownership_explanation, claimant_contact, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (item_id, claim_ref, roll_no, claimed_zone, explanation, contact, datetime.now().isoformat()),
        )
        conn.execute(
            "UPDATE items SET status = 'Ready for Pickup', pickup_code = ? WHERE id = ?",
            (pickup_code, item_id),
        )
        conn.commit()

        return jsonify(
            {
                "message": "Zone verified! Use your 4-digit Pickup Code at the CamFind Box.",
                "claim_reference": claim_ref,
                "pickup_code": pickup_code,
            }
        ), 201
    finally:
        conn.close()


if __name__ == "__main__":
    init_db()
    app.run(debug=True, host="127.0.0.1", port=5000)
