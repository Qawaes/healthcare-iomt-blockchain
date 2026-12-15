# ESP32 hardware integration, live dashboard and failed-login alert

**Start with QUICKSTART.md.** Then section 0 below if something fails.

**Read section 0 first** if you saw 401/404 from the ESP32 or 503 at login.

Status legend: **[host-tested]** logic compiled and tested in a sandbox; **[unrun]** written but not yet executed (needs your venv / Arduino toolchain / hardware).

## 0. Troubleshooting what you reported

**ESP32 log: `POST /sensor-readings 401` and `GET /device-alerts/ESP32_001 404`.** The board is still running the *old* `lcd_test.ino`. It sends no device headers (so 401) and polls a route that never existed (so 404). Nothing in the backend is wrong. Flash the new sketch `firmware/iomt_esp32/iomt_esp32.ino` (section 5) and register the device (section 4).

**Dashboard: `/auth/login` 503 and cannot log in.** 503 here means authentication is not configured *in the shell that started uvicorn* (the backend has no `.env` loader). Check:
```bash
.venv/bin/python scripts/check_backend_env.py     # names only, never values
```
Fix by exporting the variables, or better: `cp backend.env.example backend.env; chmod 600 backend.env`, fill it (use your EXISTING TOTP key and key id; never generate a new one) and start with `./scripts/start_backend.sh`. If it is still 503, the uvicorn terminal prints the cause; send me that line (no secrets).

**Temperature 20.59 C.** That is the room/surface temperature the MLX90614 sees. The backend (and firmware) only accept 30-45 C, so room readings are rejected and nothing is stored. The default minimum is now 20 C (backend `TEMPERATURE_MIN_C`, firmware `TEMP_MIN_C`) so bring-up readings are stored; for real use raise it to about 30.

**`HTTP 503` on `/sensor-readings` and `/device/alerts` (every request).** The API answers 503 when `IOMT_DEVICE_CREDENTIALS` is missing or not valid JSON. The earlier `backend.env.example` had that JSON unquoted and `source` strips its quotes; the new launcher reads the file literally and `scripts/provision_iomt.py` writes the value correctly from `secrets.h`. Also note the database needs the patient and device rows, which provisioning creates.

## 1. What changed (summary)

| Area | Change |
|---|---|
| Backend `api/main.py` | `client_reading_id` idempotency (no duplicate row/block on retry); heart rate 30-220 BPM and temperature 30-45 C validation; `GET /sensor-readings/latest`; `GET /device/alerts` (device-auth); `GET /hardware-alerts` (audit); every security event is recorded in a hash-chained audit table (`/hardware-alerts`, `/hardware-alerts/verify`): wrong password, wrong TOTP code, login lockout, rejected device credentials (red LED + buzzer) and correct login (green LED); `/blockchain/status` now returns a real `chain_valid`; CORS origins extendable via `DASHBOARD_ORIGINS`; failures log exception class only |
| `api/hardware_alerts.py` (new) | Alert policy: cooldown, TTL, caps, bounded audit, never raises into auth |
| `api/dependencies.py` | `GET /device/alerts` added to device-credential routes |
| Models + 4 migrations | `sensor_readings.client_reading_id` (+unique index with device), table `hardware_alerts`, hash-chain columns. SQLite `sql0005hwalerts`, `sql0006alertchain`; production `d3a5b7c9e1f2`, `e5c7d9f1a3b4`. Additive, idempotent, downgrade refuses to drop data |
| Dashboard | `LiveVitals` panel (Dashboard + Sensor Monitoring), `useLatestReadings` polling hook, `utils/liveVitals.js`, Blockchain page shows real verification result |
| Firmware | New `firmware/iomt_esp32/` sketch (existing `lcd_test.ino` untouched) |
| Tests | `tests/test_api_hardware_integration.py`, `dashboard/tests/live-vitals.test.js`, `firmware/tests/` |
| Scripts | `generate_device_credential.py`, `simulate_esp32.py` |

Decisions taken (change if you disagree): rejections stay HTTP 200 + `status:"rejected"`; alert defaults LED 5 s, 2 beeps 250/180 ms, cooldown 10 s, TTL 30 s; HR 30-220, temp 30-45 C; delivery by authenticated polling every 2 s (max latency about 2 s).


### Events, LEDs and audit
| Event | ESP32 | Recorded |
|---|---|---|
| Wrong password (real or unknown user, same response) | red LED 5 s + 2 beeps | yes |
| Wrong TOTP code | red LED + beeps | yes (distinct kind) |
| Login lockout (rate limit hit) | red LED + beeps | yes |
| Device credentials rejected (bad/missing token, disabled device) | red LED + beeps | yes |
| Correct login (password + TOTP) | **green LED 3 s, no buzzer** | yes |
Every event is stored even when the alarm is suppressed by the 10 s cooldown ("Recorded only"). Each row's hash covers the previous row, so edits or deletions break `GET /hardware-alerts/verify`, shown on the Security Events page. Audit rows are limited to 60 per kind per minute as a flood guard. Honest limit: the hash chain is *tamper-evident*, not tamper-proof; someone with database write access can rewrite the whole chain. Back up regularly.

