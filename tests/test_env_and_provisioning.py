"""Tests for the env-file loader, secrets.h parsing and provisioning script.

The parsing tests need only the standard library. The provisioning test runs
scripts/provision_iomt.py against a temporary SQLite database.
"""
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from envfile import (  # noqa: E402
    merge_device_credentials, parse_env_text, parse_secrets_h, write_env_value,
)

TOKEN = "t" * 48


class EnvFileTests(unittest.TestCase):
    def test_json_values_survive_unquoted_quoted_and_exported(self):
        text = (
            "# comment\n"
            'IOMT_DEVICE_CREDENTIALS={"ESP32_001":{"token":"abc","actor_id":"HCW001"}}\n'
            "TOTP_ENCRYPTION_KEYS='{\"k1\":\"AAAA\"}'\n"
            'export JWT_SECRET="plain-secret"\n'
        )
        values = parse_env_text(text)
        self.assertEqual(json.loads(values["IOMT_DEVICE_CREDENTIALS"])["ESP32_001"]["actor_id"], "HCW001")
        self.assertEqual(json.loads(values["TOTP_ENCRYPTION_KEYS"]), {"k1": "AAAA"})
        self.assertEqual(values["JWT_SECRET"], "plain-secret")

    def test_secrets_header_parsing_ignores_comments(self):
        header = '#define DEVICE_ID "ESP32_001"\n// #define BACKEND_CA_CERT "x"\n#define PATIENT_ID "PAT001"\n'
        self.assertEqual(parse_secrets_h(header), {"DEVICE_ID": "ESP32_001", "PATIENT_ID": "PAT001"})

    def test_merge_keeps_other_devices_and_replaces_broken_json(self):
        first = merge_device_credentials(None, "A", TOKEN, "H1")
        both = merge_device_credentials(first, "B", TOKEN, "H2")
        self.assertEqual(set(json.loads(both)), {"A", "B"})
        self.assertEqual(set(json.loads(merge_device_credentials("{not json", "C", TOKEN, "H3"))), {"C"})

    def test_write_env_value_is_private_and_preserves_other_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".secrets" / "backend.env"
            path.parent.mkdir()
            path.write_text("JWT_SECRET=keep-me\n")
            write_env_value(path, "X", "1")
            write_env_value(path, "X", "2")
            parsed = parse_env_text(path.read_text())
            self.assertEqual(parsed, {"JWT_SECRET": "keep-me", "X": "2"})
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)


class AutoLoaderTests(unittest.TestCase):
    def test_uvicorn_started_from_project_folder_gets_the_env_file(self):
        import importlib
        sys.path.insert(0, str(PROJECT_ROOT))
        loader = importlib.import_module("api.env_loader")
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / ".secrets"
            folder.mkdir()
            env_file = folder / "backend.env"
            env_file.write_text('IOMT_DEVICE_CREDENTIALS={"E":{"token":"t","actor_id":"A"}}\nJWT_SECRET=from-file\n')
            env_file.chmod(0o600)
            saved = {k: os.environ.get(k) for k in ("IOMT_DEVICE_CREDENTIALS", "JWT_SECRET", "IOMT_DISABLE_ENV_FILE")}
            try:
                os.environ.pop("IOMT_DEVICE_CREDENTIALS", None)
                os.environ.pop("IOMT_DISABLE_ENV_FILE", None)
                os.environ["JWT_SECRET"] = "exported-wins"
                self.assertEqual(loader.load_env_file_if_present(Path(tmp)), env_file)
                self.assertEqual(json.loads(os.environ["IOMT_DEVICE_CREDENTIALS"])["E"]["actor_id"], "A")
                self.assertEqual(os.environ["JWT_SECRET"], "exported-wins", "exported variables must win")
                os.environ.pop("IOMT_DEVICE_CREDENTIALS")
                os.environ["IOMT_DISABLE_ENV_FILE"] = "1"
                self.assertIsNone(loader.load_env_file_if_present(Path(tmp)))
                self.assertNotIn("IOMT_DEVICE_CREDENTIALS", os.environ)
            finally:
                for key, value in saved.items():
                    if value is None:
                        os.environ.pop(key, None)
                    else:
                        os.environ[key] = value


