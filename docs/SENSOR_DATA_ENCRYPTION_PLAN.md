# Sensor Data Encryption-at-Rest Plan

**Status:** The implementation below supersedes the original proposal summary.
New readings use independent AES-256-GCM temperature and heart-rate envelopes
bound to the existing patient, device, actor, timestamp, and transaction
metadata. New database rows leave plaintext temperature and heart-rate
columns `NULL`. Historical combined sensor envelopes, supported legacy
AES-GCM payloads, and plaintext-only records remain readable. SpO₂ is not
accepted or returned by the active API/dashboard, but its historical model
column and migration history are preserved.

The supplied hardware configuration is ESP32 with MLX90614 temperature,
HW-827 heart rate, and RC522 RFID. The checked-in sketch still does not
implement RFID, and no physical hardware behavior is verified here. Serial
output no longer includes measurement values or posted request payloads.

The explicit backfill utility is
[`scripts/migrate_sensor_measurements.py`](../scripts/migrate_sensor_measurements.py).
It supports SQLite only, requires an existing database and key file plus
`--confirm`, and is not run automatically. Review the backup and disposable
database rehearsal instructions in the repository README before use. No
backfill or production database operation is performed as part of application
startup.

## Historical design notes

The following inventory and rollout proposal records the pre-implementation
state and is retained for audit context. It is not a description of current
active API behavior. The implemented design uses separate authenticated
envelopes per measurement rather than the original proposed combined envelope.
Plaintext columns, the historical SpO₂ column, and migration history are not
dropped automatically; schema contraction is deferred.

## 1. Findings: where measurements are handled

| Location | Current behavior | Data exposure / consequence |
|---|---|---|
| `models/healthcare.py` — `SensorReading` | `temperature` (`Numeric(5,2)`, nullable), `heart_rate` (`Integer`, nullable), and `spo2` (`Numeric(5,2)`, nullable) are database columns. `encrypted_temperature` and `encrypted_heart_rate` are nullable `Text`; there is no encrypted SpO2 field. | Temperature and heart rate have plaintext and ciphertext representations; SpO2 is plaintext-only. |
| `api/main.py` — `POST /sensor-readings` | Accepts temperature, optional heart rate and SpO2. Creates encrypted temperature and heart-rate JSON blobs and a separate encrypted blockchain payload containing patient ID, temperature, heart rate, and timestamp. It also writes all three measurements to their plaintext ORM columns. SpO2 is omitted from the blockchain payload. | The ciphertext copies do not protect the database while plaintext columns remain. The POST response also returns temperature. |
| `api/main.py` — `POST /security-events` | Accepts a temperature value and includes it in an AES-GCM-encrypted blockchain transaction payload. Security-event database rows store metadata, not this measurement. The route response does not return the temperature. | The event measurement is encrypted in the ledger payload, but the security-event request still arrives as plaintext over HTTP unless TLS is provided outside this code. |
| `api/main.py` — `decrypt_temperature` | Decrypts `encrypted_temperature` if present; otherwise falls back to `reading.temperature`. | The fallback makes old plaintext rows readable and means an absent ciphertext is not distinguishable from a valid legacy row. It must not remain after the final cutover. |
| `api/main.py` — `decrypt_heart_rate` | Decrypts `encrypted_heart_rate` when present; otherwise returns `reading.heart_rate`. | The helper exists, but route implementations return `reading.heart_rate` directly instead of calling it. |
| `api/main.py` — GET `/patients`, GET `/patients/{patient_id}`, GET `/sensor-readings` | Return temperature via `decrypt_temperature`, heart rate from its plaintext column, and SpO2 from its plaintext column. Patient detail returns a readings collection and latest reading. | These are API response paths that reveal clinical measurements to any caller authorized by the current API boundary. Authorization is not a substitute for at-rest encryption. |
| `api/main.py` — GET `/dashboard/summary` | Iterates through stored readings and calls `decrypt_temperature` to calculate a threshold-derived alert count. | This operation must use the same validated decrypt helper after cutover; decrypt failures must fail closed rather than silently count as zero. |
| Blockchain ledger and `blockchain_data.json` | Sensor-reading transactions contain an encrypted payload with patient ID, temperature, heart rate, and timestamp. Security-event transaction payloads encrypt temperature. The outer transaction/block still includes identifiers and transaction metadata. | Measurement payloads are encrypted using the application key, but the ledger snapshot and its metadata need separate backup/access protection. The existing reading transaction omits SpO2. |
| Blockchain key rotation | Existing ledger payloads use the current `nonce`/`ciphertext` format without a key ID. | Re-encrypting old signed transaction payloads changes transaction hashes, Merkle roots, block hashes, and signatures. Do not silently rewrite the ledger as part of the sensor-table migration. Retain the legacy key or obtain a separately approved archival/ledger migration plan. |
| Firmware `firmware/lcd_test.ino` | Sends temperature and optional heart rate in a JSON POST. It prints the JSON payload and the measured temperature/heart rate to the serial console. It currently uses HTTP. | Serial logs expose measurements. HTTP exposes request bodies on the network. The firmware does not submit SpO2. |
| Dashboard | `Sensors.jsx`, `Patients.jsx`, and `PatientDetails.jsx` display the API's temperature, heart rate, and SpO2 fields; patient-detail charts and summaries consume measurement values. | UI behavior depends on the existing response shape. Dashboard login/token support is not implemented; no dashboard change is included in this task. |
| Tests | `tests/test_encryption.py` uses synthetic data and prints the sample payload and ciphertext. | It does not test database persistence, API responses, migrations, key loss, or existing-record preservation. Its payload is synthetic, not a production measurement. |