## 2. Backend setup and start

```bash
cd /home/ian/healthcare-recovery/working-copy
cp -r . ../working-copy-backup-$(date +%Y%m%d-%H%M)      # backup first (includes DB)
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
# apply migration (additive) to a COPY first if you prefer:
cp healthcare_iomt.db /tmp/db-copy.db && DATABASE_URL=sqlite:////tmp/db-copy.db .venv/bin/python -m alembic -c alembic.sqlite.ini upgrade head
# then the real one:
.venv/bin/python -m alembic -c alembic.sqlite.ini upgrade head
```
(The new revision is `sql0005hwalerts`; confirm the DB URL handling matches README line 130 first.)

Required environment (names only): `JWT_SECRET`, `TOTP_ENCRYPTION_KEY_ID`, `TOTP_ENCRYPTION_KEYS`, `IOMT_DEVICE_CREDENTIALS`, optional `DASHBOARD_ORIGINS` (e.g. `http://192.168.100.125:5173`), `HARDWARE_ALERTS_ENABLED`, `HARDWARE_ALERT_COOLDOWN_SECONDS`, `HARDWARE_ALERT_TTL_SECONDS`, `HARDWARE_ALERT_LED_MS`, `HARDWARE_ALERT_BEEPS`.

Start (LAN only, never port-forward):
```bash
./scripts/start_backend.sh        # reads backend.env (chmod 600), checks env, starts uvicorn
```
Restrict with the firewall: `sudo ufw allow from 192.168.100.0/24 to any port 8000`.

## 3. Dashboard
```bash
cd dashboard && npm install && npm test && npm run dev -- --host
```
Optional `VITE_LIVE_POLL_MS` (default 5000, minimum 2000).

## 4. Register and authorize the ESP32
```bash
python3 scripts/generate_device_credential.py ESP32_001 <ACTOR_ID>
```
1. Merge the printed JSON into `IOMT_DEVICE_CREDENTIALS`, restart the backend.
2. In the dashboard (ADMIN) or via `POST /devices` register `ESP32_001`; authorize it (`PATCH /devices/ESP32_001/authorization`). Patient and worker must exist and be authorized (use synthetic ones). `ACTOR_ID` must be that worker.
3. Revoke: set the device unauthorized, or remove it from `IOMT_DEVICE_CREDENTIALS`. Rotate: regenerate, update both sides.

## 5. Firmware (Arduino IDE 2.x or arduino-cli)
- Board package: **esp32 by Espressif, 3.x**; board "ESP32 Dev Module".
- Libraries: *Adafruit MLX90614 Library* (+ BusIO), *ArduinoJson 7.x*.
- Open `firmware/iomt_esp32/iomt_esp32.ino`. Either copy `secrets.example.h` to `secrets.h` and fill it, or flash with placeholders and provision over USB serial (115200 baud, newline):
```
set ssid <name>
set pass <password>
set backend http://192.168.100.125:8000
set device ESP32_001
set actor <ACTOR_ID>
set patient <PATIENT_ID>
set token <token from step 4>
reboot
```
Stored in NVS; values are never echoed or logged; `status` shows counters only. `secrets.h` is git-ignored. Plain HTTP is for a trusted private LAN only (token travels unencrypted); for anything else put the backend behind TLS and define `BACKEND_CA_CERT`.

Arduino CLI: `arduino-cli core install esp32:esp32 && arduino-cli lib install "Adafruit MLX90614 Library" "ArduinoJson" && arduino-cli compile --fqbn esp32:esp32:esp32 firmware/iomt_esp32 && arduino-cli upload -p /dev/ttyUSB0 --fqbn esp32:esp32:esp32 firmware/iomt_esp32`.

## 6. Wiring (UNVERIFIED against your physical parts: confirm before powering)

| Part | Pin | ESP32 | Notes |
|---|---|---|---|
| MLX90614 (GY-906) | VIN | 3.3V | use 3.3 V unless your board explicitly has a 5 V regulator |
| | GND | GND | |
| | SDA / SCL | GPIO21 / GPIO22 | pull-ups usually on the module |
| HW-827 | VCC | 3.3V | 3.3 V keeps the output within ADC range |
| | GND | GND | |
| | Signal (S) | GPIO34 | ADC1, input-only; **confirm it is an analog output** |
| Red LED | anode | GPIO26 via 220-330 ohm | cathode to GND |
| Green LED | anode | GPIO25 via 220-330 ohm | cathode to GND |
| Buzzer | signal | GPIO32 | active module with onboard driver and drawing under about 12 mA: direct. Otherwise NPN (2N2222/BC547), 1 kohm base resistor from GPIO32, buzzer between 5 V/3.3 V and collector, emitter to GND, 1N4148 across inductive buzzers |

