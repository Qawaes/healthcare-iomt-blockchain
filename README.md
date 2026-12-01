# Healthcare IoMT Blockchain Recovery Prototype

This workspace contains a recovered and reconstructed local research prototype for healthcare IoMT security monitoring. It is not a certified medical system or a fully decentralized blockchain network.

## Architecture

- FastAPI and SQLAlchemy backend in `api/`, `models/`, `config/`, and `blockchain/`
- SQLite local development database, with PostgreSQL selectable through `DATABASE_URL`
- AES-256-GCM encryption for new sensor temperature and heart-rate values in independent authenticated database envelopes; legacy plaintext columns remain for compatibility until an explicit backfill is reviewed and completed
- Local blockchain-style transaction ledger and signature/chain verification
- React/Vite dashboard in `dashboard/`
- Partial ESP32 sensor/network sketch in `firmware/lcd_test.ino` (not hardware-validated); the supplied target configuration is MLX90614 temperature, HW-827 heart rate, RC522 RFID, and ESP32, while the current sketch does not implement RFID

## Python setup

```bash
cd /home/ian/healthcare-recovery/working-copy
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Set `JWT_SECRET` before authentication operations:

```bash
export JWT_SECRET='replace-with-a-random-secret-at-least-32-bytes'
export DATABASE_URL='sqlite:///./healthcare_iomt.db'
```

Do not use the example secret in a shared environment.

## Backend startup

```bash
cd /home/ian/healthcare-recovery/working-copy
PYTHONPATH=. .venv/bin/uvicorn api.main:app --reload --host 127.0.0.1 --port 8000
```

Opening `http://127.0.0.1:8000/docs` displays the OpenAPI interface. The API does not silently create demo records or migrate existing databases.

## Dashboard setup

```bash
cd /home/ian/healthcare-recovery/working-copy/dashboard
npm install
npm run dev
```

The dashboard uses `VITE_API_URL`, defaulting to `http://127.0.0.1:8000`. It requests backend data and has loading, empty, and error states. Reported backend health is distinguished from actual hardware connectivity. Browser-to-API UI behavior has not been validated end to end.

## Tests

```bash
cd /home/ian/healthcare-recovery/working-copy
PYTHONPATH=. .venv/bin/python -m unittest discover -s tests -v
PYTHONPATH=. .venv/bin/python tests/test_encryption.py
cd dashboard && npm run build
```

Focused authentication and migration tests:

```bash
PYTHONPATH=. .venv/bin/python -m unittest \
  tests.test_api_authentication \
  tests.test_api_totp_authentication \
  tests.test_sensor_data_migration \
  tests.test_database_migrations \
  tests.test_totp_provisioning -v
```

## Database

SQLite is the safe default and no migration or database reset runs automatically. Existing databases should be reviewed before applying Alembic migrations. PostgreSQL can be selected through `DATABASE_URL`; a PostgreSQL DBAPI driver is not declared in `requirements.txt`. A fresh environment installed only from the documented requirements cannot run the PostgreSQL integration test. No production database was accessed or modified during recovery.

### Sensor measurement encryption

New sensor readings encrypt temperature and (when present) heart rate
independently into `encrypted_temperature` and `encrypted_heart_rate`. The
plaintext measurement columns are written as `NULL`; unsupported request
fields such as SpO₂ are rejected. Authorized API reads decrypt these fields.
Historical combined envelopes, older AES-GCM ciphertext, and plaintext-only
rows remain readable during the compatibility period. The historical `spo2`
column and migration history are retained; removing them requires a separate
reviewed schema migration.

`scripts/migrate_sensor_measurements.py` is an explicit SQLite-only backfill.
It requires an existing absolute database path, an existing absolute key-file
path, and `--confirm`; it does not create database files, generate keys, or
modify blockchain records. It verifies existing encrypted values, compares
them with plaintext where both exist, encrypts missing per-field values,
verifies new envelopes, and clears plaintext only within one transaction.
Conflicting or unauthentic data aborts and rolls back. Rows needing new
ciphertext must have valid patient/device/actor/timestamp/transaction metadata.

