# Defense demonstration: attacking our own system

**One command runs every attack and prints DEFENDED / VULNERABLE for each:**
```bash
cd ~/healthcare-recovery/working-copy
.venv/bin/python scripts/run_attack_demo.py --delay 2      # live, one attack every 2 s
.venv/bin/python scripts/run_attack_demo.py --chain-only   # ledger attacks only
PYTHONPATH=. .venv/bin/python -m unittest tests.test_attack_simulations -v   # same attacks as a test
```
It uses a temporary database, random temporary keys and synthetic data. Your real data, keys and ESP32 are not touched.
A written report is saved in `reports/attack_report_<time>.md` (hand it to the panel).
**Run it once before the defense.** Each attack is a real attempt; anything marked VULNERABLE is a genuine finding to fix first.

## Attack catalogue (47 attacks; F04 now defended with real headers) and the defense that stops each

| ID | Attack on a healthcare IoMT system | Defense in this project |
|---|---|---|
| A01 | Password brute force | 10 attempts per 15 min per account and per address, lockout recorded, alarm |
| A02 | Username enumeration | Identical response for unknown user and wrong password |
| A03 | Credential stuffing (many usernames, one source) | Per-address throttling |
| A04 | SQL injection in login | Parameterised queries, strict schema, tables intact |
| A05 | Oversized / malformed login bodies | Length limits, schema validation, no stack traces |
| A06 | Treat a password-only session as logged in (2FA bypass) | Pre-auth token is useless as a session |
| A07 | Brute-force the 6-digit TOTP code | Per-challenge attempt limit, then locked |
| A08 | Replay a captured TOTP code / reuse a login challenge | Counter must strictly increase, challenges single-use |
| A09 | JWT with `alg: none` | Only HS256 accepted |
| A10 | JWT wrong key / tampered payload / expired / wrong audience | Signature, expiry, issuer and audience enforced |
| A11 | Use the token of a disabled account | Account state and role read from the database on every request |
| B01 | Call every endpoint anonymously (route sweep) | Global authentication dependency on every route |
| B02 | Same sweep with a garbage token | Rejected everywhere |
| B03 | Clinician reads patient data / audit logs | Role-based access control, 403 |
| B04 | Clinician registers devices, creates users, authorizes devices | Admin-only, 403 |
| B05 | Mix up device credentials and worker sessions | Strictly separate credential types |
| B06 | Rogue device: unknown id, wrong/stolen token, other device's token, disabled device | Per-device secret, constant-time compare, registration and authorization, alarm raised |
| B07 | A valid device impersonates another device or worker | Body ids must match the credential |
| C01 | Impossible or hostile measurements (HR 500, NaN, Infinity) | Range and finiteness validation |
| C02 | SQL / script / path injection in IDs | Treated as plain data, never reflected |
| C03 | Mass assignment (extra fields) | Unknown fields rejected |
| C04 | Malformed, wrong-type, oversized requests | No server errors, no leaks |
| D01 | Replay a reading 20 times | Idempotency key: one row, one block |
| D02 | Trigger the physical alarm from outside | Alarm channel is read-only and device-authenticated |
| D03 | Buzzer flooding | Cooldown; every event still audited |
| D04 | Stolen database dump | Measurements AES-256-GCM only, passwords scrypt, 2FA secrets encrypted |
| D05 | Insider flips ciphertext bits | AES-GCM authentication fails, value never shown |
| D06 | Insider swaps two patients' ciphertexts | Ciphertext bound to record metadata |
| D07 | Insider back-dates a reading or reassigns the patient | Timestamp and patient are authenticated metadata |
| D08 | Insider edits/deletes the security audit trail | Hash-chained audit, detected |
| D09 | Tamper the live ledger, ask the API if it is fine | Real verification (never a hard-coded OK) |
| D10 | Silently roll back the newest block | Chain cross-checked against database records |
| F01 | Malicious website calls the API (CORS) | Only the dashboard origin allowed |
| F02 | Verb tampering (DELETE/PUT/PATCH) | Not routed (405) |
| F03 | Information leakage in responses | No password hashes, secrets or stack traces |
| F04 | Clickjacking, MIME sniffing, caching of patient data | Security headers on every response (nosniff, frame-deny, CSP, no-store; HSTS over HTTPS) |
| F05 | Passive sniffing on the LAN | **INFO**: plain HTTP on the private LAN; HTTPS supported in firmware |
| L01 | Edit a record inside a block | Block hash mismatch |
| L02 | **Rewrite history with recomputed hashes** | Digital signatures still fail: attacker has no private key |
| L03 | Delete a block | Index/link mismatch |
| L04 | Re-order blocks | Detected |
| L05 | Inject a record signed with the attacker's key | Rejected |
| L06 | Record from an unregistered or revoked device | Rejected |
| L07 | Replay an already committed signed record | Duplicate transaction ids rejected |
| L08 | Commit a block without validator consensus | Refused |
| L09 | Edit the saved ledger file and restart | Refused at startup |
| L10 | Truncate the newest block | **INFO** at ledger level; closed by D10 |

## Suggested 10-minute demo order
1. Start the backend and the ESP32 (readings flow, dashboard shows live values).
2. Run `scripts/run_attack_demo.py --delay 2` and talk through the table above while it runs.
3. Show the live hardware: wrong password in the browser, so the red LED lights and the buzzer sounds for about 3 s; a correct login gives the green LED and a short beep.
4. Open **Security Events**: every failed attempt is listed, with the blockchain transaction id, and the audit chain shows "verified".
5. Open **Blockchain**: chain valid, ledger consistent with the database.
6. Optional live tamper: edit one row's ciphertext in the database, then refresh the dashboard to see "integrity error" instead of a value.

## What we state openly (credibility with the panel)
- Plain HTTP on the private LAN between ESP32 and backend; HTTPS is supported by the firmware with a pinned certificate.
- The ledger and audit trail are tamper-evident, not tamper-proof against an attacker who controls every file; external anchoring would close that.
- A single-node authority ledger, not a distributed network.
- Physical attacks on the ESP32 (flash dump) need flash encryption / secure boot.
- Pulse and temperature are non-clinical prototype values.
