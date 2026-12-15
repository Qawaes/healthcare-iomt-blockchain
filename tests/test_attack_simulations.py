"""Runs every attack in scripts/attack_suite.py and fails if any attack succeeds.

The ledger attacks need only the cryptography package; the API attacks need the
full backend dependencies (FastAPI, SQLAlchemy, pyotp). Synthetic data only.
"""
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from run_attack_demo import run_suite  # noqa: E402


class AttackSimulationTests(unittest.TestCase):
    def test_every_attack_is_defended(self):
        results = run_suite("all", color=False, echo=False)
        self.assertGreaterEqual(len(results), 30, "attack suite did not run completely")
        failed = [r for r in results if r["status"] in ("VULNERABLE", "ERROR")]
        self.assertEqual(
            failed, [],
            "\n".join(f"{r['id']} {r['status']}: {r['name']} -> {r['detail']}" for r in failed),
        )
        defended = sum(r["status"] == "DEFENDED" for r in results)
        print(f"\n{defended} of {len(results)} attacks defended; "
              f"{sum(r['status'] == 'INFO' for r in results)} documented limitations")


if __name__ == "__main__":
    unittest.main()