Before any authorized backfill, make and verify a database backup, confirm
the exact SQLite URL, and rehearse against a disposable copy. Example backup
command (replace both paths with reviewed absolute paths):

```bash
sqlite3 /absolute/path/to/source.sqlite \
  ".backup '/absolute/path/to/source.before-sensor-encryption.sqlite'"
```

Example command for a **disposable SQLite copy only** (never use the active or
production database as a test):

```bash
cd /home/ian/healthcare-recovery/working-copy
PYTHONPATH=. .venv/bin/python scripts/migrate_sensor_measurements.py \
  --database-url sqlite:////absolute/path/to/disposable-copy.sqlite \
  --key-file /absolute/path/to/existing-aes.key \
  --confirm
```

The command does not print patient identifiers, measurements, ciphertext, or
key material. No backfill is run automatically by startup or tests.

### SQLite migrations

The recovered production migration files are preserved as-is. SQLite development and tests use a separate migration history with distinct revision IDs. The SQLite TOTP revision is `sql0004auth2fa`; the production TOTP revision is `c2f4a8d19e73`. Neither new revision has been applied to an existing database.

```bash
cd /home/ian/healthcare-recovery/working-copy
PYTHONPATH=. .venv/bin/python -m unittest tests.test_database_migrations -v
```

For a manual migration, set `SQLITE_DATABASE_URL` to a **new, disposable or intentionally selected local SQLite file** before running the SQLite Alembic configuration:

```bash
SQLITE_DATABASE_URL=sqlite:////tmp/healthcare-iomt-new.sqlite \
  .venv/bin/python -m alembic -c alembic.sqlite.ini upgrade head
```

Do not reuse an existing database path without first reviewing its schema and migration stamp. A SQLite database stamped using the original production migration IDs is not automatically converted to the separate SQLite history.

The production PostgreSQL migration history remains under `migrations/`. The chain through `c2f4a8d19e73`, including the TOTP revision, has been validated against an isolated, temporary PostgreSQL 16 cluster; this does not certify production readiness or validate any existing database. The opt-in test requires PostgreSQL server tools and an importable `psycopg2` driver. The following adapter path is specific to the current Ubuntu host; a fresh virtual environment does not contain that driver:

```bash
cd /home/ian/healthcare-recovery/working-copy
RUN_POSTGRESQL_MIGRATION_TESTS=1 \
  PYTHONPATH=/usr/lib/python3/dist-packages:. \
  .venv/bin/python -m unittest tests.test_postgresql_migrations -v
```

The test provisions a private local cluster with peer authentication, disables TCP listening, creates only uniquely named test databases, and removes its temporary cluster when finished. It skips unless explicitly enabled. Never run migrations against an existing or production database as a test. See [POSTGRESQL_MIGRATION_VALIDATION.md](./POSTGRESQL_MIGRATION_VALIDATION.md) for the recorded evidence and limitations.

## Authentication

Human login is a two-step process. `POST /auth/login` verifies a worker's password and returns a three-minute, purpose-scoped pre-authentication challenge; it does not return an API access token. `POST /auth/totp/verify` accepts that challenge plus a six-digit TOTP code and returns a 15-minute bearer access token. Pre-authentication tokens are rejected by normal API routes. Challenges expire, are one-time, have five code attempts, and login/TOTP/enrollment attempts are rate-limited in shared database state.

Configure these values through a protected environment or secret manager:

- `JWT_SECRET`: random value containing at least 32 bytes.
- `TOTP_ENCRYPTION_KEY_ID`: active key identifier.
- `TOTP_ENCRYPTION_KEYS`: JSON object mapping key identifiers to base64-encoded, 32-byte AES keys. Keep prior key IDs available while envelopes encrypted by those keys remain in the database; never replace or discard an old key without re-encrypting all affected TOTP envelopes.

Generate a key only in a trusted environment and store it directly in the secret manager (do not commit it or paste it into reports):

```bash
python3 -c 'import base64,secrets; print(base64.b64encode(secrets.token_bytes(32)).decode())'
```

