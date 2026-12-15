# Recovery Database Audit — Task B

**Date:** 2026-11-20  
**Scope:** Compare all current Alembic revisions with current SQLAlchemy metadata; test fresh SQLite schema creation, migration upgrade/downgrade behavior, and autoincrement behavior.  
**Safety (initial audit):** No application source or migration file was changed during the initial audit. No dependency was installed. No existing or production database was opened. All initial probe databases were newly created under `/tmp` and intentionally left in place.

The audit below records the original pre-remediation findings. The follow-up at the end records the approved split migration strategy and supersedes its original pending remediation proposal.

## Summary

| Check | Result |
|---|---|
| Revision graph | Linear: `4effe3a93464` → `7b2c9d1e4f60` → `a6d7e8f91234` |
| `Base.metadata.create_all()` on a new SQLite database | Pass; all six tables created |
| ORM-style generated primary keys after `create_all()` | Pass for all six tables |
| Full migration upgrade on new SQLite database | **Fail** at `7b2c9d1e4f60` |
| Baseline revision `4effe3a93464` on new SQLite database | Pass for DDL; **all six tested generated-ID inserts fail** |
| `a6d7e8f91234` upgrade from an independently staged `7b2c9d1e4f60` SQLite fixture | Pass |
| `a6d7e8f91234` downgrade to `7b2c9d1e4f60` in that disposable fixture | Pass structurally; field data is dropped |
| Full downgrade from head to `4effe3a93464` on disposable SQLite | **Fail** at `7b2c9d1e4f60`, after the `a6d7e8f91234` downgrade had already taken effect |
| PostgreSQL migration behavior | Not tested; no PostgreSQL instance was used |

The full SQLite upgrade failure prevents validating the entire revision chain as-is. The targeted `a6d7e8f91234` test used a manually staged disposable database matching the expected parent revision. It does not demonstrate that the complete chain can reach that revision.

## Audited files and setup

Read:

- `RECOVERY_AUDIT.md`
- `migrations/versions/4effe3a93464_create_healthcare_schema.py`
- `migrations/versions/7b2c9d1e4f60_add_encrypted_temperature.py`
- `migrations/versions/a6d7e8f91234_reconcile_recovered_schema.py`
- `migrations/env.py`
- `models/healthcare.py`
- `config/database.py`

The current checkout has Alembic `1.20.1`; Python's SQLite reports `3.45.1`. There is no root `alembic.ini`. For isolation, the migration tests used programmatic `alembic.config.Config()` with `script_location` set to this checkout and the URL set to a unique, newly named `/tmp` SQLite file. The child process's `DATABASE_URL` was explicitly set to that same disposable file; the inherited `DATABASE_URL` was removed before starting it. No default project database URL was used for migration tests.

## Schema comparison

### Column types, primary keys, nullability, and defaults

The baseline migration creates six tables. Unless otherwise stated, baseline columns have the same names, string lengths, numeric precision, nullability, and SQL types as the current models. Relevant details and differences follow.

