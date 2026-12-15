# PostgreSQL Migration Validation

**Date:** 2026-11-20  
**Project:** `/home/ian/healthcare-recovery/working-copy`  
**Overall status:** **PASS — isolated validation scope only; not production certification**

This report supersedes the earlier PostgreSQL-unverified status in
`RECOVERY_DATABASE_AUDIT.md`. No production or pre-existing database was
connected to, modified, or migrated.

The original results below record validation through `b7e8f9012c34`. The
follow-up section records the later TOTP revisions and supersedes the original
revision-head and test-count summaries.

## Scope and preflight

The working copy contains the recovered application and all four production
migrations. The reconstructed copy was not needed for this validation. Neither
directory has Git metadata, so Git status/diff is unavailable.

| Item | Status | Evidence |
|---|---|---|
| Production revision graph | **PASS** | `4effe3a93464` → `7b2c9d1e4f60` → `a6d7e8f91234` → `b7e8f9012c34` → `c2f4a8d19e73` |
| Production head | **PASS** | `c2f4a8d19e73` |
| SQLite revision graph | **PASS** | `sql0001base` → `sql0002temp` → `sql0003recon` → `sql0004auth2fa`; head `sql0004auth2fa` |
| Production `alembic.ini` | **BLOCKED** | No `alembic.ini` exists in the working copy. Validation used an in-memory Alembic `Config` pointing to `migrations/`; the migration environment reads `DATABASE_URL`. No configuration file or default was changed. |
| Application database default | **PASS** | `config/database.py` defaults to `sqlite:///./healthcare_iomt.db`; `DATABASE_URL` was unset before validation. |
| SQLite migration URL | **PASS** | `migrations_sqlite/env.py` requires an explicit `SQLITE_DATABASE_URL` with a `sqlite:` scheme and does not fall back to `DATABASE_URL`. |
| Import-time initialization | **PASS** | Importing the current database module creates an SQLAlchemy engine but does not connect or create tables. `initialize_database()` is explicit and has no application startup call. |
| Git status | **NOT TESTED** | The working copy is not a Git repository. |

Python was 3.12.3, PostgreSQL 16.15, SQLAlchemy 2.1.9, Alembic 1.20.1, and
system psycopg2 2.9.9. The project virtual environment does not include
psycopg2; the already-installed system adapter was exposed through
`PYTHONPATH=/usr/lib/python3/dist-packages`. No dependencies were installed or
changed. `requirements.txt` does not declare a PostgreSQL DBAPI driver.

## Isolation and safety

The system also had an existing PostgreSQL cluster (`16/main`, port 5432).
A `pg_isready` status probe on the default local socket reported that it was
accepting connections; no authentication, SQL session, or database query was
opened, and that cluster was not used as a migration/test target. Docker daemon
access was denied, so Docker was not used and no permissions were changed.

PostgreSQL validation ran in a task-created private cluster under a unique
`/tmp/healthcare-pg-validation-*` directory. It used peer authentication for
local connections, SCRAM configured for host authentication, a unique Unix
socket directory, and `listen_addresses=''` (no TCP listener). Before the
migrations, the test verified the cluster data directory, local user, current
database, and disabled TCP listener. All databases were newly created inside
that cluster with `healthcare_migration_test_` names. The automated test
provisions the same kind of isolated cluster itself and runs only when
explicitly opted in.

The production migration environment imports `DATABASE_URL`; the test supplied
a URL for its private socket-backed cluster. No application-default or
production URL was used. No credentials were printed, and no secret-bearing
environment values were read into the report.

## Fresh migration and resulting schema

**Status: PASS.** The complete production chain upgraded a new PostgreSQL
database to `b7e8f9012c34`. `alembic_version` recorded that head. All six
application tables and the version table existed.

`compare_metadata(MigrationContext, Base.metadata)` returned an empty
difference list after upgrade. PostgreSQL reflected all six primary keys as
non-null `BIGINT` columns backed by generated sequences. The SQLite type
variant remains `INTEGER` for SQLite, as covered by the SQLite suite.

