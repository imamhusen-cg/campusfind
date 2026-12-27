# CamFind — Hidden-Zone Auto-Match + 2-Way Hardware Box

A zero-admin **Hardware + Software** college project connecting an **Arduino Uno Drop Box** directly to a **Flask + SQLite/PostgreSQL** web portal where **both Lost and Found students** can log items safely.

## How Hidden-Zone Auto-Match Works
1. **Lost Man (`Red LOST Button` or Website):** Selects Item (`1–5`), Hidden Campus Zone (`1–5`), and Roll No. (`3045`). The Campus Zone stays hidden from public listings.
2. **Found Man (`Green FOUND Button` or Website):** Selects Item (`1–5`), Hidden Campus Zone (`1–5`), and drops the item in the box.
3. **Auto-Match or Anti-Cheat Claim:**
   - If a Lost report and Found item share the same **Category + Hidden Campus Zone**, the portal automatically links them (`Match Found`) and unlocks a **4-digit Pickup Code** for that Roll No.
   - Otherwise, the owner opens **Browse & Claim**, enters their **Roll No.** and selects the **Hidden Campus Zone** (max **2 attempts** before locking) to get the 4-digit Pickup Code.
4. **2-Way Box Pickup (`C` Key):** Owner presses **C** → types the 4-digit Pickup Code → **#** on the Arduino box. The **Green LED** lights up (`VALID! TAKE ITEM`) and the website marks the item **Returned**.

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
*(Or point directly to your deployed Vercel site: `python hardware/usb_bridge.py --url https://campusfind-jade-nu.vercel.app`)*
