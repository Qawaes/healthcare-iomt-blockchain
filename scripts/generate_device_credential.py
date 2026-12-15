#!/usr/bin/env python3
"""Generate a random per-device token and show how to configure it.

The token is printed ONCE to your terminal. Put it in:
  1. the backend environment variable IOMT_DEVICE_CREDENTIALS (JSON), and
  2. the ESP32 (serial command `set token ...` or firmware/iomt_esp32/secrets.h).
Do not paste it into chat, commit it, or store it in shell history on shared
machines. Rotating = run this again, update both sides, restart the backend.

Usage: python3 scripts/generate_device_credential.py ESP32_001 ACTOR_ID
"""
import json
import secrets
import sys


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    device_id, actor_id = sys.argv[1], sys.argv[2]
    token = secrets.token_urlsafe(36)  # 48 chars, > 32 required
    entry = {device_id: {"token": token, "actor_id": actor_id}}
    print("Add/merge this into IOMT_DEVICE_CREDENTIALS (single-line JSON):")
    print(json.dumps(entry, separators=(",", ":")))
    print("\nOn the ESP32 (USB serial monitor, 115200 baud):")
    print(f"  set device {device_id}")
    print(f"  set actor {actor_id}")
    print(f"  set token {token}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
