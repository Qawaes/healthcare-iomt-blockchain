#!/usr/bin/env python3
"""Start the API with settings from the env file, parsed safely, after checks.

    .venv/bin/python scripts/run_backend.py            # or ./scripts/start_backend.sh
Env file lookup: $BACKEND_ENV_FILE, .secrets/backend.env, backend.env.
Run from the project root (the folder containing api/ and healthcare_iomt.db).
"""
import os
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from envfile import find_env_file, load_env_file  # noqa: E402


def main() -> int:
    path = find_env_file()
    if path is None:
        print("No env file found (.secrets/backend.env or backend.env).\n"
              "Run: python3 scripts/provision_iomt.py   (creates what the device needs)\n"
              "and add JWT_SECRET / TOTP_* from backend.env.example.")
        return 1
    mode = stat.S_IMODE(path.stat().st_mode)
    if mode & 0o077:
        print(f"Refusing: {path} is readable by others. Run: chmod 600 {path}")
        return 1
    loaded = load_env_file(path)
    os.environ.update(loaded)
    print(f"Loaded {len(loaded)} setting(s) from {path}: {', '.join(sorted(loaded))}")

    check = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_backend_env.py")])
    if check.returncode != 0:
        print("\nFix the items marked above, then start again. The API was NOT started.")
        return 1

    import uvicorn  # noqa: E402

    uvicorn.run(
        "api.main:app",
        host=os.environ.get("API_HOST", "0.0.0.0"),
        port=int(os.environ.get("API_PORT", "8000")),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
