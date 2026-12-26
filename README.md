# CamFind — Hardware Drop Box + Lost & Found Portal

A simple, streamlined **Hardware + Software** college project connecting a physical **Arduino Uno Drop Box** directly to a **Flask + SQLite/PostgreSQL** web portal.

## 4 Simple Tabs
1. **Home:** Live Hardware Box banner, 4 summary counters, 3-step workflow, and Latest Items.
2. **Browse Items:** Search by item name, location, or Drop Box keypad code (`1042`), filter by Lost/Found & Category, and submit claims.
3. **Report Item:** Report Lost or Found items with optional photos and Drop Box code + instant Smart Match Finder.
4. **Admin:** 1-click Demo Staff login (`dean_staff` / `campusfind-demo`), Live Hardware Box Signals, Item Queue, and Claims Review.

---

## How to Run in VS Code (Windows PowerShell)

### 1. Start the Website
```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```
Open **http://127.0.0.1:5000** in your browser.

### 2. Connect the Arduino Hardware Box (Optional Live USB Link)
Upload `hardware/camfind_box.ino` to your Arduino Uno, keep the USB cable plugged into your laptop, and in a second PowerShell terminal run:
```powershell
.\.venv\Scripts\Activate.ps1
pip install -r hardware/requirements_hardware.txt
python hardware/usb_bridge.py
```
*(To push live hardware signals to your deployed Vercel site instead of localhost, run: `python hardware/usb_bridge.py --url https://campusfind-jade-nu.vercel.app`)*