No evidence was found in the inspected API that sensor measurements are
written to application log messages. Firmware serial logging is explicit.
General infrastructure access logs, reverse-proxy logs, database logs, crash
dumps, and backups were not audited here and must be reviewed separately.

## 2. Existing encryption and key management

`blockchain/encryption.py` wraps `cryptography`'s `AESGCM`:

- It requires a 32-byte key (AES-256).
- It generates a fresh 12-byte nonce with `os.urandom` for every encryption.
- `AESGCM.encrypt` returns ciphertext with the 16-byte GCM authentication tag
  appended. The helper Base64-encodes the nonce and the combined ciphertext/tag
  into JSON-compatible strings.
- Decryption authenticates before returning plaintext; modified ciphertext,
  nonce, or associated data fails authentication.
- The helper supports associated data, but current API call sites do not pass
  any. Current JSON blobs contain `nonce` and `ciphertext`, but no key ID or
  explicit format version.

`blockchain/key_manager.py` reads a Base64-encoded key from the relative path
`aes.key`; if the file is absent, it generates a replacement and writes it
with mode `0600`. The API creates/loads this key when importing its module.
This is insufficient key lifecycle management for long-lived encrypted
records:

- Losing the key makes historical ciphertext unrecoverable.
- Automatic key generation after key loss can make the service appear
  initialized while all old ciphertext fails authentication.
- A single key and envelope without a key identifier do not support
  controlled rotation.
- The file's relative path makes behavior depend on process working directory.
- Restrictive mode in this working copy does not establish protected backups,
  deployment secret storage, rotation, or recovery.

The proposed code must fail closed if an encrypted row needs a key that is
missing or invalid. It must never silently use plaintext fallback after the
cutover or generate a new key as a substitute for the missing historical key.
Key loading/creation semantics should be separated: explicit provisioning
may create a new key before data is encrypted; production reads of existing
ciphertext must require the referenced key.

## 3. Target database representation

Add a nullable `sensor_readings.encrypted_measurements` `Text` column in the
expand phase. Store one JSON envelope per row, for example:

```json
{
  "version": 1,
  "algorithm": "AES-256-GCM",
  "key_id": "managed-key-identifier",
  "nonce": "base64-encoded-12-byte-nonce",
  "ciphertext": "base64-encoded-ciphertext-and-16-byte-tag"
}
```

