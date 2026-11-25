@echo off
setlocal
cd /d "%~dp0"

echo [1/2] Building frontend...
pushd frontend
call pnpm build
if errorlevel 1 (
  echo Frontend build failed.
  popd
  exit /b 1
)
popd

echo [2/2] Starting backend at http://127.0.0.1:8000
echo Press Ctrl+C to stop.
cd backend
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000