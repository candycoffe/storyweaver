#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

echo "[1/2] Building frontend..."
(cd frontend && pnpm build)

echo "[2/2] Starting backend at http://127.0.0.1:8000"
echo "Press Ctrl+C to stop."
cd backend
exec uv run uvicorn app.main:app --host 127.0.0.1 --port 8000