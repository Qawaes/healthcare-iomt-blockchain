# Recovery Audit — Task A

**Audit date:** 2026-11-20  
**Scope:** Static inspection of the current working copy's authentication helpers, API routes, SQLAlchemy models, migrations, dashboard API usage, and ESP32 sketch. This audit does not implement Tasks B–G.

## Repository and change status

- Neither `/home/ian/healthcare-recovery` nor `working-copy` is a Git repository; no Git status or diff can be obtained. No `.git` metadata was found in the inspected workspace hierarchy.
- Recovery archives and historical copies were left untouched.
- No application source, database, firmware, or migration was changed or executed during this audit. This report is the only file created.

## Findings

### 1. Authentication and authorization are not connected to the API

- `api/auth.py` implements scrypt password hashing/verification and HS256 JWT creation/decoding. Tokens have a 15-minute expiry and require `iss`, `aud`, `sub`, `iat`, and `exp`; JWT operations fail unless `JWT_SECRET` is at least 32 bytes.
- The helpers are not imported or used by `api/main.py`. There is no login/token route, bearer-token dependency, protected route, logout/revocation path, or role check on API routes.
- The JWT subject is only an `actor_id`; the token does not carry or enforce a role. No access-token consumer re-queries the worker's current authorization state.
- `HealthcareWorker.password_hash` and TOTP fields exist in the model, but no login or TOTP verification flow uses them. Worker creation sets `username=actor_id`, leaves `password_hash` unset, and sets `authorized=True`. Password setup is a separate local script.
- Patient, worker, and device creation routes are unauthenticated. Sensor and security-event submissions rely on caller-supplied actor/device identifiers and database authorization checks, not caller-held credentials or a device signature. In the security-event path the server signs the generated blockchain transaction using the registered worker identity; the request itself does not prove possession of that identity.
- The frontend API service sends no bearer token. Its sidebar contains a nonfunctional logout button and a fixed administrator identity. Thus the current UI gives no authentication boundary.
- CORS is restricted to the two common local Vite origins, but CORS is not API authorization; non-browser clients are not constrained by it.

### 2. Route and response behavior needs hardening and contract tests

- `api/main.py` exposes 24 routes and none has an authentication/authorization dependency.
- Several write handlers return HTTP 200 with a body such as `{"status":"rejected"}` or `{"status":"error"}` rather than an HTTP error status. Generic failure messages are now returned, but failure semantics remain inconsistent for clients.
- `/security-events` accepts `event_type`, `status`, and sensor temperature from the caller. The route checks registered worker/device authorization but does not authenticate the request; it also records the submitted status into a ledger transaction.
- `/sensor-readings` similarly identifies the submitting actor and device by request fields. No device credential, signature, or token check is performed.
- `/blockchain/verify` checks block-to-block hash links and recalculated block hashes. It does not show a transaction-signature verification in that route's implementation.
- `/patients/{patient_id}` always returns empty `events` and `transactions` arrays rather than querying those associations. The no-reading branch reports temperature `0`, while the patient-list endpoint reports `null`.
- `/dashboard/summary` reports blockchain status as `"VALID"` without validating the chain in that handler. `/blockchain/transactions` reports `"VALID"` when a transaction has no corresponding security-event row. Those values can be read as verification claims without route-level evidence.
- The IDS score/threat level and dashboard alert counts are simple heuristics. The summary treats temperatures at or above `24.0` as alerts; no clinical basis or configuration for that cutoff is documented.
- `/system/health` executes a database probe, but several other service statuses and latency values are constants rather than live checks. The gateway is explicitly `NOT_CONFIGURED`.

### 3. Model and migration alignment has unresolved drift

- The revisions form a linear chain: `4effe3a93464` → `7b2c9d1e4f60` → `a6d7e8f91234`.
- The first revision creates the original tables; the second adds nullable encrypted temperature and makes plaintext temperature nullable; the reconciliation revision adds worker username/password/TOTP columns and sensor heart-rate/encrypted-heart-rate/SpO2 columns.
- In the baseline migration, several primary keys are `BigInteger`, while the current models use `Integer` for worker, device, sensor-reading, security-event, and transaction IDs. The patient model has a SQLite `Integer` variant; the migration does not. This is a schema/type drift concern, especially for SQLite autoincrement behavior.
- The reconciliation revision creates both a unique constraint and a unique index on `healthcare_workers.username`; this is redundant uniqueness enforcement. The model's `unique=True, index=True` describes a unique index.
- The migration supplies a server default for `totp_enabled`; the model defines only a client-side default. This is a smaller metadata/default drift.
- Downgrading the reconciliation revision drops password hashes, TOTP secrets/counters, and the added sensor fields. That downgrade is data-destructive for values written after upgrade.
- No migration was run or validated in this audit. The behaviors above are static findings; whether the revision upgrades existing/legacy SQLite and PostgreSQL databases correctly remains unverified.

