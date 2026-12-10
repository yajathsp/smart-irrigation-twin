#!/usr/bin/env python3
"""Log the ESP32's serial CSV lines to a file on the laptop.

Usage:
    pip install pyserial
    python logger.py --list-ports            # find the ESP32's port (COM3 on Windows, /dev/ttyUSB0 on Linux)
    python logger.py --port COM3             # log real data to data/log_YYYY-MM-DD.csv
    python logger.py --fake                  # make fake data, to test your dashboard and model without hardware

Digital-twin control (needs the repo's twin/ folder, run from the repo root):
    python dashboard/logger.py --port COM3 --twin            # twin only ADVISES: decisions are logged, nothing is sent
    python dashboard/logger.py --port COM3 --twin-control    # twin ACTS: it sends "pump N" to the ESP32
Decisions are saved to data/decisions_YYYY-MM-DD.csv. The ESP32 keeps its own safety limits.
Use the same thresholds as the sketch (--low/--high = LOW_PCT/HIGH_PCT).

Close the Arduino Serial Monitor before logging: only one program can use the port.
In --twin-control mode you do NOT type pump/auto commands yourself: the twin sends them.
Rows from the ESP32 look like:
    timestamp_ms,raw,moisture_pct,temp_c,humidity_pct,pump_on,pump_total_s
The logger adds the laptop's clock time as the first column and skips comment lines (# ...).
Fake data is for testing only. Never present it as real results.
"""
import argparse
import csv
import datetime as dt
import math
import os
import random
import sys
import time
from pathlib import Path

SER = None  # the open serial port, so decisions can be sent back to the ESP32

HEADER = ["laptop_time", "esp_ms", "raw", "moisture_pct", "temp_c",
          "humidity_pct", "pump_on", "pump_total_s"]


def list_ports():
    from serial.tools import list_ports as lp
    ports = list(lp.comports())
    if not ports:
        print("No serial ports found. Check the USB cable (it must carry data) and the driver.")
    for p in ports:
        print(p.device, "-", p.description)


def parse_line(line):
    """Return the 7 values as numbers, or None for comments and broken lines."""
    line = line.strip()
    if not line or line.startswith("#"):
        return None
    parts = line.split(",")
    if len(parts) != 7:
        return None
    try:
        return [int(parts[0]), int(parts[1]), float(parts[2]), float(parts[3]),
                float(parts[4]), int(parts[5]), float(parts[6])]
    except ValueError:
        return None


def serial_lines(port, baud):
    """Yield lines from the ESP32 and reconnect if the cable is unplugged."""
    import serial
    while True:
        try:
            with serial.Serial(port, baud, timeout=2) as ser:
                global SER
                SER = ser
                print(f"Connected to {port}")
                while True:
                    raw = ser.readline()
                    if raw:
                        yield raw.decode("utf-8", errors="ignore")
        except serial.SerialException as e:
            SER = None
            print(f"Serial problem: {e}. Retrying in 3 s (is the Serial Monitor still open?)")
            time.sleep(3)


def fake_lines(delay_s):
    """Fake soil data: it dries slowly and the 'pump' adds water when it gets too dry."""
    moisture, pump_total, ms, watering = 60.0, 0.0, 0, False
    last_burst = -100
    step = 0
    while True:
        step += 1
        ms += 10000
        temp = 27 + 3 * math.sin(step / 40.0) + random.uniform(-0.3, 0.3)
        hum = 55 - 8 * math.sin(step / 40.0) + random.uniform(-1, 1)
        moisture -= 0.05 * (1 + 0.04 * (temp - 25)) * max(moisture - 10, 0) / 10
        pump_on = 0
        if moisture < 35:
            watering = True
        if moisture >= 55:
            watering = False
        if watering and step - last_burst >= 6:
            last_burst = step
            moisture += 6.0
            pump_total += 5.0
            pump_on = 1
        measured = moisture + random.uniform(-0.4, 0.4)
        raw = int(3000 - measured * 17)
        time.sleep(delay_s)
        yield f"{ms},{raw},{measured:.1f},{temp:.1f},{hum:.1f},{pump_on},{pump_total:.1f}"


def send(text):
    """Send one command line to the ESP32. Returns True if it was written."""
    if SER is None:
        return False
    try:
        SER.write((text + "\n").encode())
        return True
    except Exception as e:  # port closed or unplugged
        print(f"Could not send '{text}': {e}")
        return False