The ciphertext plaintext is canonical JSON with explicit nullable values,
for example `{"temperature":36.5,"heart_rate":72,"spo2":98.0}`. Keep
`patient_id`, `device_id`, `actor_id`, `recorded_at`,
`blockchain_transaction_id`, and row identity as separately queryable
metadata. Those fields may themselves be sensitive identifiers; encryption
of measurement values does not protect them.

Use AES-GCM associated data to bind ciphertext to its intended record. Define
a stable, documented, versioned byte encoding using immutable row metadata
(at minimum a format/domain label and the patient/device/actor identifiers and
recorded timestamp). The exact encoding must be fixed in tests before release.
Any metadata change covered by AAD must re-encrypt the payload in the same
transaction. Never include secret key material in the envelope or AAD.

After verification and contract migration, the target table should no longer
contain `temperature`, `heart_rate`, `spo2`, `encrypted_temperature`, or
`encrypted_heart_rate`. This makes accidental plaintext reads or legacy
fallbacks structurally unavailable. Use the existing metadata fields for
filtering and ordering. The encrypted envelope stays a portable `Text`
representation across SQLite and PostgreSQL; do not rely on vendor-specific
JSON encryption, binary operators, or database extensions.

## 4. Proposed staged migration and rollout

The repository has two separate histories: PostgreSQL production revisions
under `migrations/` currently end at `b7e8f9012c34`; SQLite revisions under
`migrations_sqlite/` currently end at `sql0003recon`. Existing migrations
`7b2c9d1e4f60` and `sql0002temp` add nullable encrypted-temperature columns
and relax the plaintext temperature nullability, but do not backfill data.
`a6d7e8f91234` / `sql0003recon` add heart-rate and SpO2 fields. Do not edit
these historical revisions.

### Phase 0 — prerequisites and approval

1. Select the key custody mechanism and a stable key-ID contract. A managed
   secret/KMS service is preferable for deployment; a protected local key file
   may remain a development-only provider.
2. Locate and validate the currently used AES key and any backups without
   printing or copying key contents into reports. Confirm whether legacy
   encrypted values use that key and prove a backup restore in a disposable
   environment.
3. Inventory row counts, null combinations, and disagreements between
   plaintext fields and legacy encrypted temperature/heart-rate fields.
   Report counts/row identifiers only through a restricted operational
   process; do not log measurement values.
4. Take a consistent, encrypted, access-controlled database backup and a
   separately protected key backup. Verify restore before proceeding.
5. Schedule a maintenance window and stop sensor writes. Do not run this plan
   against any database until explicitly approved.

### Phase 1 — additive schema and compatible code

1. Add a **new** forward revision on each migration track adding only nullable
   `encrypted_measurements Text`. The SQLite path should use Alembic batch
   operations where needed. No backfill or secret access belongs in a DDL
   migration.
2. Deploy a release that understands the new envelope and legacy records. For
   new writes, encrypt all provided measurement fields together. During the
   maintenance cutover, write no measurements to old plaintext columns; leave
   those old columns present but nullable until verification completes.
3. For reads during transition, decrypt `encrypted_measurements` first; legacy
   field decryption/plaintext fallback may be used only for rows explicitly
   identified as not yet backfilled. Do not interpret invalid ciphertext as a
   reason to fall back to plaintext.
4. Ensure no old application process remains active. An old binary would
   resume plaintext writes, so this rollout is not safe for mixed old/new
   writers. If uninterrupted rolling deployment is required, stop and approve
   a separately designed compatibility protocol.

### Phase 2 — controlled backfill

Use a reviewed, resumable application-level maintenance command, not Alembic
Python migration code, to encrypt existing rows. It must:

1. Read each row in bounded batches and preserve its primary key and all
   metadata.
