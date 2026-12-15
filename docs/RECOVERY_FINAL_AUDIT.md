# Healthcare IoMT Recovery — Final Audit

**Audit date:** 2026-11-21  
**Scope:** Current working copy at `/home/ian/healthcare-recovery/working-copy`  
**Overall status:** **PARTIAL** — useful local research prototype; not safe for deployment with real patient data.

This audit independently inspected the current code and reran the requested
checks. “PASS” means the stated behavior was directly verified, not that the
system is production-ready.

### Security milestone follow-up

After the original audit checks below, worker JWT/device authentication and a
mandatory TOTP login milestone were implemented. Current authentication
behavior and follow-up test results below supersede earlier password-only and
missing-rate-limit findings. Dashboard and firmware integration, plaintext
sensor storage, TLS, patient-level authorization, and production operations
remain incomplete.

## 1. Verified project structure

| Area | Status | Finding |
|---|---|---|
| FastAPI app | **PASS** | `api/main.py` starts with Uvicorn and serves OpenAPI and API routes. |
| Authentication | **PARTIAL** | Human login now requires password plus TOTP; access and pre-auth JWT purposes are separated; worker-role checks and separate configured device credentials remain. SQLite and isolated PostgreSQL migration/API tests pass. Dashboard and firmware credential flows remain incomplete. |
| Persistence | **PASS** | SQLAlchemy models cover patients, workers, devices, sensor readings, security events, and blockchain transaction metadata. SQLite is the application default. |
| Migration tracks | **PASS** | Production revisions now end at `c2f4a8d19e73`; SQLite has a separate track ending at `sql0004auth2fa`. Both new TOTP revisions were tested only on disposable databases. |
| Blockchain | **PARTIAL** | A local in-process, JSON-persisted chain supports hashing and Ed25519 signatures; this is not a distributed blockchain network. |
| Dashboard | **PARTIAL** | React/Vite builds and calls backend routes, but several UI contracts and “healthy/live” indicators do not reflect the backend accurately. |
| Firmware | **PARTIAL** | The sketch has sensor, Wi-Fi, HTTP, LED, and buzzer code. Pin mappings and physical operation were not verified. |
| Git/recovery state | **BLOCKED** | No Git metadata exists in the working copy; status/diff and whether local key files were ever tracked cannot be established. Recovery backups were not modified. |

The current working copy contains `api/`, `models/`, `config/`, `blockchain/`,
`migrations/`, `migrations_sqlite/`, `tests/`, `dashboard/`, `firmware/`, and
local key files. No database or blockchain JSON file existed in the initial
workspace inventory.

## 2. PostgreSQL migration evidence

**Status: PASS for isolated PostgreSQL 16 migration behavior, including the TOTP revision.**

The test provisions a new `initdb` cluster inside a unique temporary directory,
uses peer authentication for local connections, creates a private Unix socket,
sets `listen_addresses=''`, checks that the server data directory is inside
that temporary directory, verifies the local user/database, and confirms no
TCP listener. It creates uniquely suffixed `healthcare_migration_test_*`
databases, runs the complete production chain through `c2f4a8d19e73`, and
stops/removes only its own temporary cluster. The test completed successfully.

Directly tested by
[`tests/test_postgresql_migrations.py`](../tests/test_postgresql_migrations.py):

- Fresh production upgrade to `c2f4a8d19e73`, expected tables and Alembic
  head, including authentication challenge/rate-limit tables and TOTP envelope
  columns.
- ORM metadata comparison, all six generated `BIGINT` keys, valid/invalid
  patient foreign keys, username uniqueness, and `totp_enabled=false`.
- Existing synthetic sensor row preservation through the temperature
  migration and username backfill from a simulated historical state.
- `a6d7e8f91234` to `c2f4a8d19e73` upgrade, redundant-constraint removal,
  retained unique index, worker/TOTP/sensor downgrade guards, and safe empty
  downgrade.

**Reproducibility: BLOCKED in a fresh documented virtual environment.** The
current `.venv` cannot import `psycopg2`, and `requirements.txt` does not
declare a PostgreSQL driver. The documented host-specific
`PYTHONPATH=/usr/lib/python3/dist-packages:.` exposes the already-installed
system driver on this machine. PostgreSQL server tools are also host
prerequisites. No dependencies were installed or changed.

The production migration configuration still has no checked-in
`alembic.ini`; the test constructs an in-memory Alembic configuration pointing
at `migrations/`. No existing or production database was used.