DECISION_HEADER = ["time", "moisture", "predicted", "k", "floor", "watering",
                   "action", "seconds", "reason", "sent"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", help="serial port, for example COM3 or /dev/ttyUSB0")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--out", default="data", help="folder for the CSV files")
    ap.add_argument("--list-ports", action="store_true", help="show serial ports and exit")
    ap.add_argument("--fake", action="store_true", help="generate fake data instead of reading the ESP32")
    ap.add_argument("--fake-delay", type=float, default=0.2, help="seconds between fake rows")
    ap.add_argument("--twin", action="store_true", help="twin advises: log its decisions, send nothing")
    ap.add_argument("--twin-control", action="store_true", help="twin acts: send pump commands to the ESP32")
    ap.add_argument("--low", type=float, default=35.0, help="lower threshold (%%), same as LOW_PCT in the sketch")
    ap.add_argument("--high", type=float, default=55.0, help="upper threshold (%%), same as HIGH_PCT")
    ap.add_argument("--horizon", type=float, default=1.0, help="hours the twin looks ahead")
    ap.add_argument("--decide-every", type=int, default=60, help="seconds between twin decisions")
    ap.add_argument("--max-rows", type=int, default=0, help="stop after this many rows (0 = no limit)")
    args = ap.parse_args()

    if args.list_ports:
        list_ports()
        return
    if not args.fake and not args.port:
        ap.error("give --port (use --list-ports to find it) or use --fake")

    os.makedirs(args.out, exist_ok=True)
    path = os.path.join(args.out, f"log_{'fake_' if args.fake else ''}{dt.date.today()}.csv")
    new_file = not os.path.exists(path) or os.path.getsize(path) == 0
    source = fake_lines(args.fake_delay) if args.fake else serial_lines(args.port, args.baud)

    twin_on = args.twin or args.twin_control
    if args.twin_control and args.fake:
        ap.error("--twin-control needs the real ESP32 (--port); with --fake use --twin")
    ctl = dec_writer = dec_file = None
    if twin_on:
        root = Path(__file__).resolve().parent.parent
        sys.path.insert(0, str(root / "twin"))
        from controller import Params, TwinController  # noqa: E402
        from rig_data import load_rig_csv  # noqa: E402
        ctl = TwinController(Params(low=args.low, high=args.high, horizon_h=args.horizon))
        dec_path = os.path.join(args.out, f"decisions_{'fake_' if args.fake else ''}{dt.date.today()}.csv")
        dec_new = not os.path.exists(dec_path) or os.path.getsize(dec_path) == 0
        dec_file = open(dec_path, "a", newline="")
        dec_writer = csv.writer(dec_file)
        if dec_new:
            dec_writer.writerow(DECISION_HEADER)
        print("Twin mode:", "ACTING (sends pump commands)" if args.twin_control else "advice only")
    next_decide = time.time() + args.decide_every
    autooff_sent = False

    rows = 0
    with open(path, "a", newline="") as f:
        writer = csv.writer(f)
        if new_file:
            writer.writerow(HEADER)
        try:
            for line in source:
                values = parse_line(line)
                if values is None:
                    if line.strip().startswith("#"):
                        print(line.strip())
                    continue
                # a failed DHT22 read arrives as nan: store it as an empty cell
                cells = ["" if (isinstance(v, float) and math.isnan(v)) else v for v in values]
                writer.writerow([dt.datetime.now().isoformat(timespec="seconds")] + cells)
                f.flush()
                rows += 1
                print(f"{rows:5d}  moisture={values[2]:5.1f}%  temp={values[3]}  hum={values[4]}  pump={values[5]}")
                if twin_on and time.time() >= next_decide:
                    next_decide = time.time() + args.decide_every
                    try:
                        if args.twin_control and not autooff_sent:
                            autooff_sent = send("auto off")  # the twin is in charge, not the sketch's own rule
                        d = ctl.step(load_rig_csv(path), dt.datetime.now())
                        sent = 0
                        if d["action"] == "pump" and args.twin_control:
                            sent = int(send(f"pump {d['seconds']}"))
                            if not sent:  # not delivered: do not count it against the budget
                                ctl.sent.pop()
                        print(f"  TWIN: {d['action'].upper()} {d['seconds'] or ''} | forecast {d['predicted']} | {d['reason']}"
                              + ("" if d["action"] != "pump" else ("  (sent)" if sent else "  (advice only / not sent)")))
                        dec_writer.writerow([d[c] for c in DECISION_HEADER[:-1]] + [sent])
                        dec_file.flush()
                    except Exception as e:
                        print(f"  TWIN: could not decide this time ({e})")
                if args.max_rows and rows >= args.max_rows:
                    break
        except KeyboardInterrupt:
            pass
    if dec_file:
        dec_file.close()
    print(f"Saved {rows} rows to {path}")


if __name__ == "__main__":
    sys.exit(main())
