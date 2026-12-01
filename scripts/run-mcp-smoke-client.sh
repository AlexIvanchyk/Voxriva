#!/usr/bin/env bash
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
# The disposable test client boots synthetic fixtures and verifies that no delivery
# records were written. The running MCP service itself receives no database access.
"$@" run --rm --no-deps -T \
    -e VOXRIVA_DATABASE_URL=postgresql+asyncpg://voxriva:synthetic-only@postgres:5432/voxriva \
    mcp python - < "$root/scripts/mcp-smoke.py"
