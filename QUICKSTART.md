# Quick start: make the ESP32, backend and dashboard talk

Run everything from the backend project folder (the one containing `api/`).

## 1. Apply the zip (backup first)
```bash
cd ~/healthcare-recovery
cp -r working-copy working-copy-backup-$(date +%Y%m%d-%H%M)
unzip -o ~/Downloads/iomt-final.zip -d /tmp/iomt
rsync -av /tmp/iomt/iomt-final/project/   working-copy/
rsync -av /tmp/iomt/iomt-final/dashboard/ <your dashboard folder>/
```
The zip never contains or overwrites your `secrets.h`, `.secrets/`, keys or database.

## 2. Firmware settings (one place)
`firmware/iomt_esp32/secrets.h` must hold: `WIFI_SSID`, `WIFI_PASSWORD`,
`BACKEND_BASE_URL` (`http://<your Ubuntu Wi-Fi IP>:8000`), `DEVICE_ID`,
`DEVICE_TOKEN` (32+ chars), `PATIENT_ID`, `ACTOR_ID` (an existing worker, e.g. HCW001).

## 3. Make the backend match the device (ONE command)
```bash
cd ~/healthcare-recovery/working-copy
.venv/bin/python scripts/provision_iomt.py
```
It backs up the database, creates the patient, registers and authorizes the device,
and writes `IOMT_DEVICE_CREDENTIALS` into `.secrets/backend.env` from your `secrets.h`.
If it says JWT/TOTP variables are missing, add them to `.secrets/backend.env`
(see `backend.env.example`; use your existing TOTP key).

## 4. Start the backend
(Plain `uvicorn api.main:app --host 0.0.0.0 --port 8000` now also works **when run from this folder**: it reads `.secrets/backend.env` itself and prints the names it loaded. Variables you export in the shell win over the file.)
```bash
./scripts/start_backend.sh
```
It prints which settings were loaded and refuses to start if one is wrong, instead of
answering 503 later. Quick self-check any time: `.venv/bin/python scripts/check_backend_env.py`.

## 5. Flash `firmware/iomt_esp32/iomt_esp32.ino` (not lcd_test.ino) and open Serial Monitor at 115200
Good output: `Wi-Fi: connected`, then `sent=1` (or higher) in the status line,
and in the backend log `POST /sensor-readings ... 200`.
If a line says `HTTP 503` or `HTTP 401` the serial monitor now prints the backend's reason.

## 5b. If the Serial Monitor says `HTTP -1` (cannot connect) or nothing is sent
`HTTP -1` means the ESP32 cannot even open a connection: the backend is not running, `BACKEND_BASE_URL`
points to the wrong IP (your PC's Wi-Fi address can change), or the firewall blocks port 8000.
The sketch now prints a `Backend probe` line saying which. On the PC:
```bash
hostname -I                       # your PC IP: must equal the host in BACKEND_BASE_URL
ss -ltn | grep 8000               # must show 0.0.0.0:8000 (not 127.0.0.1)
sudo ufw allow from 192.168.100.0/24 to any port 8000 proto tcp
python3 scripts/diagnose_pipeline.py   # acts like the ESP32 and shows each step + database counts
```
From a phone on the same Wi-Fi, `http://<PC IP>:8000/health` must show `{"status":"ok"}`.
Type `net` in the Serial Monitor to repeat the probe. The Serial Monitor shows `Firmware build: r6-2026-11-26` at boot; if it does not, you flashed an older sketch.

## 6. Dashboard
```bash
cd <your dashboard folder> && npm install && npm run dev -- --host
```
Log in, open **Sensor Monitoring**: Live vitals shows temperature (20-45 C accepted) and BPM.
If you open the dashboard by the LAN IP, add `DASHBOARD_ORIGINS=http://<that IP>:5173` to the env file.

## 6b. What is recorded now
Every failed password, failed authentication code, login lockout, rejected device credential and
successful login becomes a row on the **Security Events** page, and (unless suppressed by the 10 s
alarm cooldown) a `SECURITY_INCIDENT` transaction on the blockchain signed by node SECURITY001.
Every sensor reading becomes a `SENSOR_READING` transaction. Check with `scripts/diagnose_pipeline.py`.

## 6c. Alarm patterns
Correct login: green LED 3 s + one short beep. Any failure (wrong password, wrong code, lockout, rejected device): red LED 5 s + one prolonged 3 s buzz.

## 6d. Defense demonstration
`.venv/bin/python scripts/run_attack_demo.py --delay 2` runs 47 attacks against the project and writes a report. See docs/DEFENSE_DEMO.md.

## 7. Pulse tuning
First type `pulse` in the Serial Monitor, rest a fingertip on the FRONT (round LED side) of the HW-827 and keep still for 10 s. It prints peak-to-peak, rail %, peak count and a VERDICT (wiring, flat, noisy, weak or usable).
Type `plot` in the Serial Monitor (Serial Plotter) to see the raw HW-827 signal for 10 s.
A clean pulse looks like regular peaks. Rest a finger lightly (no hard pressing), keep still, shade from bright light.
Temperature is sent even when no pulse is valid.

## Limits now (change with env vars on the backend)
Temperature 20-45 C (`TEMPERATURE_MIN_C`/`MAX`), pulse 25-250 BPM (`HEART_RATE_MIN_BPM`/`MAX`).