| Table | Schema checked |
|---|---|
| `patients` | `id BIGINT` PK; `patient_id VARCHAR(50)` NOT NULL with a unique index; `created_at TIMESTAMP WITH TIME ZONE` NOT NULL |
| `healthcare_workers` | `id BIGINT` PK; `actor_id VARCHAR(100)` NOT NULL with a unique index; `role VARCHAR(50)` NOT NULL; `authorized BOOLEAN` NOT NULL; `created_at TIMESTAMP WITH TIME ZONE` NOT NULL; `username VARCHAR(100)` NOT NULL with a unique index; nullable `password_hash TEXT`, `totp_secret_encrypted TEXT`, and `last_totp_counter BIGINT`; `totp_enabled BOOLEAN` NOT NULL with server default `false` |
| `devices` | `id BIGINT` PK; `device_id VARCHAR(100)` NOT NULL with a unique index; `device_type VARCHAR(100)` NOT NULL; `authorized BOOLEAN` NOT NULL; `created_at TIMESTAMP WITH TIME ZONE` NOT NULL |
| `sensor_readings` | `id BIGINT` PK; `patient_id VARCHAR(50)` NOT NULL and FK to `patients.patient_id`; `device_id VARCHAR(100)` and `actor_id VARCHAR(100)` NOT NULL; nullable `temperature NUMERIC(5,2)`, `encrypted_temperature TEXT`, `heart_rate INTEGER`, `encrypted_heart_rate TEXT`, `spo2 NUMERIC(5,2)`, and `blockchain_transaction_id VARCHAR(100)`; `recorded_at` and `created_at` NOT NULL timestamps with timezone support |
| `security_events` | `id BIGINT` PK; `event_type VARCHAR(100)`, `status VARCHAR(50)`, `actor_id VARCHAR(100)`, and `device_id VARCHAR(100)` NOT NULL; nullable `patient_id VARCHAR(50)` and `blockchain_transaction_id VARCHAR(100)`; `created_at TIMESTAMP WITH TIME ZONE` NOT NULL |
| `blockchain_transactions` | `id BIGINT` PK; `transaction_id VARCHAR(100)` NOT NULL with a unique index; `transaction_type VARCHAR(100)` and `transaction_hash VARCHAR(128)` NOT NULL; nullable `block_index INTEGER` and `block_hash VARCHAR(128)`; `created_at TIMESTAMP WITH TIME ZONE` NOT NULL |
| `alembic_version` | Present; `version_num` records `b7e8f9012c34` |

The final worker schema has no named
`uq_healthcare_workers_username` constraint. Its unique username index remains
and rejects duplicates. The other unique values (`actor_id`, patient ID, device
ID, transaction ID) are likewise enforced by unique indexes. Sensor readings
have the declared patient foreign key; the other model relationships are not
database foreign keys.

The only tested server default is `totp_enabled=false`, which matches the model
and migration. `authorized` and timestamps have Python-side model defaults but
no database server defaults; direct SQL writers must provide those values.
`created_at` uses the model's naive `datetime.utcnow` default. The suite emitted
Python's deprecation warning for that function; behavior with non-UTC database
session time zones was not tested.

## PostgreSQL behavior tested

All tests used synthetic values only.

| Check | Status | Result |
|---|---|---|
| Fresh full-chain upgrade and expected revision | **PASS** | Reached `b7e8f9012c34` |
| Tables, columns, PKs, indexes, unique constraints, FK, and defaults | **PASS** | Schema inspected; ORM metadata comparison had no differences |
| Generated IDs for all six tables | **PASS** | ORM inserts generated positive IDs; PostgreSQL sequences were present |
| Valid and invalid foreign keys | **PASS** | Valid sensor reading inserted; nonexistent patient reference raised `IntegrityError` |
| Username uniqueness | **PASS** | Duplicate username rejected by the retained unique index |
| TOTP default | **PASS** | Insert omitting `totp_enabled` received `false` |
| Existing row through temperature-nullability migration | **PASS** | Synthetic patient/sensor row and temperature survived `7b2c9d1e4f60`; encrypted temperature started NULL |
| Username backfill | **PASS** | A worker existing at the preceding revision received `username = actor_id` at `a6d7e8f91234` |
| Upgrade from simulated `a6d7e8f91234` | **PASS** | Upgrade to `b7e8f9012c34` removed the redundant named constraint and retained the unique index |
| Downgrade guard: password hash | **PASS** | Refused downgrade; head and synthetic hash remained |
| Downgrade guard: TOTP secret/enabled/counter | **PASS** | Refused downgrade |
| Downgrade guard: optional heart rate | **PASS** | Refused downgrade |
| Downgrade guard: NULL and encrypted temperature | **PASS** | Refused downgrade; encrypted value remained |
| Safe empty downgrade | **PASS** | Separate empty disposable database downgraded from head to base |
| Representative CRUD | **PASS** | Synthetic patient inserted, read, updated, and deleted; rows in all six application tables were readable |

The downgrade tests exercised PostgreSQL transaction behavior. Each unsafe
downgrade was attempted only in a separate disposable database and was checked
to leave the revision and protected values intact. The clean downgrade to base
also used its own disposable database.