Pins avoid boot-strapping pins (0, 2, 5, 12, 15) and ADC2. GPIO34-39 are input-only, so never use them for outputs. If your buzzer is **passive**, set `BUZZER_ACTIVE 0` in `config.h`.
Not implemented by design: RFID, SpO2.

## 7. Measurement notes and limits
- Temperature: MLX90614 **object (skin surface) temperature, deg C**, median of up to 5 samples within 5 s, at least 3 valid; out-of-range, NaN or sensor errors are discarded and re-initialisation is retried; nothing is sent without a valid temperature.
- Pulse: adaptive threshold and inter-beat-interval checks; BPM only after 4 consistent beats; cleared 3 s after the signal is lost; flat, GND or saturated inputs report no value. Sensitive to motion, pressure and light. **Not clinically validated.**
- Time: `recorded_at` is stamped by the server on receipt.

## 8. Security design
- Device auth: existing `X-Device-ID`/`X-Device-Token` (constant-time compare, token bound to actor, device and worker must be authorized). Worker JWTs cannot call device routes and vice versa (tested). No master key or `aes.key` on the device; the backend encrypts (AES-256-GCM per field, plaintext columns NULL).
- Retry safety: `client_reading_id` is unique per device; a retry returns the original `reading_id`/transaction and adds no block (tested). Race: unique-index violation is caught and resolved to the winner.
- Alert path: only after the server verified a failure. Rows hold kind and reason category only (no username, password, TOTP, IP). Unknown user and wrong password give identical response and alert (no enumeration). Cooldown with one suppression marker per window; TTL 30 s; id cursor; device ignores `age_ms` over 30 s; LED/buzzer have hard caps and a 12 s watchdog, so a lost message cannot leave the buzzer on.
- Known limits: polling over plain HTTP can be replayed or spoofed by a LAN attacker (mitigated by id/age checks, not eliminated; use TLS). A password-guessing botnet can trigger one alert per 10 s, the rate limiter still applies. Shared env-file credentials remain (per-device DB-hashed tokens are a future step). The ledger is an append-only application chain with hash and signature verification, not distributed consensus; it detects tampering, it does not prevent it.

## 9. Tests
```bash
PYTHONPATH=. .venv/bin/python -m unittest discover -s tests -v          # backend (incl. new hardware test)
PYTHONPATH=. .venv/bin/python -m unittest tests.test_api_hardware_integration -v
cd dashboard && npm test
./firmware/tests/run_tests.sh                                         # host logic tests, needs g++ only
```
First local run (yours): 51 passed, 3 failed: two table-count assertions that needed `hardware_alerts` added (fixed) and one real bug in my `/sensor-readings/latest` (a ciphertext-verification failure surfaced as HTTP 500 instead of `integrity_error`; fixed). Re-run to confirm.
Results in the authoring sandbox: dashboard 40/40 pass; firmware logic tests pass (simulated signals); backend tests **not run there** (no network to install FastAPI), so expect to fix small things on first run. `tests/test_database_migrations.py` and `tests/test_postgresql_migrations.py` had their pinned head revisions updated (PostgreSQL ones skip without a server).

## 10. End-to-end procedure (real hardware)
1. Start backend and dashboard; log in (password + TOTP).
2. Flash the ESP32; serial shows `Wi-Fi: connected`, `MLX90614: initialised`.
3. Within about 10 s the dashboard Live vitals shows temperature and, with a finger on the HW-827, BPM and "Live"; remove the finger: BPM disappears after about 3 s; unplug the ESP32: status goes Stale after 30 s.
4. DB check: `sensor_readings` has `encrypted_temperature`/`encrypted_heart_rate`, plaintext NULL; Blockchain page shows "Valid".
5. In a private window enter a wrong password: red LED about 5 s and two beeps within about 2 s; serial prints `SECURITY ALERT`. A correct login lights the green LED about 3 s. Repeat quickly: no second alert within 10 s. Wrong TOTP: alert too (kind `LOGIN_TOTP_FAILURE` in `/hardware-alerts`).
6. Correct login: no alert. Disconnect Wi-Fi mid-alert: outputs still turn off on time.
7. Without hardware use `scripts/simulate_esp32.py` (see its header).

## 11. Hardware-only items still to verify
HW-827 output type and levels; MLX90614 variant/voltage; buzzer type and current; pulse accuracy against a reference; Wi-Fi reconnect behaviour; alert latency; compile on your toolchain (the sketch was only syntax-checked against stubs).

## 12. Rollback / recovery
- Backup before upgrade (step 2). To revert code: restore the backup directory.
- Migration downgrade: `python -m alembic -c alembic.sqlite.ini downgrade sql0004auth2fa` (SQLite) / `c2f4a8d19e73` (production). It refuses if `hardware_alerts` has rows or idempotency keys exist; export those rows first if you must proceed.
- Never delete `aes.key`, `identity_keys/`, or `blockchain_data.json`; restore DB and `blockchain_data.json` together from the same backup so the chain and rows match.