| Table / column(s) | Migration history | Current model | Difference / observation |
|---|---|---|---|
| `healthcare_workers.id` | `BIGINT` PK, autoincrement | `INTEGER` PK, autoincrement | Type mismatch. |
| `healthcare_workers.actor_id`, `role` | `VARCHAR(100)` / `VARCHAR(50)`, not null | Same | No type/nullability difference. |
| `healthcare_workers.authorized` | `BOOLEAN NOT NULL`, no DB default | `BOOLEAN NOT NULL`, Python-side default `True` | ORM inserts receive the Python default; direct SQL inserts do not. |
| `healthcare_workers.created_at` | `DATETIME NOT NULL`, no DB default | timezone-aware `DateTime`, Python-side `datetime.utcnow` default | No database/server default; application default is not represented in migration DDL. SQLite does not preserve timezone metadata. |
| `healthcare_workers.username` | Added nullable in `a6`; backfilled from `actor_id`; made not null; unique constraint and unique index | `VARCHAR(100) NOT NULL`, unique indexed column | Final shape enforces uniqueness twice in migration, unlike model metadata. |
| `healthcare_workers.password_hash` | Added nullable in `a6` | Nullable `TEXT` | Aligned in type/nullability. |
| `healthcare_workers.totp_secret_encrypted` | Added nullable in `a6` | Nullable `TEXT` | Aligned in type/nullability. The migration does not encrypt this value; it only adds a text column. |
| `healthcare_workers.totp_enabled` | Added `BOOLEAN NOT NULL DEFAULT false` in `a6` | `BOOLEAN NOT NULL`, Python-side default `False`, no server default | Server-default mismatch; SQLite reflected the migration default as `0`. |
| `healthcare_workers.last_totp_counter` | Added nullable `BIGINT` in `a6` | Nullable `BigInteger` | Aligned. |
| `patients.id` | `BIGINT` PK | `BigInteger` with SQLite `Integer` variant | Matches intended PostgreSQL type; differs from the migration on SQLite, where the model emits `INTEGER`. |
| `patients.patient_id`, `created_at` | `VARCHAR(50) NOT NULL`; `DATETIME NOT NULL`, no DB default | Same columns; `created_at` has Python-side default | Application-only default difference for `created_at`. |
| `devices.id` | `BIGINT` PK | `INTEGER` PK | Type mismatch. |
| `devices.device_id`, `device_type` | `VARCHAR(100) NOT NULL` | Same | Aligned. |
| `devices.authorized` | `BOOLEAN NOT NULL`, no DB default | Inferred `BOOLEAN NOT NULL`, Python-side default `True` | Application-only default difference. |
| `devices.created_at` | `DATETIME NOT NULL`, no DB default | Timezone-aware `DateTime`, Python-side default | Application-only default difference; SQLite timezone limitation applies. |
| `sensor_readings.id` | `BIGINT` PK | `INTEGER` PK | Type mismatch. |
| `sensor_readings.patient_id` | `VARCHAR(50) NOT NULL`, FK to `patients.patient_id` | Same column and FK | Aligned. |
| `sensor_readings.device_id`, `actor_id` | `VARCHAR(100) NOT NULL` | Same | Aligned. Neither has a foreign key to `devices` or `healthcare_workers` in the model or migration. |
| `sensor_readings.temperature` | Initially `NUMERIC(5,2) NOT NULL`; `7b2c9d1e4f60` makes it nullable | Nullable `Numeric(5,2)` | Final nullability aligns; the change is not SQLite-compatible as currently authored. |
| `sensor_readings.recorded_at` | `DATETIME NOT NULL` | Timezone-aware `DateTime NOT NULL` | Type family/nullability align; timezone representation is backend-dependent. |
| `sensor_readings.blockchain_transaction_id` | Nullable `VARCHAR(100)` | Same | Aligned. No FK to `blockchain_transactions`. |
| `sensor_readings.created_at` | `DATETIME NOT NULL`, no DB default | Timezone-aware `DateTime`, Python-side default | Application-only default difference. |
| `sensor_readings.encrypted_temperature` | Added nullable `TEXT` in `7b2c9d1e4f60` | Nullable `TEXT` | Aligned at head. |
| `sensor_readings.heart_rate` | Added nullable `INTEGER` in `a6` | Nullable `Integer` | Aligned. |
| `sensor_readings.encrypted_heart_rate` | Added nullable `TEXT` in `a6` | Nullable `TEXT` | Aligned. |
| `sensor_readings.spo2` | Added nullable `NUMERIC(5,2)` in `a6` | Nullable `Numeric(5,2)` | Aligned. |
| `security_events.id` | `BIGINT` PK | `INTEGER` PK | Type mismatch. |
| `security_events.event_type`, `status`, `actor_id`, `device_id` | String columns not null, same lengths as model | Same | Aligned. |
| `security_events.patient_id`, `blockchain_transaction_id` | Nullable strings, same lengths as model | Same | Aligned. Neither column is a foreign key. |
| `security_events.created_at` | `DATETIME NOT NULL`, no DB default | Timezone-aware `DateTime`, Python-side default | Application-only default difference. |
| `blockchain_transactions.id` | `BIGINT` PK | `INTEGER` PK | Type mismatch. |
| `blockchain_transactions.transaction_id`, `transaction_type`, `transaction_hash` | `VARCHAR(100/100/128) NOT NULL` | Same | Aligned. |
| `blockchain_transactions.block_index`, `block_hash` | Nullable `INTEGER` / `VARCHAR(128)` | Same | Aligned. |
| `blockchain_transactions.created_at` | `DATETIME NOT NULL`, no DB default | Timezone-aware `DateTime`, Python-side default | Application-only default difference. |