## 3. Regression checks run

| Check | Status | Actual result |
|---|---|---|
| `PYTHONPATH=. .venv/bin/python -m unittest discover -s tests -v` | **PASS** | Current run: 32 tests run, 31 passed and the opt-in PostgreSQL test skipped by default. |
| `PYTHONPATH=. .venv/bin/python tests/test_encryption.py` | **PASS** | Synthetic AES-GCM round-trip succeeded; altered ciphertext was rejected. |
| `cd dashboard && npm run build` | **PASS** | Vite 5.4.21 build succeeded. It emitted the existing bundle-size warning: JavaScript chunk about 632 kB, above 500 kB. |
| `RUN_POSTGRESQL_MIGRATION_TESTS=1 PYTHONPATH=/usr/lib/python3/dist-packages:. .venv/bin/python -m unittest tests.test_postgresql_migrations -v` | **PASS** | Rerun after adding TOTP migration: 1 isolated PostgreSQL 16 integration test passed. |
| `PYTHONPATH=. .venv/bin/python -m unittest tests.test_api_authentication tests.test_api_totp_authentication tests.test_database_migrations tests.test_totp_provisioning -v` | **PASS** | 14 focused route, TOTP challenge/enrollment, SQLite migration, and bootstrap utility tests passed. |
| TOTP milestone scenarios | **PASS** | Tests directly cover access-token issuance only after TOTP, wrong/expired/pre-auth token rejection, challenge attempt and shared rate limits, sequential and concurrent replay rejection, role/disabled-account restrictions, pending enrollment, encrypted TOTP secret storage, missing/corrupt key fail-closed behavior, and separate device identity checks. |
| Browser-to-API UI test | **NOT TESTED** | No browser-driven interaction or visual test was run. Build success is not end-to-end proof. |
| Arduino build or physical hardware test | **NOT TESTED** | No board, sensors, Arduino toolchain, wiring, or bench test was used. |

The latest Python and PostgreSQL test reruns also emitted SQLAlchemy's
`DeprecationWarning` for `datetime.datetime.utcnow()`; the tests still passed.

Validation iteration notes: the first test command was run from the parent
directory and exited 127 because `.venv/bin/python` was not present there.
The first focused run from the working copy ran 12 tests and failed 4 with
1 error: test expectations still assumed the old migration heads/schema, and
the synthetic TOTP key/seeds were not valid 256-bit/AES and minimum-length
PyOTP inputs. A subsequent two-test run also failed on the short synthetic
TOTP seeds. These were corrected; the current 14-test focused run and 32-test
full suite pass. No dependencies were installed to resolve these failures.

The focused route regression tests were first observed failing, then passed
after the corresponding fixes. A `TestClient` attempt during the earlier audit was **BLOCKED** because
the installed Starlette test client requires the absent `httpx2` package.
Nothing was installed; API behavior was checked using a temporary local
Uvicorn process and Python's standard HTTP client instead.

One exploratory post-probe inspection accidentally opened the application
default SQLite URL and created an empty, zero-byte file. It was confirmed to
be the newly created file (initial inventory had no database), removed
specifically, and verified absent. All actual API test records and runtime
files were created in temporary directories.

## 4. Backend endpoint and behavior audit

An isolated temporary SQLite database was migrated using the SQLite history.
A local Uvicorn instance then served OpenAPI and synthetic CRUD probes. The
probe created patient, worker, and device rows; recorded a sensor reading and
security event; read those records and dashboard/IDS/system/blockchain
responses; and checked blockchain validity. Those unauthenticated requests
describe the pre-security-milestone baseline; the follow-up integration test
below verifies the current authorization boundary.

