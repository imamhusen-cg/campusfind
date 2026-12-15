# CampusFind — College Lost-and-Found Portal

**Tagline:** *"Lost something? Let's bring it back."*

CampusFind is a clean, responsive web portal prototype built for an engineering college community project. It is designed to complement the Social Welfare Dean's existing lost-and-found announcements with a centralized, searchable directory, privacy-aware reporting, and staff-verified ownership claims.

---

## Technology Stack

- **HTML5** (`templates/index.html`) — Semantic page structure
- **Tailwind CSS (via CDN)** — Utility-first styling and responsive layouts
- **Vanilla JavaScript** (`static/js/app.js`) — Client-side navigation, filtering, validation, and Fetch API calls
- **Python Flask** (`app.py`) — Backend routes, REST APIs, validation, and session authentication
- **SQLite** (`db.py` / `campusfind.db`) — Persistent relational storage

> **Tailwind CSS CDN Note:** For this quick academic prototype, Tailwind CSS is loaded from `https://cdn.tailwindcss.com`. **An internet connection is required** for Tailwind styling to load in the browser. For a production-ready deployment, replace the CDN script with a compiled, locally served Tailwind CSS build.

---

## Project Structure

```text
lost and found app/
├── app.py                  # Flask server, web route, and REST API endpoints
├── db.py                   # SQLite schema initialization and sample data seeding
├── requirements.txt        # Python dependencies (Flask, Werkzeug)
├── README.md               # Setup, run instructions, and feature scope
├── campusfind.db           # SQLite database (auto-created on first run)
├── templates/
│   └── index.html          # Main HTML5 portal interface
└── static/
    ├── css/
    │   └── styles.css      # Responsive CSS3 stylesheet
    └── js/
        └── app.js          # Vanilla JavaScript frontend logic
```

---

## Implemented Features vs. Future Work

### Implemented in This Prototype
- **Home Landing Page:** Hero section, quick "Report Lost Item" / "Report Found Item" actions, live SQLite summary cards (Total, Lost, Found, Returned), recently reported items, 4-step How It Works guide, and an Academic Evaluation & UN SDG 12 section.
- **Browse Items Page:** Responsive item cards with search (title, description, location, reference), filters (Lost/Found, Category, Status), and sorting (Newest/Oldest first). Initial seeded items are clearly marked as **Sample Record**.
- **Report an Item Form:** Client-side and server-side validation, privacy reminder, hidden private identifying notes, duplicate-submission prevention, and unique reference generation (`CF-YYYY-NNNN`).
- **Item Details & Claim Workflow:** Modal view showing public details only (never exposing hidden identifying notes). Allows submitting ownership claims on Found items with a pending-verification confirmation (`CLM-YYYY-NNNN`).
- **Admin Demo Dashboard:** Protected by server-side Flask session authentication and hashed passwords (`werkzeug.security`) in SQLite. Allows staff to approve/close reports, update statuses, and review claims side-by-side against hidden item notes.

### Planned / Future Work (Not Yet Implemented)
- **College SSO / Institutional Email Login:** Replacing the seeded demo staff credentials (`dean_staff`) with university Single Sign-On or role-based staff accounts.
- **Email / Push Notifications:** Automatically notifying students when a matching item is approved or a claim is verified.
- **Image Uploads:** Allowing optional photo attachments with moderation and automatic EXIF metadata stripping.
- **Automated Archiving:** Scheduling automatic closure of unclaimed reports after a semester.
- **Live Usability & Recovery Study:** Measuring search time, report completion time, and recovery outcomes with student volunteers.

---

## How to Run Locally (Windows, VS Code & PowerShell)

1. Open the project folder in **VS Code**, then open the integrated **PowerShell** terminal (`Ctrl + ~`).
2. Create and activate a Python virtual environment:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
   *(If PowerShell blocks script execution, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` first, then activate again.)*
3. Install dependencies:
   ```powershell
   pip install -r requirements.txt
   ```
4. Start the Flask application (this automatically initializes `campusfind.db` and seeds sample records):
   ```powershell
   python app.py
   ```
5. Open your browser and visit:
   ```text
   http://127.0.0.1:5000
   ```

### Demo Staff Credentials (for Admin Demo Tab)
- **Username:** `dean_staff`
- **Password:** `campusfind-demo`

*(Note: These are demonstration credentials for local academic presentation only.)*