SETUP = r"""
from api.auth import hash_password
from config.database import Base, SessionLocal, engine
from models.healthcare import HealthcareWorker
Base.metadata.create_all(bind=engine)
with SessionLocal() as db:
    db.add(HealthcareWorker(actor_id="HCW001", username="prov-admin", role="ADMIN",
        password_hash=hash_password("correct-admin-password"), authorized=True, totp_enabled=False))
    db.commit()
"""

CHECK = r"""
from config.database import SessionLocal
from models.healthcare import IoMTDevice, Patient
with SessionLocal() as db:
    assert db.query(Patient).filter_by(patient_id="PAT001").count() == 1
    d = db.query(IoMTDevice).filter_by(device_id="ESP32_001").one()
    assert d.authorized is True
print("DB OK")
"""


class ProvisioningTests(unittest.TestCase):
    def test_provision_creates_rows_and_credentials_idempotently(self):
        with tempfile.TemporaryDirectory(prefix="iomt-prov-") as tmp:
            tmp_path = Path(tmp)
            secrets_h = tmp_path / "secrets.h"
            secrets_h.write_text(
                '#define DEVICE_ID "ESP32_001"\n#define DEVICE_TOKEN "%s"\n'
                '#define PATIENT_ID "PAT001"\n#define ACTOR_ID "HCW001"\n' % TOKEN
            )
            env_file = tmp_path / ".secrets" / "backend.env"
            env = os.environ.copy()
            env.update(
                DATABASE_URL=f"sqlite:///{tmp_path / 'prov.sqlite'}",
                IDENTITY_KEY_DIR=str(tmp_path / "identity_keys"),
                JWT_SECRET="test-only-jwt-secret-value-0123456789",
                TOTP_ENCRYPTION_KEY_ID="test-v1",
                TOTP_ENCRYPTION_KEYS='{"test-v1":"MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="}',
                PYTHONPATH=str(PROJECT_ROOT),
            )
            for name in ("prov", "check"):
                pass
            setup = subprocess.run([sys.executable, "-c", SETUP], cwd=tmp_path, env=env, capture_output=True, text=True)
            self.assertEqual(setup.returncode, 0, setup.stderr)

            cmd = [sys.executable, str(PROJECT_ROOT / "scripts" / "provision_iomt.py"),
                   "--secrets-h", str(secrets_h), "--env-file", str(env_file)]
            for _ in range(2):  # second run proves idempotency
                run = subprocess.run(cmd, cwd=tmp_path, env=env, capture_output=True, text=True)
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                self.assertNotIn(TOKEN, run.stdout + run.stderr, "token must never be printed")

            creds = json.loads(parse_env_text(env_file.read_text())["IOMT_DEVICE_CREDENTIALS"])
            self.assertEqual(creds["ESP32_001"], {"token": TOKEN, "actor_id": "HCW001"})
            self.assertEqual(stat.S_IMODE(env_file.stat().st_mode), 0o600)

            check = subprocess.run([sys.executable, "-c", CHECK], cwd=tmp_path, env=env, capture_output=True, text=True)
            self.assertEqual(check.returncode, 0, check.stdout + check.stderr)

    def test_provision_refuses_placeholder_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            secrets_h = Path(tmp) / "secrets.h"
            secrets_h.write_text('#define DEVICE_ID "CHANGE_ME"\n')
            run = subprocess.run(
                [sys.executable, str(PROJECT_ROOT / "scripts" / "provision_iomt.py"),
                 "--secrets-h", str(secrets_h), "--env-file", str(Path(tmp) / "e.env"), "--no-db"],
                capture_output=True, text=True,
            )
            self.assertNotEqual(run.returncode, 0)
            self.assertIn("placeholders", run.stdout)


if __name__ == "__main__":
    unittest.main()