| Finding | Status | Evidence |
|---|---|---|
| Startup/OpenAPI | **PASS / PARTIAL** | OpenAPI availability and the original 18-path baseline were tested before TOTP routes were added. The new auth routes are present in code and covered by API tests, but no separate live OpenAPI/HTTP smoke test was rerun for this milestone. `initialize_database()` is not called automatically; tables must be migrated before startup. API import also loads/creates local encryption and identity keys, and startup initializes/loads the JSON chain. |
| CRUD and database sessions | **PASS** | Synthetic patient, worker, device, sensor, and security-event routes returned data; route-local sessions were closed. Database metadata for blockchain transactions was also written. |
| Authentication/authorization | **PASS for tested enforcement; PARTIAL overall** | `tests/test_api_authentication.py` and `tests/test_api_totp_authentication.py` verify TOTP-gated access JWTs, invalid/expired/pre-auth token denial, role/account/device denials, one-time/replay checks, rate/attempt limits, device-only ingestion, and identity binding. Documentation routes remain public and OpenAPI does not advertise the required credentials. Any enabled worker can still read all patient data; patient-level authorization is not implemented. Dashboard and firmware lack credential flows. |
| Password/JWT/TOTP behavior | **PASS for tested flows** | Login uses existing scrypt hashes, issues only a three-minute purpose-scoped pre-auth token after password verification, and issues a 15-minute access JWT only after TOTP. Tests cover invalid passwords, malformed/expired tokens, disabled accounts, challenge attempt/expiry/replay, and role restrictions. Initial-factor provisioning remains an out-of-band operational prerequisite. |
| Request validation | **PARTIAL** | FastAPI/Pydantic validates required fields, but the request models lack domain bounds for heart rate and SpO₂; `hours` on `/sensor-readings` is unused. Error status conventions are inconsistent. |
| Error handling | **PARTIAL** | Most database failures are returned as generic bodies, but several handlers catch broad exceptions and return HTTP 200 with `status="error"`; some rejected inputs likewise return HTTP 200. This obscures failure semantics for clients. |
| AES-GCM primitive | **PASS** | Round-trip and tampering test passed with synthetic data. |
| Sensor confidentiality at rest | **FAIL** | `/sensor-readings` writes both plaintext `temperature`/`heart_rate` and encrypted copies; an isolated DB read confirmed both forms. GET routes return measurements in cleartext. The AES helper is not database-wide at-rest encryption. |
| Blockchain transaction validation | **PASS after fix** | The route now delegates to `blockchain.is_chain_valid()`. A regression creates a block with a deliberately invalid signature but recalculated Merkle root and block hash; the API correctly rejects it. |
| IDS behavior | **PARTIAL** | Device security-event ingestion now requires configured device credentials and the assigned worker identity. Dashboard statistics remain counts/heuristics over submitted events, whose event type/status are device-supplied. This is not evidence of a complete intrusion-detection engine. |
| System health | **PARTIAL** | The database component actually executes `SELECT 1`; API, blockchain, encryption, IDS statuses and latency values are constants. The gateway reports `NOT_CONFIGURED`. |
| Firmware alert endpoint | **FAIL** | `/device-alerts/{device_id}` is absent; the firmware polls it and expects an `alerts`/`latest_event_id` payload. A local API request returned HTTP 404. |

The SQLite timestamp issue in patient routes was reproduced: SQLite returned a
naive `recorded_at`, which was compared with an aware UTC cutoff and raised
`TypeError`. `api/main.py` now normalizes timestamps to UTC before the
24-hour comparisons. The new isolated route test verifies both patient list
and detail behavior with a recent reading.

## 5. Dashboard/API integration

**Status: PARTIAL.** API paths and JSON shapes were compared with service
calls/components, but no browser session or rendered UI interaction was
tested. The dashboard API client uses `VITE_API_URL` (default
`http://127.0.0.1:8000`) and the backend allows the two default Vite localhost
origins. The client sends no bearer-token header.

| Finding | Status | Evidence / impact |
|---|---|---|
| API client route paths | **PASS** | Dashboard read paths exist in `api/main.py`; the firmware-only device-alert path does not. |
| Patient summary | **FAIL** | `Dashboard.jsx` passes `patients`, but `PatientSummary` reads `alertPatients`; the patient alert list is not populated. Backend patient status is hard-coded `NORMAL`, so a clinically correct alert policy needs a reviewed definition. |
| Device table | **FAIL** | API returns `device_id`, `device_type`, `authorized`, `created_at`; table expects `status`, `sensor_type`, patient/worker IDs, last reading/time, signal, `authorization`, and security state. The device page therefore renders missing/unknown fields. |
| Security event timestamps | **FAIL** | API uses `timestamp`; `SecurityEventsTable` reads `created_at`, so event times are blank. |
| System log filters | **FAIL** | `SystemLogs` passes `options`/`ariaLabel`, but shared `Select` renders only children and forwards native props; no `<option>` children are created. Filters are not usable as intended. |
| Navigation | **FAIL** | Sidebar group lists `"IDS"` while navigation item ID is lowercase `"ids"`; the sidebar filters the IDS link out, though the route exists. |
| Settings/health labels | **FAIL** | `dataSource` is the constant `"live"`; Settings reports backend connected and services healthy without querying health. Sidebar also permanently displays “System Secure.” |
| Patient detail empty/null handling | **PARTIAL** | Backend can return null temperature and empty readings; UI calls `.toFixed()` on chart tooltip values and computes min/average/max without guarding empty/null readings. |
| Loading/error/empty states | **PASS, partial scope** | Several pages use shared loading/error/empty components. This does not resolve contract mismatches or prove browser behavior. |
| Mock/placeholder data | **PARTIAL** | No general mock-data client was found, but backend fields such as ward, patient status, event role/risk, and system health are fixed or derived placeholders. |