The historical-state test simulated an installation at `a6d7e8f91234`; it did
not connect to an existing installation. Installations still at `a6` retain
the earlier downgrade behavior until they apply `b7e8f9012c34`.

## Test runs and reproduction

PostgreSQL-specific test, which starts a private temporary cluster and cleans
it up:

```bash
cd /home/ian/healthcare-recovery/working-copy
RUN_POSTGRESQL_MIGRATION_TESTS=1 \
  PYTHONPATH=/usr/lib/python3/dist-packages:. \
  .venv/bin/python -m unittest tests.test_postgresql_migrations -v
```

Result: **1 test passed** against PostgreSQL 16.15. The final run completed in
9.176 seconds; all PostgreSQL integration runs passed.

SQLite migration regression suite:

```bash
cd /home/ian/healthcare-recovery/working-copy
PYTHONPATH=. .venv/bin/python -m unittest tests.test_database_migrations -v
```

Result: **9 tests passed**.

Full backend suite:

```bash
cd /home/ian/healthcare-recovery/working-copy
PYTHONPATH=. .venv/bin/python -m unittest discover -s tests -v
```

Result: **15 tests passed, 1 opt-in PostgreSQL test skipped**. The PostgreSQL
test was run separately with its opt-in variable set. No test was silently
skipped; the default skip message explains the opt-in requirement.

Two initial attempts to run the SQLite test commands from the parent directory
failed with exit status 127 because `.venv/bin/python` was resolved relative to
the wrong directory. The commands above were rerun from the working copy and
passed; these were command-path errors, not test assertion failures.

## Follow-up validation — TOTP migration

The migration histories were later extended additively: PostgreSQL head is now
`c2f4a8d19e73` and the separate SQLite head is `sql0004auth2fa`. The production
TOTP revision adds encrypted-secret envelopes and shared challenge/rate-limit
tables. The SQLite revision contains the corresponding schema and a downgrade
guard. These revisions were not applied to any existing database.

The opt-in PostgreSQL test was rerun after the new revision:

```bash
cd /home/ian/healthcare-recovery/working-copy
RUN_POSTGRESQL_MIGRATION_TESTS=1 \
  PYTHONPATH=/usr/lib/python3/dist-packages:. \
  .venv/bin/python -m unittest tests.test_postgresql_migrations -v
```

Result: **1 test passed** against the test's own temporary PostgreSQL 16
cluster. The current schema comparison includes the new TOTP models, and a
downgrade attempt with active challenge/rate-limit state was refused without
removing that state. The cluster provisions a private data directory and Unix
socket, disables TCP listening, creates uniquely named test databases, and
removes only its own temporary resources.

The current full Python run was:

```bash
cd /home/ian/healthcare-recovery/working-copy
PYTHONPATH=. .venv/bin/python -m unittest discover -s tests -v
```

Result: **32 tests run, 31 passed, 1 opt-in PostgreSQL test skipped**. The
standalone TOTP API and SQLite migration tests passed; the opt-in PostgreSQL
test is listed separately above.

## Files changed

- `tests/test_postgresql_migrations.py` — opt-in PostgreSQL integration test
  that provisions and validates its own isolated temporary cluster.
- `README.md` — documents the PostgreSQL test command and driver/tool
  requirement.
- `POSTGRESQL_MIGRATION_VALIDATION.md` — this evidence report.

The original validation did not change application models, migrations,
dependency manifests, or historical revision files. No package was installed
during the follow-up validation.

## Cleanup, limitations, and next steps

**Cleanup status: PASS.** The automated test stops and removes its own
temporary cluster. The separately created manual test cluster was stopped and
removed after capturing results. The existing system cluster
`16/main` remains online and was not used or modified. No test
databases or temporary PostgreSQL cluster files from this task remain.

Remaining risks and follow-up:

1. The repository has no production `alembic.ini`; this validation used an
   in-memory configuration. Add or document a safe explicit production-track
   command in a separately reviewed change.
2. The project requirements do not declare a PostgreSQL driver. Decide which
   supported DBAPI driver to include before expecting a fresh environment to
   use PostgreSQL.
3. The naive `datetime.utcnow` model defaults should be reviewed for
   timezone-aware UTC behavior. No code change was made during this validation.
4. PostgreSQL 16.15 was tested locally; other PostgreSQL versions and
   deployment-specific locking, backup, permissions, and operational behavior
   were not tested.
5. No migration was run against an existing or production database. This
   evidence does not establish production readiness.
