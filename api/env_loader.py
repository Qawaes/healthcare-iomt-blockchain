"""Load .secrets/backend.env (or backend.env) from the CURRENT directory.

Lets `uvicorn api.main:app` work without exporting variables by hand. The file
is parsed literally (no shell), variables that are already exported win, and
only variable NAMES are printed. Searching the current directory (not the
package location) keeps automated tests, which run elsewhere, unaffected.
Disable with IOMT_DISABLE_ENV_FILE=1.
"""
from __future__ import annotations

import os
import re
import stat
import sys
from pathlib import Path

_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def parse_env_text(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if not _KEY.fullmatch(key):
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        values[key] = value
    return values


def load_env_file_if_present(directory: Path | None = None) -> Path | None:
    if os.environ.get("IOMT_DISABLE_ENV_FILE") == "1":
        return None
    base = directory or Path.cwd()
    candidates = []
    if os.environ.get("BACKEND_ENV_FILE"):
        candidates.append(Path(os.environ["BACKEND_ENV_FILE"]))
    candidates += [base / ".secrets" / "backend.env", base / "backend.env"]
    for path in candidates:
        try:
            if not path.is_file():
                continue
            if stat.S_IMODE(path.stat().st_mode) & 0o077:
                print(f"WARNING: {path} is readable by other users; run: chmod 600 {path}", file=sys.stderr)
            values = parse_env_text(path.read_text(encoding="utf-8"))
        except OSError:
            continue
        added = []
        for key, value in values.items():
            if key not in os.environ:  # variables exported in the shell always win
                os.environ[key] = value
                added.append(key)
        print(f"Loaded {len(added)} setting(s) from {path}: {', '.join(sorted(added)) or 'none new'}", file=sys.stderr)
        return path
    return None