## 6. Authentication, privacy, and integrity findings

| Finding | Status | Risk |
|---|---|---|
| API authentication boundary | **PASS for tested route enforcement; PARTIAL for authorization scope/clients** | API routes require an authorized worker JWT, except password/TOTP challenges and device-authenticated sensor/event ingestion. Admin-only worker/device administration and other-worker TOTP enrollment are tested; devices start disabled. All enabled workers currently share broad read access, OpenAPI omits credential documentation, dashboard login/token handling and firmware device headers are not implemented, and initial factor setup is out-of-band. Keep service isolated until these gaps are addressed. |
| Plaintext measurement storage and responses | **FAIL — CRITICAL** | AES-GCM copies do not prevent plaintext storage/readout; this contradicts “clinical payload protection” UI claims and is unsafe for real patient data. |
| Firmware sends data over HTTP and logs readings | **FAIL — HIGH** | Sketch uses non-TLS HTTP; sensor upload has no Authorization header and prints payload/readings to serial. |
| Secret/key handling | **PARTIAL** | JWT secret has no default and helper rejects fewer than 32 bytes. AES key and Ed25519 private keys are local files with restrictive file modes in this copy; identity keys were not ignored by the former `.gitignore`. `.gitignore` now excludes `identity_keys/`, `blockchain_data.json`, and the default SQLite file. No Git metadata exists to determine whether files were previously exposed/tracked. |
| Hard-coded firmware configuration | **FAIL — HIGH** | Sketch includes a hard-coded network identifier, target URL, and device/patient/actor identifiers; password/token fields are blank. If any values were used outside a local prototype, move credentials to a provisioning process and rotate any credential that has been shared. Values are intentionally not reproduced here. |
| Local ledger durability/concurrency | **PARTIAL** | Ledger is process memory plus a JSON file and SQL metadata; these stores are not transactionally committed together. Multiple workers/processes, crash consistency, key loss, backup/restore, and recovery from missing JSON were not tested. |
| Regulatory/medical readiness | **FAIL** | This remains a research prototype with unresolved plaintext storage, client integration, TLS, and operational controls. No certification, clinical validation, privacy compliance, or production readiness is claimed. |

## 7. Firmware status and validation checklist

The filename and earlier README text said LCD-only; that was inaccurate.
`firmware/lcd_test.ino` contains MLX90614 and analog heart-rate code, Wi-Fi,
HTTP POST to `/sensor-readings`, and LED/buzzer feedback. It does not contain
LCD code, RFID operation, or SpO₂ upload. It polls the missing
`/device-alerts/{device_id}` route. Its source declares I²C/analog/output pin
constants, but these are **source declarations only**, not verified physical
assignments. No sensor pin mapping is asserted as hardware-correct.

**Hardware validation: NOT TESTED.** Before claiming operation, document and
perform:

1. Exact ESP32 board/revision, sensor part numbers, voltage levels, wiring,
   and pin assignments, verified against board and sensor documentation.
2. Library versions and a reproducible firmware compile.
3. Bench verification of MLX90614 detection, temperature measurement, heart
   sensor signal and calibration, filtering, LEDs, and buzzer.
4. Network reachability using a configurable host address; TLS certificate
   validation and device-specific credential provisioning.
5. API contract tests for accepted/rejected uploads, authentication, rate
   limits, retries, and missing alert route behavior.
6. Confirm clinical data is not printed to serial or sent over plaintext HTTP.

## 8. Changes made during this audit

- `api/main.py`: normalized naive SQLite timestamps for 24-hour patient
  counts; `/blockchain/verify` now invokes the full chain validator, including
  transaction signatures; added password-to-TOTP challenge login, one-time
  verification, enrollment endpoints, role-gated account/device administration,
  disabled-by-default device registration, and device-only ingestion.
