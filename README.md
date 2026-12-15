# CampusFind — College Lost-and-Found Portal

**Tagline:** *"Lost something? Let's bring it back."*

CampusFind is a responsive full-stack College Lost-and-Found Portal designed to complement the Social Welfare Dean's announcements with **photo uploads**, **rule-based Smart Matching**, **privacy-first claim verification**, an interactive **campus location map**, and **recovery analytics**.

---

## Technology Stack

- **HTML5** (`templates/index.html`)
- **Tailwind CSS (via CDN)** — utility-first styling and responsive layouts *(requires internet connection; use a compiled Tailwind build for production)*
- **Chart.js (via CDN)** — recovery analytics charts
- **Vanilla JavaScript** (`static/js/app.js`)
- **Python Flask** (`app.py`)
- **SQLite / PostgreSQL** (`db.py` + `pg8000`) — uses local SQLite (`campusfind.db`) automatically in VS Code, and PostgreSQL (`DATABASE_URL` / `POSTGRES_URL`) for persistent cloud deployment on Vercel.

---

## Persistent Storage & Vercel Deployment

- **Local Development:** Reports, claims, messages, community posts, and uploaded images (`uploaded_images` table + `uploads/` cache) are saved persistently in `campusfind.db`.
- **Vercel Serverless Deployment:** Vercel's local filesystem is read-only outside `/tmp`, and `/tmp` is ephemeral across cold starts and redeployments. For **true persistence on Vercel**, add a PostgreSQL database (for example, **Neon Postgres** from the Vercel Marketplace) and set:
  - `DATABASE_URL` = your PostgreSQL connection string (`postgresql://...`)
  - `CAMPUSFIND_SECRET_KEY` = a strong random secret string for Flask sessions
- When `DATABASE_URL` is set, CampusFind automatically initializes all PostgreSQL tables on startup and stores uploaded photos in the `uploaded_images` table so they remain accessible after page refreshes and redeployments.

---

## How Photo Uploads & Image Serving Work

1. **Frontend Validation & Preview:** In the Report an Item form, students can drag-and-drop or pick up to **3 images** (`JPG`, `JPEG`, `PNG`, `WebP`; max **5 MB** each). Previews, **Replace**, and **Remove** buttons are shown before submission.
2. **Server-Side Validation:** `POST /api/items` re-validates file count, extension, size (5 MB), and **magic header bytes** (JPEG/PNG/WebP signatures) so disguised or oversized files are rejected.
3. **Safe Storage:** Original filenames are never trusted. Each valid file is saved with a random UUID filename (`<32-hex>.<ext>`) inside the dedicated `uploads/` directory (or `/tmp/uploads` on Vercel), and the filename list is stored as JSON in SQLite (`items.image_paths`).
4. **Safe Serving:** `GET /uploads/<filename>` validates the filename against a strict UUID regex and serves the image using `send_from_directory(..., as_attachment=False)` with `X-Content-Type-Options: nosniff`. Missing images fall back gracefully to an inline SVG placeholder.

---

## Implemented Features vs. Simulated / Future Work

### Implemented (Flask + SQLite)
- **Photo Uploads:** Multi-image upload, previews, replace/remove, server-side validation, and safe image serving.
- **My Reports & Browse:** Search, type/category/campus-location/status filters, newest-first sorting, large image gallery modal, and a dedicated **My Reports** tab.
- **Smart Match Finder:** Explainable rule-based Python matching (`find_smart_matches` in `app.py`) comparing Lost reports against Found items using category, colour keywords, description overlap, campus location, and 7-day date proximity.
- **Privacy-First Claims & Inbox:** Collects identifying characteristics, optional supporting info, and private contact method; includes a 3-tab Inbox (**Messages**, **Notifications**, **My Claims**) with anonymous aliases and Demo Mode accounts (`student_a`, `student_b`).
- **CampusConnect (Anonymous Community):** Anonymous student discussions with stable pseudonyms (`BlueFalcon27`, `QuietPanda14`), category filters, threaded comments, PII guard, rate limiting, and admin moderation.
- **Recovery Analytics:** Live SQLite counts, Lost vs. Found doughnut chart, Category bar chart, and Average Recovery Time computed from valid `returned_at` timestamps.
- **Admin Demo Dashboard:** Protected by Flask session authentication (`dean_staff` / `campusfind-demo` hashed with `werkzeug.security`), showing photo thumbnails, status updates, and side-by-side claim verification.

### Simulated / Future Work
- **Sample Data & Demo Staff Account:** Initial 6 items and 1 claim are seeded as `Sample Record` entries; `dean_staff` is a local demo account rather than institutional SSO.
- **Optional AI Image Similarity:** Currently uses explainable rule-based matching; optional vision/AI matching is left as future work.
- **Notifications:** Email/SMS alerts to claimants are not yet connected.

---

## Exact PowerShell Commands to Run Locally (Windows + VS Code)

1. Open the project folder in **VS Code** and open the integrated **PowerShell** terminal (`Ctrl + ~`).
2. Create and activate the virtual environment (if not already created):
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
   *(If PowerShell blocks script activation, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` first, or use `.\.venv\Scripts\python.exe` directly.)*
3. Install dependencies:
   ```powershell
   pip install -r requirements.txt
   ```
4. Initialize/reset the database (optional; `app.py` also initializes automatically on startup):
   ```powershell
   python db.py
   ```
5. Start the Flask server:
   ```powershell
   python app.py
   ```
6. Open `http://127.0.0.1:5000` in your browser.

### Demo Staff Credentials (Admin Demo Tab)
- **Username:** `dean_staff`
- **Password:** `campusfind-demo`