2. Build the new payload from the legacy plaintext values, including SpO2.
   Where a legacy encrypted temperature or heart-rate value exists, decrypt
   and compare it with the corresponding plaintext value first. Abort and
   report row identifiers on disagreement or authentication/decode failure;
   never silently choose one representation.
3. Encrypt all non-null measurements into the new envelope using the selected
   key ID and associated data. Preserve `NULL` exactly as `NULL`; do not
   manufacture readings or clinical defaults.
4. Commit progress in bounded transactions so it can resume safely. A row is
   complete only when its ciphertext has been written and decrypted/verified
   against its pre-encryption values in the same controlled process.
5. Produce aggregate evidence only: total rows, encrypted rows, rows with all
   measurements null, discrepancies, failures, and completed batches. Never
   include plaintext, keys, or ciphertext blobs in ordinary logs.

### Phase 3 — verify and cut over reads

1. Compare pre/post row counts and stable row IDs; ensure no sensor reading or
   timestamp/metadata row was deleted or duplicated.
2. In a separate validation pass, decrypt each new envelope and compare every
   measurement (including `NULL`s) to the protected pre-migration snapshot.
   Check GCM authentication and AAD binding.
3. Confirm every row is accounted for and there are no unresolved mismatches.
   Do not drop legacy columns while any row lacks a verified envelope.
4. Deploy code that reads measurements only from `encrypted_measurements`.
   The central decrypt/serialize helper must be used by authorized patient,
   sensor-reading, and dashboard-summary code. It must not expose ciphertext
   as a success-shaped response or substitute zero/null for corrupt data.

### Phase 4 — contract schema

After explicit approval and a successful backup/restore and verification
report, create a later revision on **both** migration histories that drops
the plaintext and legacy per-field ciphertext columns. For SQLite, use a
tested batch table rebuild; for PostgreSQL, use supported `ALTER TABLE` drops.
Keep this contract step separate from the additive revision so it can be
reviewed and delayed.

The contract downgrade must refuse to discard encrypted measurement envelopes.
Do not implement an automatic downgrade that decrypts data into plaintext.
Rolling back the application to a pre-encryption binary after cutover is not
supported; recover by rolling forward or restoring a pre-change backup under
the approved recovery process.

## 5. Authorized read behavior

API request handlers should retrieve metadata and encrypted envelopes, then
call one typed service function that:

1. checks the envelope version, algorithm, and key ID;
2. loads exactly the referenced key from the configured key provider;
3. validates nonce/ciphertext encoding and decrypts with the specified AAD;
4. validates the JSON shape and numeric/null types;
5. returns a typed in-memory value object only after authentication succeeds.

Patient and sensor endpoints may serialize plaintext measurements only after
the existing API authentication/authorization layer has authorized the
request. The existing broad worker read scope remains an independent privacy
issue: implement patient-level access policy before treating “authorized API
response” as sufficient access control. The dashboard should continue to
receive the existing field names if desired, but its API client first needs
login/token support. The dashboard must not receive keys or ciphertext-based
decryption responsibility.

Dashboard-summary computations that need temperature must use the same
service and authorization policy. Any GCM tag failure, missing key, unknown
version, malformed envelope, or AAD mismatch must fail the request safely and
emit a redacted operational error; it must never fall back to legacy plaintext
after cutover. Whether one corrupt row should fail a list response or produce
a per-row explicit error is an API contract decision requiring approval. Do
not silently hide the row or report a misleading aggregate.

## 6. Nonce, tag, key rotation, and failure handling

- **Nonce/IV:** retain a fresh cryptographically random 96-bit nonce for every
  encryption under a given key. Never reuse a nonce with the same key. Add
  uniqueness-oriented tests over a large sample as a regression check, while
  recognizing that a test cannot prove collision impossibility. For very high
  volume, review an approved nonce allocation strategy and per-key usage
  limits.
- **Authentication tag:** preserve the GCM tag returned as part of the
  ciphertext bytes; the library currently appends a 128-bit tag. Do not split
  or omit it. Reject any authentication failure.
