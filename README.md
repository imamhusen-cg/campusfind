# CamFind — Hidden-Zone Auto-Match + 2-Way Minimal Hardware Box

A zero-admin **Hardware + Software** college project connecting a minimal **Arduino Uno + I2C LCD + 4×4 Keypad + Breadboard** setup directly to a **Flask + SQLite/PostgreSQL** web portal.

## How the Minimal Hardware Works (No Buttons/LEDs/Resistors Needed)
- **Key `A` (Lost Man):** `A` → Item (`1–5`) → Hidden Campus Zone (`1–5`) → Roll Digits (`0–9`) → `#`.
- **Key `B` (Found Man):** `B` → Item (`1–5`) → Hidden Campus Zone (`1–5`) → `#` → drop item in box.
- **Auto-Match or Anti-Cheat Claim:**
  - If a Lost report and Found item share the same **Category + Hidden Campus Zone**, the portal automatically links them (`Match Found`) and unlocks a **4-digit Pickup Code** for that Roll No.
  - Otherwise, the owner opens **Browse & Claim**, enters their **Roll No.** and selects the **Hidden Campus Zone** (max **2 attempts** before locking) to get the 4-digit Pickup Code.
- **Key `C` (Pickup Verification):** Owner presses **`C`** → enters 4-digit Pickup Code → **`#`**. The LCD displays **`VALID! TAKE ITEM`** and the website marks the item **Returned**.

---

## How to Run in VS Code (Windows PowerShell)

### 1. Start the Website
```powershell
.\.venv\Scripts\Activate.ps1
python app.py
```
Open **http://127.0.0.1:5000** (and visual wiring guide at **http://127.0.0.1:5000/hardware-guide**).

### 2. Upload Sketch & Start 2-Way USB Bridge
```powershell
$sk = "$env:TEMP\camfind_box"; New-Item -ItemType Directory -Force -Path $sk | Out-Null
Copy-Item "hardware\camfind_box.ino" "$sk\camfind_box.ino" -Force
arduino-cli compile --fqbn arduino:avr:uno -u -p COM3 $sk
.\.venv\Scripts\Activate.ps1
python hardware/usb_bridge.py
```
