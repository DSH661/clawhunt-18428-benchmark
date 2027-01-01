#!/usr/bin/env bash
# Harbor verification entry for #18428 (Relay IM observability, 56 checks).
# Reference only on the authoring host (no docker executed there); syntax checked with bash -n.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG_ROOT="$(cd "$HERE/.." && pwd)"
TARGET="${TARGET:-/workspace}"
OUT="${OUT:-/tmp/relay-verifier-report.json}"
export PYTHONUTF8=1
export RELAY_DB_HOST="${RELAY_DB_HOST:-127.0.0.1}"
export RELAY_DB_PORT="${RELAY_DB_PORT:-5432}"
export RELAY_DB_USER="${RELAY_DB_USER:-postgres}"
export RELAY_DB_PASSWORD="${RELAY_DB_PASSWORD:-}"
python -X utf8 "$PKG_ROOT/verifier/run_verifier.py" --target "$TARGET" --out "$OUT"