- **Key IDs and rotation:** envelope key IDs are identifiers, not secrets.
  Keep old keys available until all rows and backups referencing them have
  been re-encrypted or retired under an approved retention policy. Rotate by
  reading/decrypting with the old key and re-encrypting with a fresh nonce and
  new key ID, verifying before updating each row. Do not overwrite the old key
  in place. Maintain separately protected backups and a tested restore path.
  Legacy blockchain payloads have no key ID and are covered by the same key.
  Keep that legacy key while such transactions remain in the active ledger or
  recoverable snapshots; ledger re-encryption would alter chain commitments
  and signatures and needs its own explicitly approved process.
- **Missing/wrong key:** fail closed and raise an operationally actionable,
  redacted error. Do not generate a replacement key during reads or continue
  with plaintext. Alert operators without including measurements, tokens,
  key bytes, or ciphertext.
- **Corrupt/modified ciphertext:** AES-GCM authentication failure is a data
  integrity incident. Reject the reading and do not fallback; preserve the
  original envelope for investigation in controlled storage. Do not return
  fabricated values or mark the dashboard healthy.
- **AAD:** use stable metadata binding and version it. AAD changes make old
  ciphertext undecryptable unless re-encrypted with the new associated data.
- **Backups:** database and keys are a coupled recovery set. Protect and test
  them independently; a database backup without the referenced keys is not
  recoverable, and keys alone do not restore data.

## 7. SQLite and PostgreSQL compatibility

- Both tracks should use additive nullable `Text` columns and a text JSON
  envelope with Base64 fields. This avoids dialect-specific binary/JSON
  encryption behavior.
- Keep revisions separate: add one new revision based on the production head
  and one based on the SQLite head. Do not reuse revision identifiers or
  rewrite the existing chains.
- SQLite schema contraction may rebuild `sensor_readings`; test foreign keys,
  indexes, row IDs, constraints, and all metadata after the batch operation.
- PostgreSQL can drop columns with `ALTER TABLE`, but lock duration and table
  size must be assessed on a disposable PostgreSQL instance and then planned
  for the real deployment. No production PostgreSQL behavior is authorized
  or verified by this proposal.
- Keep timestamps, null handling, decimal normalization, JSON serialization,
  and AAD encoding deterministic and equivalent in both databases. SQLite
  does not enforce timezone-aware `DateTime` consistently; normalize timestamps
  in application code before AAD construction.
- The encryption/backfill process runs through the application key provider
  and SQLAlchemy, not direct dialect-specific encryption SQL. Test all schema
  and backfill steps separately on fresh disposable SQLite and PostgreSQL
  databases before approval for any existing installation.
- Existing model/migration column discrepancies and SQLite migration behavior
  should be checked in regression tests for each new revision. Do not infer
  PostgreSQL compatibility merely from SQLite results.

## 8. Dashboard and firmware changes required later

No dashboard or firmware files are changed by this plan.

### Dashboard

- Retain current API response field names for compatibility, but only return
  them after authenticated server-side decryption and authorization.
- Add the missing dashboard login/token lifecycle before protected endpoints
  are consumed.
- Handle null measurements and decryption/API errors explicitly; patient-detail
  rendering currently performs numeric formatting and aggregate operations
  that need null/empty guards.
- Do not store encryption keys or decrypt sensor payloads in the browser.

### Firmware

- The firmware sends raw readings to the API; server-side AES-GCM encryption
  remains the trusted storage boundary. Do not embed the database AES key in
  firmware.
- Add the new device-authentication contract only through a separately
  reviewed firmware task. Use TLS with certificate validation; the current
  sketch uses HTTP and is incompatible with a secure deployment.
- Remove serial output of measurements and serialized request bodies.
- Continue to treat hardware mapping and device provisioning as unverified
  until tested on the actual board/sensors.

## 9. Proposed regression tests and acceptance criteria

The following are proposed, not executed:

1. **Migration preservation:** on disposable SQLite and PostgreSQL databases,
   seed rows covering temperature-only, heart-rate-only, SpO2-only,
   combinations, and all-null optional values. Record IDs, metadata, and exact
   measurements; run expand/backfill; verify unchanged row count, IDs,
   metadata, and decrypted values.
2. **No plaintext persistence:** after the final contract schema, assert the
   plaintext and legacy ciphertext columns do not exist. Submit synthetic
   measurements through authenticated device ingestion, query the raw row,
   and verify all measurements exist only in the envelope. Confirm test
   sentinel values do not occur in the database's stored measurement envelope
   bytes. Do not print the sentinel values.
3. **Authorized API reads:** create encrypted rows; assert authorized patient
   and sensor endpoints return the compatible temperature, heart-rate, and
   SpO2 response fields. Assert unauthenticated/unauthorized requests remain
   denied and that worker scope is enforced as designed.
4. **Tampering/AAD:** flip bits in nonce/ciphertext, change tag, alter bound
   metadata, use malformed Base64/JSON, and unknown envelope versions. Every
   case must fail authentication/decode and must not return plaintext fallback
   or a success-shaped response.
5. **Key failures and rotation:** missing key, wrong key, and retired key
   must fail closed; rotation must preserve decrypted values, update the key
   ID, use a fresh nonce, and retain old-key ability until verification and
   backup retention requirements are met.
6. **Nonce/tag format:** assert nonce decodes to 12 bytes, ciphertext includes
   at least the 16-byte tag, and repeated encryption does not reuse a nonce
   under the same test key.
7. **Write-path coverage:** verify new sensor POST no longer returns
   measurements unless the API response policy explicitly retains them;
   if it does, verify only authenticated device acknowledgements contain
   non-clinical identifiers and no values. Verify event and ledger payloads
   include all intended fields, including SpO2 if retained there.
8. **Downgrade safeguard:** attempt contract downgrade with encrypted rows and
   assert it refuses without changing data or schema. Test empty-schema
   downgrade only on a fresh disposable database.
9. **Logging:** capture API and firmware-related application logs during
   success and failure; assert they contain no measurement values, keys, or
   ciphertext envelopes.

Acceptance requires all migrations on both tracks to reach their expected
heads on disposable databases; backfill verification with zero unresolved
rows; no plaintext measurement columns or writes after contract; successful
authorized decryption; fail-closed tamper/key errors; preserved records;
tested restore and key rotation procedures; and a reviewed dashboard/device
client plan. This does not constitute certification or regulatory compliance.

## 10. Risks and decisions requiring approval

1. **Key custody:** approve the production key provider, key IDs, access
   controls, backup, restore, and rotation owner. The current local `aes.key`
   behavior is not sufficient for production.
2. **Maintenance window:** approve a write pause / no mixed-version writers.
   A rolling old/new deployment could reintroduce plaintext writes.
3. **Backfill conflict policy:** approve manual review of any row whose legacy
   encrypted value disagrees with plaintext. The plan intentionally aborts
   instead of choosing silently.
4. **Target envelope and AAD:** approve the versioned format, inclusion of
   SpO2 and null semantics, and immutable metadata used as associated data.
5. **Response policy:** decide whether authenticated APIs continue returning
   plaintext values, and whether a corrupt row fails an entire list response
   or is represented with an explicit error. No default should hide failures.
6. **Schema contraction and rollback:** approve a separately scheduled,
   forward-only contract migration after verified backup/backfill. Downgrade
   must not silently restore plaintext.
7. **Patient access policy:** define patient-level/role-level authorization;
   current authentication does not scope worker reads to individual patients.
8. **Client work:** approve separate dashboard login integration and firmware
   TLS/device-credential/logging work. Neither client is updated here.
9. **Existing storage and backups:** authorize an inventory/backup audit and
   any handling of current local key files or database contents. No existing
   database or key was inspected or modified for this planning task.