- `api/auth.py` and `api/totp.py`: separate access/pre-auth JWT purposes;
  encrypted TOTP envelopes, key IDs/key-ring lookup, replay checks, and
  database-backed login/TOTP/enrollment rate limits.
- `api/dependencies.py`: added reusable request authentication, role checks,
  active-account/device validation, and separate environment-provisioned
  device credentials bound to one device and worker.
- `models/healthcare.py`: added authentication challenge/rate-limit models
  and additive TOTP envelope columns; aligned the challenge foreign key and
  constraints with both migration tracks.
- `migrations/versions/c2f4a8d19e73_worker_totp_authentication.py` and
  `migrations_sqlite/versions/sql0004_worker_totp_authentication.py`: added
  additive, separately versioned migrations. Both were tested on disposable
  databases only; neither was applied to an existing database.
- `tests/test_api_regressions.py`: added regression coverage for those two
  findings using temporary isolated working directories.
- `tests/test_api_authentication.py` and
  `tests/test_api_totp_authentication.py`: added isolated API tests for
  password-plus-TOTP login, token expiry/purpose, role and account state,
  challenge expiry/attempts/replay, rate limits, enrollment, encrypted
  secrets, key failures, and bound device authentication.
- `tests/test_database_migrations.py` and
  `tests/test_postgresql_migrations.py`: updated expected heads/schema and
  tested both additive migrations and downgrade safeguards on disposable DBs.
- `scripts/provision_totp_enrollment.py`: added a trusted bootstrap utility
  that requires an explicit database URL and confirmation; it was not run
  against any existing database during this task.
- `.gitignore`: excludes local identity private keys, blockchain snapshot,
  and default SQLite database without deleting existing files.
- `README.md`: documented TOTP setup, keyring configuration, enrollment,
  migration heads, test commands, and remaining client/security limitations.
- `docs/RECOVERY_FINAL_AUDIT.md`: this report.

`requirements.txt` already declares `pyotp>=2.9,<3` from the in-progress
milestone; PyOTP 2.12.1 was present in the active `.venv`. No dependency was
changed or installed during this follow-up. API tests used newly created
temporary SQLite databases. The PostgreSQL migration test created and removed
its own isolated temporary cluster/databases. No existing or production
database was migrated or modified; no firmware or dashboard code was changed.

## 9. Prioritized remediation backlog

