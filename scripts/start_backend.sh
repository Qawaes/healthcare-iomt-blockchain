#!/usr/bin/env bash
# Start the API. Settings come from .secrets/backend.env (or backend.env),
# parsed literally by scripts/run_backend.py (NOT sourced by bash).
set -euo pipefail
cd "$(dirname "$0")/.."
exec .venv/bin/python scripts/run_backend.py
