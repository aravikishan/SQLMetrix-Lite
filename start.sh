#!/usr/bin/env bash
# SQLMetrix Lite -- start script
set -euo pipefail

PORT="${SQLMETRIX_PORT:-8022}"
HOST="${SQLMETRIX_HOST:-0.0.0.0}"

echo "========================================"
echo "  SQLMetrix Lite"
echo "  Natural Language to SQL Query Tool"
echo "  Starting on http://${HOST}:${PORT}"
echo "========================================"

# Create instance directory for SQLite databases
mkdir -p instance

# Run with uvicorn
exec uvicorn app:app --host "$HOST" --port "$PORT" --reload