| Priority / status | Affected files | Evidence and impact | Proposed fix | Regression test |
|---|---|---|---|---|
| **P0 — PARTIAL / follow-up required** | `api/main.py`, `api/auth.py`, `api/dependencies.py`, dashboard client, firmware | TOTP login, role checks, separate device auth, and shared rate limiting are tested. Enabled workers still share broad patient read access; dashboard has no login/token flow; firmware sends no device credential; OpenAPI omits auth documentation; TLS and device-token rotation are absent. Initial factor setup is out-of-band, and TOTP key-ring rotation is not automated. | Define patient-level authorization; implement dashboard/firmware authentication after transport and token storage are designed; document auth in OpenAPI; define secure device/key rotation and operational monitoring before exposure. | Role/resource-scope tests; browser login/logout and protected-route tests; firmware/API tests; key-rotation and operational recovery tests. |
| **P0 — FAIL / approval required** | `api/main.py`, `models/healthcare.py`, migrations, firmware | Plaintext measurements persist alongside ciphertext and are returned by API; firmware uses HTTP and serial logs. | Approve a backward-compatible data migration and encrypted storage/read policy; preserve/export existing values; use TLS and remove sensitive logging. Do not apply a data migration without explicit approval. | Database contains no plaintext clinical fields after migration; authorized reads decrypt; old rows preserved; unauthenticated/TLS transport tests. |
| **P1 — FAIL** | `dashboard/src/components/DeviceTable.jsx`, `dashboard/src/components/SecurityEventsTable.jsx`, `dashboard/src/pages/Dashboard.jsx`, `dashboard/src/pages/SystemLogs.jsx`, `dashboard/src/components/ui.jsx`, `dashboard/src/components/Sidebar.jsx` | Device, event timestamp, patient-summary, filters, and IDS navigation contracts disagree with API/component props. | Align API response types and UI fields; render unknown metrics as unavailable rather than implied status; add component tests. | Mocked contract tests for each page and interaction; verify empty, null, and error states. |
| **P1 — FAIL** | `api/main.py`, `firmware/lcd_test.ino` | Firmware lacks device credential headers and polls a missing endpoint; the API rejects its ingestion requests, and the sketch uses HTTP. | Update firmware only after provisioning, TLS, and the authenticated device-alert/upload contract are reviewed. | Firmware/API contract tests, unauthorized denial, authenticated alert cursor behavior. |
| **P1 — FAIL** | `dashboard/src/pages/Settings.jsx`, `dashboard/src/components/Sidebar.jsx`, `api/main.py` | Hard-coded “LIVE/HEALTHY/SYSTEM SECURE” indicators can be false. | Drive status indicators from actual health and chain verification responses; show unavailable/error states. | Health endpoint failure and invalid chain produce warning/error UI. |
| **P2 — PARTIAL** | `api/main.py`, Pydantic request models | Bounds and status codes are inconsistent; `hours` ignored; broad handlers can return HTTP 200 for failures. | Define documented request bounds and consistent HTTP errors; retain generic external errors while logging safely. | Boundary, NaN/null, unknown IDs, DB failure, and response-code tests. |
| **P2 — BLOCKED for fresh setup** | `requirements.txt`, PostgreSQL test documentation/config | Fresh `.venv` lacks psycopg2 and test relies on host-specific import path/server tools. | Select and document a supported PostgreSQL driver and test-service provisioning; do not install or upgrade implicitly. | Clean environment setup followed by opt-in PostgreSQL test. |
| **P2 — NOT TESTED** | Dashboard and firmware | Build is not browser integration; no physical validation exists. | Add browser-to-local-API tests and a hardware checklist/bench log once auth and contracts are defined. | Automated browser test against disposable API; recorded board/sensor bench tests. |
| **P2 — PARTIAL** | `blockchain/`, `api/main.py` | Local file and SQL ledger metadata can diverge; locking, crash recovery, backup, and key rotation are unverified. | Specify the local prototype's consistency/recovery model and test crash/concurrency behavior before relying on ledger history. | Concurrent submission, interrupted write, restart, backup/restore, tamper tests. |

## 10. Remaining limitations and next step

- Browser rendering and browser-to-API integration: **NOT TESTED**.
- Dashboard authentication integration: **NOT IMPLEMENTED**; authenticated API
  requests are required and the current client sends no bearer token.
- Firmware device credential integration: **NOT IMPLEMENTED**; its ingestion
  requests will now be rejected by the API.
- Trusted first-factor provisioning is available through
  `scripts/provision_totp_enrollment.py`, but the utility was not run against
  an existing database: **NOT TESTED operationally**.
- Device-token rotation, TLS termination, patient-scope authorization, and
  TOTP key re-encryption/rotation automation: **NOT IMPLEMENTED**.
- Database-backed login/TOTP rate limiting: **PASS in isolated API tests**;
  operational monitoring/administration is **NOT IMPLEMENTED**.
- Patient-level authorization and differentiated read scopes by worker role:
  **NOT IMPLEMENTED**; any enabled worker currently has broad read access.
- OpenAPI security-scheme and device-header documentation: **NOT IMPLEMENTED**.
- Firmware compilation, wiring, sensor accuracy, Wi-Fi, and physical I/O:
  **NOT TESTED**.
- PostgreSQL production operations beyond the isolated PostgreSQL 16.15
  migration test: **NOT TESTED**.
- Fresh PostgreSQL virtual environment reproducibility: **BLOCKED** until a
  supported driver and server-tool setup are declared.
- No existing database was changed. Upgrade paths were exercised only in
  isolated SQLite and PostgreSQL databases. Concurrent TOTP replay was tested
  with isolated SQLite; general multiworker API behavior and production key
  rotation: **NOT TESTED**.
- No production/healthcare database was accessed. No dependency was installed.

**Readiness:** core local migrations, primitive encryption, selected API
operations, and TOTP-enforced human/device authentication are testable. The
project is **not safe for real patient data** because sensor readings remain
in plaintext and dashboard/firmware authentication, TLS, device credential
lifecycle, and operational first-factor provisioning remain incomplete.

**Single most important next task:** approve and implement a backward-compatible
plan to stop storing clinical measurements in plaintext while preserving
existing data. Keep the service isolated until that and authenticated client
integration are addressed.