All six models use Python-side `created_at` defaults; the migrations do not establish database-side defaults for those columns. Likewise, `authorized` has a Python-side model default but no migration server default. `totp_enabled` is the exception: the `a6` migration leaves a persistent server default of false, while the model has only a client-side default.

### Indexes, uniqueness, primary keys, and foreign keys

- The migrations and models agree on the baseline primary-key *columns*, but not on the integer SQL types noted above.
- The unique indexed identifiers match for `healthcare_workers.actor_id`, `patients.patient_id`, `devices.device_id`, and `blockchain_transactions.transaction_id`.
- Non-unique sensor indexes match on `patient_id`, `device_id`, `actor_id`, `recorded_at`, and `blockchain_transaction_id`.
- Non-unique security-event indexes match on `event_type`, `status`, `actor_id`, `device_id`, `patient_id`, and `blockchain_transaction_id`.
- The only declared foreign key in the current model/schema is `sensor_readings.patient_id → patients.patient_id`; that FK matched in reflection.
- `Patient.sensor_readings` uses ORM `cascade="all, delete-orphan"`. This is not a database `ON DELETE CASCADE` constraint and is not present in the migrations.
- In `a6d7e8f91234`, `username` gets both a named `UNIQUE` constraint (`uq_healthcare_workers_username`) and a unique index (`ix_healthcare_workers_username`). The model's `unique=True, index=True` maps to a unique index. SQLite reflected both schema objects, and Alembic metadata comparison proposed removing the unique constraint. The extra constraint is redundant and creates schema drift.

No separate role, worker, device, patient, or blockchain-transaction foreign keys exist. The model relationship between patient and readings does not establish additional database constraints.

## Migration review

### `4effe3a93464`

- Creates the six original tables and their declared indexes/FK.
- Declares every table `id` as `BIGINT` with autoincrement.
- On the tested SQLite 3.45.1, the DDL succeeds, but `BIGINT PRIMARY KEY` does not alias SQLite's `INTEGER PRIMARY KEY` rowid. Inserts that omit `id` fail with `NOT NULL constraint failed`.
- The downgrade drops all six tables and their contents. It is necessarily destructive if used on a populated database.

### `7b2c9d1e4f60`

- Adds nullable `encrypted_temperature`, then uses `op.alter_column` to make `temperature` nullable.
- On SQLite 3.45.1, the alter emits `ALTER TABLE sensor_readings ALTER COLUMN temperature DROP NOT NULL`, which SQLite rejects. This blocks a fresh migration chain at this revision.
- The downgrade first attempts to make `temperature` non-null, then drops `encrypted_temperature`. The same SQLite syntax limitation applies. On a database where the alter is supported, the downgrade can still fail if any reading has `temperature IS NULL`; dropping `encrypted_temperature` also removes the encrypted field data.

### `a6d7e8f91234`

- Adds worker login/TOTP columns and nullable sensor heart-rate/encrypted-heart-rate/SpO2 columns.
- It temporarily adds `username` nullable, fills null values from unique `actor_id`, and sets it non-null. Given the existing non-null, unique `actor_id`, this backfill is deterministic for the baseline schema.
- It creates redundant uniqueness enforcement for `username` as described above.
- `totp_enabled` gets a persistent database default false; the model has only an ORM-side default.
- Its `downgrade()` drops `username`, `password_hash`, TOTP secret/enabled/counter, `heart_rate`, `encrypted_heart_rate`, and `spo2`. This is explicitly data-destructive for any values written to those columns after upgrade. The disposable test demonstrated this loss.
- The migration does not change primary-key types, leaving the baseline SQLite autoincrement problem intact.
- A targeted upgrade from a manually staged parent-revision SQLite fixture succeeded. Its downgrade back to `7b2c9d1e4f60` also succeeded. After re-upgrade, `username` was reseeded from `actor_id`, but password/TOTP data and sensor optionals remained null/lost.

