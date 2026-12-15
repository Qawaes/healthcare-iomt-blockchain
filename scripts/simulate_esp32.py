#!/usr/bin/env python3
"""SIMULATED ESP32 client for testing the backend without hardware.

Sends synthetic readings (with an idempotency key, retried once on purpose to
prove no duplicates) and polls /device/alerts. Standard library only.
This is a simulation: it proves the backend path, not the physical device.

Environment (nothing is hard-coded or printed):
  IOMT_BACKEND   default http://127.0.0.1:8000
  IOMT_DEVICE_ID, IOMT_DEVICE_TOKEN, IOMT_PATIENT_ID, IOMT_ACTOR_ID
Usage: python3 scripts/simulate_esp32.py [--alerts-only] [--loops N]
"""
import argparse
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.request

BASE = os.environ.get("IOMT_BACKEND", "http://127.0.0.1:8000").rstrip("/")


def need(name):
    value = os.environ.get(name)
    if not value:
        sys.exit(f"Missing environment variable {name}")
    return value


def call(method, path, headers, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(BASE + path, data=data, method=method)
    for k, v in headers.items():
        req.add_header(k, v)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read() or b"null")
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except (urllib.error.URLError, TimeoutError) as exc:
        return 0, str(type(exc).__name__)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--alerts-only", action="store_true")
    parser.add_argument("--loops", type=int, default=3)
    args = parser.parse_args()

    device = need("IOMT_DEVICE_ID")
    headers = {"X-Device-ID": device, "X-Device-Token": need("IOMT_DEVICE_TOKEN")}
    patient, actor = need("IOMT_PATIENT_ID"), need("IOMT_ACTOR_ID")
    last_alert = 0

    for i in range(args.loops):
        if not args.alerts_only:
            rid = f"sim-{secrets.token_hex(6)}"
            payload = {
                "patient_id": patient, "device_id": device, "actor_id": actor,
                "temperature": round(36.4 + 0.1 * (i % 5), 2),
                "heart_rate": 68 + i, "client_reading_id": rid,
            }
            status, body = call("POST", "/sensor-readings", headers, payload)
            print(f"POST reading -> HTTP {status} status={body and body.get('status')}")
            status2, body2 = call("POST", "/sensor-readings", headers, payload)  # simulated retry
            dup = body2 and body2.get("duplicate")
            print(f"retry same id -> HTTP {status2} duplicate={dup}")
        status, body = call("GET", f"/device/alerts?after_id={last_alert}", headers)
        if status == 200:
            for alert in body["alerts"]:
                print(f"ALERT id={alert['id']} kind={alert['kind']} led_ms={alert['led_ms']} "
                      f"buzzer={alert['buzzer']} age_ms={alert['age_ms']}")
            last_alert = max(last_alert, body["latest_id"])
        else:
            print(f"alert poll -> HTTP {status}")
        time.sleep(2)


if __name__ == "__main__":
    main()
