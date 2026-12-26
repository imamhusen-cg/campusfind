"""
usb_bridge.py - Connects the CamFind Arduino Drop Box to the CamFind Website over USB!

How it works:
1. Automatically finds the Arduino Uno COM port (or pass --port COM3).
2. Listens for lines printed by camfind_box.ino:
      SUBMITTED -> Type: FOUND | Code: 1055
3. Sends that signal straight to the CamFind server (/api/hardware/event)
   so a live notification banner pops up on the website immediately!

Usage (local website):
    python hardware/usb_bridge.py

Usage (live Vercel website):
    python hardware/usb_bridge.py --url https://campusfind-jade-nu.vercel.app
"""

import argparse
import json
import re
import time
import urllib.error
import urllib.request

try:
    import serial
    import serial.tools.list_ports
except ImportError:
    print("Missing pyserial. Install it with: pip install -r hardware/requirements_hardware.txt")
    raise SystemExit(1)

LINE_PATTERN = re.compile(r"Type:\s*(LOST|FOUND)\s*\|\s*Code:\s*([A-Za-z0-9\-]+)", re.IGNORECASE)


def find_arduino_port():
    ports = list(serial.tools.list_ports.comports())
    if not ports:
        return None
    for p in ports:
        desc = f"{p.description} {p.manufacturer or ''}".lower()
        if "arduino" in desc or "ch340" in desc or "usb" in desc:
            return p.device
    return ports[0].device


def send_event(base_url, report_type, box_code):
    endpoint = base_url.rstrip("/") + "/api/hardware/event"
    payload = json.dumps(
        {
            "report_type": report_type.lower(),
            "box_code": box_code.upper(),
            "source": "Arduino USB Box",
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            print(f"[SENT TO WEBSITE] {body.get('message')}")
    except urllib.error.URLError as exc:
        print(f"[ERROR] Could not reach {endpoint}: {exc}")


def main():
    parser = argparse.ArgumentParser(description="CamFind Arduino USB Bridge")
    parser.add_argument("--port", help="Serial COM port (e.g., COM3). Auto-detected if omitted.")
    parser.add_argument("--baud", type=int, default=9600, help="Baud rate (default: 9600)")
    parser.add_argument(
        "--url",
        default="http://127.0.0.1:5000",
        help="CamFind website URL (default: http://127.0.0.1:5000)",
    )
    args = parser.parse_args()

    port = args.port or find_arduino_port()
    if not port:
        print("No Arduino / USB serial port found. Plug in the Arduino USB cable and try again.")
        raise SystemExit(1)

    print(f"Connecting to CamFind Box on {port} ({args.baud} baud) -> {args.url}")
    with serial.Serial(port, args.baud, timeout=1) as ser:
        time.sleep(2)  # Wait for Arduino Uno reset after serial open
        print("Listening for Drop Box submissions... (Press Ctrl+C to stop)")
        while True:
            raw = ser.readline().decode("utf-8", errors="ignore").strip()
            if not raw:
                continue
            print(f"[ARDUINO] {raw}")
            match = LINE_PATTERN.search(raw)
            if match:
                send_event(args.url, match.group(1), match.group(2))


if __name__ == "__main__":
    main()