## Disposable-database test procedure and exact outcomes

No Alembic configuration file exists at the project root. The tests used the installed project interpreter and programmatic Alembic configuration. Test paths were newly generated UUID filenames under `/tmp`; the test scripts refused to use a path that already existed. They set an explicit disposable `DATABASE_URL` for each subprocess and removed any inherited value before launching the migration process.

Commands / operations executed:

1. `cd /home/ian/healthcare-recovery/working-copy && .venv/bin/python -m alembic --version`  
   Result: `alembic 1.20.1`.
2. `command.upgrade(cfg, "head")` where `cfg` was an in-memory Alembic `Config` with this checkout's `migrations` directory and a newly generated SQLite file URL.  
   Result: failed at `7b2c9d1e4f60_add_encrypted_temperature.py: op.alter_column`, SQLite error `near "ALTER": syntax error`; attempted SQL: `ALTER TABLE sensor_readings ALTER COLUMN temperature DROP NOT NULL`.
3. `command.upgrade(cfg, "4effe3a93464")` against a separate fresh disposable SQLite file.  
   Result: passed. Six generated-ID insert probes (patients, healthcare workers, devices, sensor readings, security events, blockchain transactions) all failed with `NOT NULL constraint failed: <table>.id`.
4. `Base.metadata.create_all(bind=engine)` against a different fresh disposable SQLite file, then generated-ID inserts for the same six model tables.  
   Result: creation and all six inserts passed. The SQLite primary-key columns were reflected as `INTEGER`.
5. To isolate `a6d7e8f91234`, a new disposable SQLite DB was migrated to `4effe3a93464`; its sensor table was rebuilt to the expected pre-`a6` shape (nullable temperature and `encrypted_temperature` present), then `alembic_version` was set to `7b2c9d1e4f60`. `command.upgrade(cfg, "head")` was run.  
   Result: passed; current revision became `a6d7e8f91234`. Reflection confirmed both the username unique constraint and unique index.
6. On that same disposable DB, representative worker authentication/TOTP data and sensor optional-column data were inserted. `command.downgrade(cfg, "7b2c9d1e4f60")` passed. Core worker/reading values survived, but the added columns and their values were removed. Re-upgrade passed; the backfilled username returned as actor ID while password/TOTP and sensor optional values were null.
7. `command.downgrade(cfg, "4effe3a93464")` was then attempted from head on that disposable DB.  
   Result: failed at the `7b2c9d1e4f60` SQLite `ALTER COLUMN` operation. The preceding `a6` downgrade had already applied: revision remained `7b2c9d1e4f60`, worker auth/TOTP columns were gone, while sensor `encrypted_temperature` remained.
8. `alembic.autogenerate.compare_metadata(MigrationContext.configure(conn), Base.metadata)` was run against the disposable baseline and staged-head databases.  
   Result: baseline comparison reported the expected later columns, temperature nullability difference, and ID type differences. Staged-head comparison reported ID type differences and proposed removal of the extra username unique constraint.

Disposable database files intentionally left in place:

- `/tmp/healthcare_schema_audit_bd598b4246c242dc882f33a674c638bc_migrated.sqlite` — failed fresh full-chain attempt
- `/tmp/healthcare_schema_audit_57ba5937b7eb476f8de361afd4896ce8_metadata.sqlite` — model `create_all()` and inserts
- `/tmp/healthcare_schema_audit_b2a0be6a6be547f2a6b15cfd58b6035b_base.sqlite` — baseline revision/autoincrement probes
- `/tmp/healthcare_schema_audit_013bbac6939949fda442df565b40891a_reconcile.sqlite` — staged-parent `a6` upgrade/downgrade and partial full downgrade

## Failures and unresolved questions

