"""Safe helpers for the backend env file and the firmware secrets.h.

The env file is parsed LITERALLY (no shell). This matters: sourcing a file with
`. backend.env` strips the double quotes out of JSON such as
IOMT_DEVICE_CREDENTIALS={"ESP32_001":{...}} and silently breaks it, which makes
the API answer 503 "Authentication is not configured".
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

DEFAULT_ENV_FILES = (".secrets/backend.env", "backend.env")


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
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        values[key] = value
    return values


def find_env_file(explicit: str | None = None) -> Path | None:
    candidates = [explicit] if explicit else []
    candidates += [os.environ.get("BACKEND_ENV_FILE")] if os.environ.get("BACKEND_ENV_FILE") else []
    candidates += list(DEFAULT_ENV_FILES)
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return Path(candidate)
    return None


def load_env_file(path: Path) -> dict[str, str]:
    return parse_env_text(path.read_text(encoding="utf-8"))


def parse_secrets_h(text: str) -> dict[str, str]:
    """Read `#define NAME "value"` lines from firmware secrets.h."""
    out: dict[str, str] = {}
    for match in re.finditer(r'^\s*#define\s+([A-Z_]+)\s+"([^"]*)"', text, re.MULTILINE):
        out[match.group(1)] = match.group(2)
    return out


def merge_device_credentials(existing_value: str | None, device_id: str, token: str, actor_id: str) -> str:
    """Return JSON for IOMT_DEVICE_CREDENTIALS with this device added/updated.

    Other valid devices already in the value are preserved.
    """
    credentials: dict = {}
    if existing_value:
        try:
            loaded = json.loads(existing_value)
            if isinstance(loaded, dict):
                credentials = loaded
        except json.JSONDecodeError:
            credentials = {}
    credentials[device_id] = {"token": token, "actor_id": actor_id}
    return json.dumps(credentials, separators=(",", ":"))


def write_env_value(path: Path, key: str, value: str) -> None:
    """Set KEY=value in the env file (created 0600), preserving other lines."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    out, replaced = [], False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith(f"{key}=") or stripped.startswith(f"export {key}="):
            if not replaced:
                out.append(f"{key}={value}")
                replaced = True
            continue
        out.append(line)
    if not replaced:
        out.append(f"{key}={value}")
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write("\n".join(out) + "\n")
    os.replace(tmp, path)
    os.chmod(path, 0o600)