TOTP secrets are encrypted using AES-256-GCM with a fresh 96-bit nonce and worker-specific associated data. There is no default key and missing or corrupt key material fails closed. Legacy `totp_secret_encrypted` values are intentionally not interpreted because their format is unverified. A worker marked TOTP-enabled without a new-format envelope cannot log in until an administrator safely reprovisions enrollment.

First-factor enrollment requires a trusted operator. The provisioning utility requires an explicitly set `DATABASE_URL`, `--confirm`, and a new protected output path; it does not migrate the database:

```bash
DATABASE_URL='sqlite:////absolute/path/to/already-migrated-local.sqlite' \
  PYTHONPATH=. .venv/bin/python scripts/provision_totp_enrollment.py \
  --actor-id WORKER_ACTOR_ID \
  --output /secure/path/worker-totp-uri.txt \
  --confirm
```

The resulting file contains a sensitive provisioning URI and is created with mode `0600`; transfer it securely and remove it after enrollment. A currently authenticated worker can start self-enrollment at `POST /auth/totp/enrollment`; an `ADMIN` can start another worker's enrollment at `POST /auth/admin/workers/{actor_id}/totp/enrollment`. Both return a provisioning URI and enrollment challenge; the new factor becomes active only after successful challenge verification. The API does not provide a recovery-code bypass.

All application API routes require an authorized worker access token except password/TOTP challenge endpoints and device-authenticated sensor/event ingestion. Patient creation is limited to `ADMIN`, `CLINICIAN`, or `HOSPITAL`; worker/device administration and other-worker TOTP enrollment are limited to `ADMIN`. OpenAPI documentation routes remain public.

Existing worker passwords can be set interactively with `scripts/set_worker_password.py <actor_id>`. An initial administrator must be provisioned out-of-band in a trusted database setup; the API does not provide public account bootstrap or registration.

Sensor-reading and security-event ingestion use device credentials instead of worker JWTs. Configure `IOMT_DEVICE_CREDENTIALS` as a JSON mapping from device ID to a per-device token (at least 32 bytes) and its assigned worker actor ID. Keep this value secret and provision it through a secret manager or protected runtime environment; never commit it. The device and assigned worker must both exist and be enabled in the database, and the request body device/actor IDs must match the configured identity. Admin-created devices are disabled until explicitly enabled. The ESP32 firmware has not been updated to send these credentials, and the dashboard has no login/token flow yet, so those clients cannot currently use the protected API.

The TOTP additions have isolated SQLite migration and API regression coverage. PostgreSQL behavior for the new TOTP revision remains unverified until the opt-in PostgreSQL test is rerun. These controls do not make the prototype production-ready: the API server does not enforce TLS, sensor values are still stored in plaintext columns and returned to authorized clients, device credentials have no built-in rotation/revocation store, and rate-limit bucket state has no operator-facing monitoring/reset API. Do not expose it to untrusted networks or use real patient data.

## API endpoints

Main read routes include `/patients`, `/patients/{patient_id}`, `/healthcare-workers`, `/devices`, `/sensor-readings`, `/security-events`, `/dashboard/summary`, `/ids/stats`, `/blockchain/status`, `/blockchain/transactions`, `/system/health`, `/system/logs`, `/security-activity`, and `/notifications`.

The system also has create and verification routes for patients, workers, devices, readings, security events, and blockchain verification.

## Firmware

`firmware/lcd_test.ino` is not LCD-only: it contains an MLX90614 and analog heart-rate sketch, Wi-Fi, sensor POSTs, and alert polling. The source declares pin values, but wiring and physical behavior have not been verified. It does not send the device credentials now required by the API, so sensor POSTs will be rejected; alert polling targets an API route that does not exist. This is not a complete or hardware-validated application firmware.

## Recovery audit

See [docs/RECOVERY_FINAL_AUDIT.md](./docs/RECOVERY_FINAL_AUDIT.md) for the independently verified test results, API/dashboard contract findings, security limitations, and prioritized remediation backlog.
# healthcare-iomt-blockchain