- The full Alembic chain does not currently upgrade a fresh SQLite DB because `7b2c9d1e4f60` uses unsupported SQLite alter syntax.
- The baseline migration's `BIGINT` primary keys prevent generated integer IDs on SQLite. The current model metadata instead produces working SQLite `INTEGER` IDs (with an explicit variant only for `Patient`).
- No PostgreSQL server was available or contacted. PostgreSQL DDL behavior, type-alter locking/availability, persistent defaults, and downgrade effects there remain unverified.
- The staged `a6` test validates only that revision's behavior given a compatible parent schema; it does not validate the actual `7b` migration.
- No review of any pre-existing database schema or Alembic version stamp was performed. No conclusion can be made about compatibility with a deployed/legacy database.
- The migration environment requires `DATABASE_URL` to be set explicitly for reproducible Alembic commands; because there is no `alembic.ini`, ordinary CLI behavior/setup is undocumented and unverified.

## Initial remediation proposal — superseded

1. Decide and document supported database engines and the intended integer PK policy. For SQLite compatibility, align migration PK declarations with SQLite's exact `INTEGER PRIMARY KEY` behavior while preserving the intended production type; review whether a new forward migration or a corrected historical migration is appropriate before changing history.
2. Replace the `7b2c9d1e4f60` nullable alteration with a backend-compatible migration strategy (SQLite batch table recreation or a dialect-aware approach), and define how downgrade handles rows with null plaintext temperature and encrypted payloads.
3. Remove duplicate username uniqueness enforcement in a reviewed forward migration or resolve it before the revision is used; align the TOTP server default with model metadata intentionally.
4. Decide whether downgrades that discard authentication/TOTP and sensor data are permitted. If retained, document the data loss and add precondition checks/backup guidance.
5. Add disposable SQLite migration tests for the full chain, populated-schema upgrade, generated PK inserts, uniqueness/backfill behavior, and downgrade preconditions. Add PostgreSQL migration tests only when a controlled disposable PostgreSQL service is explicitly available.
6. Before any real database migration, inspect a read-only schema/version snapshot, back up data, review the generated SQL, and obtain explicit approval. Do not apply any migration automatically.

## Remediation follow-up — approved SQLite track

The original revisions `4effe3a93464`, `7b2c9d1e4f60`, and `a6d7e8f91234` were not rewritten. Before editing, Local History metadata was found for the first two revisions at the deleted original project path, and equivalent copies exist under `reconstructed/`. This proves that the revisions predate the current recovery, but not whether any other installation has applied them. There is no Git metadata or working-copy database to establish deployment status. The user approved preserving those revisions and introducing a separate SQLite migration history.

### Changes made

- Updated `models/healthcare.py` so all six integer primary keys use `BigInteger` with an SQLite `Integer` variant. PostgreSQL type compilation remains `BIGINT`; SQLite compilation is `INTEGER`, which uses SQLite rowid autoincrement semantics.
- Added `server_default=false()` to the model's `totp_enabled` column to agree with the already-existing false server default on the production-track reconciliation migration. Other booleans/timestamps retain Python-side defaults intentionally; the migrations do not claim database-side defaults for them.
- Added `alembic.sqlite.ini` and `migrations_sqlite/` with distinct SQLite-only revisions:
  - `sql0001base` creates the base six-table schema with SQLite `INTEGER` primary keys.
  - `sql0002temp` adds nullable encrypted temperature and changes plaintext temperature nullability using Alembic batch table recreation.
  - `sql0003recon` adds worker credentials/TOTP fields and optional heart-rate/SpO2 fields, backfills usernames from actor IDs, and creates a single unique username index.
- The SQLite migration environment requires an explicit `SQLITE_DATABASE_URL` beginning with `sqlite:`; it does not read or fall back to `DATABASE_URL`.
- Added `b7e8f9012c34` after production-track head `a6d7e8f91234`. It drops only the redundant named username constraint and leaves the unique index in place. Its downgrade checks for worker auth/TOTP values and sensor values that older revisions would discard and refuses to continue if any exist.
- The SQLite-track downgrades similarly refuse to discard non-default worker/TOTP, optional sensor, encrypted-temperature, or nullable-temperature data. Dropping populated base tables is also refused.
- Added `tests/test_database_migrations.py` and documented the SQLite migration track and test command in `README.md`.