### 4. Dashboard-to-API mapping mostly exists, but there are concrete UI contract mismatches

- The read paths called by `dashboard/src/services/api.js` correspond to existing routes in `api/main.py`: dashboard summary, patients, patient detail, workers, devices, sensor readings, security events, blockchain status/transactions, IDS stats/activity, health, logs, and notifications.
- The service has no login call, bearer-token support, or protected-request handling. It also exposes `dataSource = "live"` statically; the Settings page describes this as connected/healthy without checking the API.
- The firmware's `/device-alerts/{device_id}` request has no matching backend route. It is not called by the dashboard, but the firmware's advertised alert polling cannot work against the current API.
- The API emits `timestamp` for `/security-events`; `SecurityEventsTable` renders `event.created_at`, so event times will be blank in that table.
- `SystemLogs` passes `value`, `onChange`, `ariaLabel`, and `options` to the shared `Select`; the current `Select` only renders `children` and forwards props. The page supplies no option children and passes the event callback directly as a state setter. Its filters therefore do not implement their intended options/state contract.
- `PageHeader` accepts `subtitle`, but Settings and System Logs pass `description`, which is ignored. The system-logs `Table` also passes `minWidth`, which the shared `Table` does not accept.
- The sidebar's IDS group uses ID `"IDS"` while navigation defines `"ids"`; the IDS navigation entry is filtered out.
- The existing local CORS origins match default Vite development origins. A dashboard configured to a different browser origin will need matching backend CORS configuration. CORS still does not replace authentication.
- No browser session, browser-to-API flow, or visual interaction test was performed.

### 5. Firmware is more than an LCD test, but is not hardware-validated

- The current `firmware/lcd_test.ino` is a 261-line network/sensor sketch using MLX90614, an analog heart-rate input, Wi-Fi, LED/buzzer feedback, periodic sensor POSTs, and alert polling. It contains no LCD code. This conflicts with the README and prior recovery report description of the current file as LCD-only.
- Pin constants are present in the sketch, but there is no board/sensor wiring record or physical test evidence to establish that they match the hardware.
- The sketch contains a literal Wi-Fi SSID (omitted from this report), while its password and alert-token constants are blank. The API URL is a fixed plaintext-HTTP private-network address. These are configuration placeholders/risks, not verified deployment settings.
- The sensor request sends the example device/patient/actor IDs in the source. The backend has no evidence-based guarantee that these records exist; device and worker registration must be performed separately.
- The sketch prints the serialized sensor request to the serial console, which includes the patient identifier and sensor values.
- Alert polling targets an unimplemented route and uses a bearer-token header that the sketch currently leaves blank. No firmware authentication integration was demonstrated.
- The analog heart-rate threshold/filter logic and sensor readings have not been tested against physical HW-827 or MLX90614 hardware. No flash, bench, network, or electrical validation was performed.

## Missing evidence and uncertainty

- Git cannot identify which current files are prior user changes because this workspace has no repository metadata.
- This was a source audit only. No tests, migrations, API server, browser, or firmware were run as part of Task A.
- No existing database schema was inspected; no production database was contacted.
- No secrets, key files, or secret environment values were read for this report. The firmware SSID value is intentionally not reproduced.
- Migration compatibility, concurrency behavior, API security, browser integration, and physical hardware operation remain unproven.

## Proposed next-step plan for review

1. **Task B — disposable migration validation:** create disposable SQLite databases outside the project, test a fresh upgrade and a legacy-schema/data fixture, compare resulting database structure with model metadata, and inspect downgrade operations without touching existing or production databases.
2. **Task C — authentication design and tests:** add password login and expiring bearer-token verification, re-check current worker authorization for protected requests, and define role permissions. Keep device ingestion authentication distinct from human dashboard login. Add route-level tests before implementation is considered working.
3. **Task D — dashboard/API contract validation:** run the backend with a disposable database and test frontend requests, error states, CORS, token handling, response field alignment, and the identified component mismatches.
4. **Task E — route coverage:** add API tests for patient/device management, sensor readings, security events, blockchain verification, authorization denials, and database/validation errors.
5. **Task F — firmware review and hardware checklist:** retain only pin assignments supported by recovered source/documentation; document board, libraries, wiring, credential provisioning, API/auth requirements, and bench checks. Do not claim hardware functionality until measured.
6. **Task G — documentation:** reconcile README and recovery report claims with verified behavior and add a checklist with test results and outstanding limitations.

No implementation beyond this audit/report should start until these findings and the proposed sequence are reviewed.
