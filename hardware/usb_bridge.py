"""
usb_bridge.py - 2-Way USB Bridge between Arduino CamFind Box and CamFind Website.

1. Checks GET /api/health on startup so you immediately know the portal is reachable.
2. DROP|FOUND|<item>|<zone>        -> Calls POST /api/hardware/drop
   Replies "MATCH|Owner Notified\n" or "OK|<ref_code>\n"
3. DROP|LOST|<item>|<zone>|<roll>  -> Calls POST /api/hardware/drop
   Replies "MATCH|Code:<pickup_code>\n" or "OK|<ref_code>\n"
4. VERIFY|<pickup_code>            -> Calls POST /api/hardware/verify-pickup
   Replies "OK|<title>\n" or "FAIL\n" back to Arduino!
"""

import argparse
import json
import time
import urllib.error
import urllib.request

try:
    import serial
    import serial.tools.list_ports
except ImportError:
    print("Missing pyserial. Run: pip install -r hardware/requirements_hardware.txt")
    raise SystemExit(1)


def find_arduino_port():
    ports = list(serial.tools.list_ports.comports())
    if not ports:
        return None
    for p in ports:
        desc = f"{p.description} {p.manufacturer or ''}".lower()
        if "arduino" in desc or "ch340" in desc or "usb" in desc:
            return p.device
    return ports[0].device


def check_portal_health(base_url):
    url = f"{base_url.rstrip('/')}/api/health"
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            print(f"[OK] Portal reachable at {base_url} (db: {data.get('database')}, items: {data.get('items_count', '?')})")
            return True
    except Exception as exc:
        print(f"[WARN] Could not reach portal at {url}: {exc}")
        print("       Make sure 'python app.py' is running (or pass --url https://campusfind-jade-nu.vercel.app).")
        return False


def post_json(url, payload):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=6) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        body = err.read().decode("utf-8", errors="ignore")
        try:
            return err.code, json.loads(body)
        except ValueError:
            return err.code, {"error": body}
    except urllib.error.URLError as exc:
        return 0, {"error": str(exc)}


def process_serial_line(line, base_url):
    """Parse DROP|... or VERIFY|... lines from Arduino and return serial reply."""
    base = base_url.rstrip("/")
    if line.startswith("DROP|"):
        parts = [p.strip() for p in line.split("|")]
        if len(parts) >= 3:
            report_type = parts[1].lower()
            preset_code = parts[2].upper()
            zone_code = parts[3] if len(parts) >= 4 and parts[3] else "1"
            roll_no = parts[4].upper() if len(parts) >= 5 else ""

            status, body = post_json(
                f"{base}/api/hardware/drop",
                {
                    "report_type": report_type,
                    "preset_code": preset_code,
                    "zone_code": zone_code,
                    "roll_no": roll_no,
                },
            )
            print(f"[BOX SYNC ({status})] {body.get('message') or body.get('error')}")
            if status in (200, 201):
                if body.get("matched"):
                    if body.get("pickup_code"):
                        return f"MATCH|Code:{body['pickup_code']}\n"
                    return "MATCH|Owner Notified\n"
                ref = (body.get("item") or {}).get("reference_code", "PUBLISHED")
                return f"OK|{ref}\n"
        return "FAIL\n"

    if line.startswith("VERIFY|"):
        pickup_code = line.split("|", 1)[1].strip()
        status, body = post_json(
            f"{base}/api/hardware/verify-pickup",
            {"pickup_code": pickup_code},
        )
        if status == 200 and body.get("valid"):
            title = body.get("title", "Item")
            print(f"[PICKUP VALID] {body.get('message')}")
            return f"OK|{title}\n"
        print(f"[PICKUP INVALID] Code {pickup_code}: {body.get('error')}")
        return "FAIL\n"

    return None


def main():
    parser = argparse.ArgumentParser(description="CamFind 2-Way Arduino USB Bridge")
    parser.add_argument("--port", help="COM port (e.g. COM3). Auto-detected if omitted.")
    parser.add_argument("--baud", type=int, default=9600)
    parser.add_argument("--url", default="http://127.0.0.1:5000", help="CamFind website URL")
    args = parser.parse_args()

    check_portal_health(args.url)
    print("Waiting for Arduino USB connection (auto-reconnect enabled)...")

    while True:
        port = args.port or find_arduino_port()
        if not port:
            time.sleep(2)
            continue

        try:
            with serial.Serial(port, args.baud, timeout=1) as ser:
                time.sleep(2)
                print(f"2-Way CamFind Bridge connected on {port} -> {args.url}")
                print("Ready! Waiting for DROP (FOUND/LOST) or VERIFY signals from the box...")
                while True:
                    raw = ser.readline().decode("utf-8", errors="ignore").strip()
                    if not raw:
                        continue
                    print(f"[ARDUINO] {raw}")
                    reply = process_serial_line(raw, args.url)
                    if reply:
                        ser.write(reply.encode("utf-8"))
        except (serial.SerialException, OSError) as exc:
            print(f"[WARN] Serial connection lost ({exc}). Retrying in 2s...")
            time.sleep(2)


if __name__ == "__main__":
    main()
