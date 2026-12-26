# CamFind — Zero-Admin 2-Way Hardware Drop Box + Web Portal

A simple, automatic **Hardware + Software** college project connecting an **Arduino Uno Drop Box** directly to a **Flask + SQLite/PostgreSQL** web portal—no manual admin work needed!

## How the 2-Way Flow Works
1. **Box → Website (Auto-Publish):** Finder presses **FOUND** + **1–5** (`1=Pen/Stationery`, `2=Electronics`, `3=Bottle`, `4=ID/Keys`, `5=Other`) + **#** on the Arduino Drop Box. The item publishes automatically to **Browse & Claim**.
2. **Claim Online:** The owner opens **Browse & Claim**, clicks the item, enters a short identifying detail, and immediately receives a **4-digit Pickup Code** (e.g. `4829`).
3. **Website → Box (Pickup Verification):** Owner enters `4829` on the box (**C** → `4829` → **#**). The Arduino verifies it over USB, lights the **Green LED** (`VALID! TAKE ITEM`), and automatically marks the item **Returned** on the website!

---

## How to Run in VS Code (Windows PowerShell)

### 1. Start the Website
```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```
Open **http://127.0.0.1:5000** in your browser.

### 2. Connect the Arduino Box (2-Way USB Bridge)
Upload `hardware/camfind_box.ino` to your Arduino Uno, keep it plugged in via USB, and run:
```powershell
.\.venv\Scripts\Activate.ps1
pip install -r hardware/requirements_hardware.txt
python hardware/usb_bridge.py
```
*(Or connect directly to your deployed Vercel site: `python hardware/usb_bridge.py --url https://campusfind-jade-nu.vercel.app`)*