The SQLite and PostgreSQL migration tracks now have separate Alembic revision IDs and configs. A database stamped using the original production-track revision IDs is **not automatically converted** to the SQLite track. It requires a separate reviewed migration procedure.

### Regression tests and exact commands

Focused migration suite:

```bash
cd /home/ian/healthcare-recovery/working-copy
PYTHONPATH=. .venv/bin/python -m unittest tests.test_database_migrations -v
```

Result: **9 tests passed**. They verify fresh SQLite upgrade to `sql0003recon`, schema equality with SQLAlchemy metadata, SQLite/PostgreSQL primary-key type compilation, generated primary keys for all six tables, reading preservation through the nullable-temperature batch migration, worker username backfill and uniqueness, safe core-row downgrade, refusal to drop auth/TOTP/sensor data, and the production-track forward constraint cleanup/guard on a disposable SQLite fixture.

Full backend suite:

```bash
cd /home/ian/healthcare-recovery/working-copy
PYTHONPATH=. .venv/bin/python -m unittest discover -s tests -v
```

Result: **15 tests passed** (9 migration and 6 existing tests).

Alembic revision-graph inspection:

```text
alembic.sqlite.ini: heads=['sql0003recon'], revisions=3
production-track: heads=['b7e8f9012c34'], revisions=4
```

All automated migration tests use newly created files in `TemporaryDirectory`; test teardown removes only those test-owned temporary files. No pre-existing database path was used.

CLI-level fresh SQLite upgrade was also run with a unique, checked-new path:

```bash
SQLITE_DATABASE_URL=sqlite:////tmp/healthcare_sqlite_cli_ac22ac2519a241f6ae96a0a79d8b203b.sqlite \
  /home/ian/healthcare-recovery/working-copy/.venv/bin/python \
  -m alembic -c alembic.sqlite.ini upgrade head
```

Result: exit 0, head `sql0003recon`, and 7 tables total (six application tables plus `alembic_version`). That disposable database remains at the recorded path and was opened read-only for result verification.

### Test iteration failures recorded

- First focused run had 5 passes and one assertion failure because the test expected a different downgrade guard message. The guard correctly refused the downgrade; the assertion was corrected.
- The first test of the production-track forward revision used a minimal fixture that omitted `sensor_readings`; the downgrade guard correctly failed when its expected schema was absent. The disposable fixture was completed, and the test then passed.
- Subsequent focused runs passed with 7, then 8, and finally 9 tests as test coverage was added. The final focused and full-suite commands/results are above.
- The original pre-remediation test results at the start of this report remain evidence of the original chain's SQLite failure; the SQLite-only track is the approved workaround and does not change those historical revisions.

### PostgreSQL validation and remaining risks

- PostgreSQL DDL was **not run**. Although `docker` and PostgreSQL command-line tools are installed, access to the Docker daemon failed with `permission denied` for `/var/run/docker.sock`; no controlled PostgreSQL test service was available. No PostgreSQL endpoint or credentials were accessed.
- PostgreSQL `BIGINT` model type compilation is covered by a dialect-only assertion; this is not a PostgreSQL migration test and does not prove DDL execution, locking behavior, or downgrade behavior.
- `b7e8f9012c34`'s batch-based constraint cleanup and data guard passed against a disposable SQLite fixture, but the PostgreSQL dialect path remains unverified.
- An installation already stamped at `a6d7e8f91234` has the old unguarded downgrade until it upgrades to `b7e8f9012c34`. Operators must not downgrade such installations without first verifying/exporting the data the earlier revision drops. The recovered migration history is not production-ready or deployment-certified.
- The standard `migrations/` history still cannot be used for a fresh SQLite upgrade because its immutable `7b2c9d1e4f60` revision emits unsupported SQLite `ALTER COLUMN` syntax. Use the explicit SQLite history for new local/test SQLite databases.
- No migration was applied to an existing or production database. No dependencies were installed.
