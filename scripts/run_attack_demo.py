#!/usr/bin/env python3
"""Run the full attack simulation for the defense panel.

    python3 scripts/run_attack_demo.py                 # all attacks, writes a report
    python3 scripts/run_attack_demo.py --delay 1.5     # slow, one attack at a time (live demo)
    python3 scripts/run_attack_demo.py --chain-only    # ledger attacks only (no web stack needed)

Everything runs in-process against a TEMPORARY database with synthetic data and
random temporary keys. Your real database, keys and device are never touched.
Exit code 0 = every attack defended (INFO items are known limitations).
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COLORS = {"DEFENDED": "\033[92m", "VULNERABLE": "\033[91m", "ERROR": "\033[95m", "INFO": "\033[93m"}
RESET = "\033[0m"


def run_suite(group: str = "all", delay: float = 0.0, color: bool = True, echo: bool = True):
    """Run attack_suite.py in a prepared temporary environment; return result dicts."""
    results, summary = [], None
    with tempfile.TemporaryDirectory(prefix="iomt-attack-") as tmp:
        tmp_path = Path(tmp)
        tokens = {name: secrets.token_urlsafe(36) for name in ("A", "B", "OFF")}
        env = os.environ.copy()
        env.update(
            DATABASE_URL=f"sqlite:///{tmp_path / 'attack.sqlite'}",
            IDENTITY_KEY_DIR=str(tmp_path / "identity_keys"),
            JWT_SECRET=secrets.token_urlsafe(48),
            TOTP_ENCRYPTION_KEY_ID="attack-v1",
            TOTP_ENCRYPTION_KEYS=json.dumps({"attack-v1": "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="}),
            IOMT_DEVICE_CREDENTIALS=json.dumps({
                "DEV_A": {"token": tokens["A"], "actor_id": "ATK_NURSE"},
                "DEV_B": {"token": tokens["B"], "actor_id": "ATK_NURSE"},
                "DEV_OFF": {"token": tokens["OFF"], "actor_id": "ATK_NURSE"},
            }),
            ATK_TOKEN_A=tokens["A"], ATK_TOKEN_B=tokens["B"], ATK_TOKEN_OFF=tokens["OFF"],
            HARDWARE_ALERTS_ENABLED="true",
            DASHBOARD_ORIGINS="",
            PYTHONPATH=str(ROOT),
            PYTHONUNBUFFERED="1",
        )
        process = subprocess.Popen(
            [sys.executable, str(ROOT / "scripts" / "attack_suite.py"), "--group", group],
            cwd=tmp_path, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        for line in process.stdout:
            if line.startswith("ATTACK|"):
                _, attack_id, category, status, name, detail = line.rstrip("\n").split("|", 5)
                results.append({"id": attack_id, "category": category, "status": status, "name": name, "detail": detail})
                if echo:
                    tint = COLORS.get(status, "") if color else ""
                    print(f"{attack_id}  [{category}] {name}")
                    print(f"     {tint}{status}{RESET if color else ''}: {detail}\n", flush=True)
                if delay:
                    time.sleep(delay)
            elif line.startswith("SUMMARY|"):
                summary = line.strip()
        stderr = process.stderr.read()
        code = process.wait()
        process.stdout.close()
        process.stderr.close()
        if code not in (0, 1) or (not results):
            raise RuntimeError(f"attack suite crashed (exit {code}):\n{stderr[-3000:]}")
    return results


def write_report(results, path: Path) -> None:
    counts = {k: sum(r["status"] == k for r in results) for k in ("DEFENDED", "VULNERABLE", "INFO", "ERROR")}
    lines = [
        "# Attack simulation report",
        f"Generated {datetime.now():%Y-%m-%d %H:%M} against the project's own code (temporary database, synthetic data).",
        "",
        f"**{counts['DEFENDED']} defended, {counts['VULNERABLE']} vulnerable, {counts['INFO']} known limitations, {counts['ERROR']} test errors** ({len(results)} attacks)",
        "",
        "| ID | Category | Attack | Result | What happened |",
        "|---|---|---|---|---|",
    ]
    for r in results:
        lines.append(f"| {r['id']} | {r['category']} | {r['name']} | **{r['status']}** | {r['detail']} |")
    lines += ["", "## Known limitations (stated openly)",
              "- Plain HTTP on the LAN between ESP32 and backend (use TLS in production; firmware supports a pinned CA certificate).",
              "- Hash-chained ledger and audit trail are tamper-**evident**, not tamper-proof: someone with full write access to every file could rebuild the whole chain; external anchoring of the head hash would close this.",
              "- A single-node application ledger (proof-of-authority style), not a distributed consensus network.",
              "- Physical attacks on the ESP32 (reading flash, serial access) need flash encryption and secure boot, out of scope here.",
              "- Pulse and temperature values are non-clinical prototype measurements."]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--chain-only", action="store_true")
    parser.add_argument("--delay", type=float, default=0.0, help="seconds to pause after each attack (live demo)")
    parser.add_argument("--out", default=None, help="report path (default reports/attack_report_<time>.md)")
    parser.add_argument("--no-color", action="store_true")
    args = parser.parse_args()

    print("=" * 72)
    print(" IoMT security framework: attack simulation (temporary database, synthetic data)")
    print("=" * 72 + "\n")
    results = run_suite("chain" if args.chain_only else "all", args.delay, not args.no_color)
    counts = {k: sum(r["status"] == k for r in results) for k in ("DEFENDED", "VULNERABLE", "INFO", "ERROR")}
    out = Path(args.out) if args.out else ROOT / "reports" / f"attack_report_{datetime.now():%Y%m%d-%H%M%S}.md"
    write_report(results, out)
    print("=" * 72)
    print(f" {len(results)} attacks: {counts['DEFENDED']} DEFENDED | {counts['VULNERABLE']} VULNERABLE | "
          f"{counts['INFO']} known limitations | {counts['ERROR']} test errors")
    print(f" Report: {out}")
    print("=" * 72)
    return 0 if counts["VULNERABLE"] == 0 and counts["ERROR"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
