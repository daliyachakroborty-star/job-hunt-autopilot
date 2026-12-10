#!/usr/bin/env sh
# macOS / Linux: ./start.sh  - creates .venv on first run, installs requirements and starts the app.
set -e
cd "$(dirname "$0")"
PORT="${PORT:-8000}"
if [ ! -x .venv/bin/python ]; then
  command -v python3 >/dev/null || { echo "Python 3.10+ is required."; exit 1; }
  echo "First run: creating .venv and installing requirements (1-2 minutes)..."
  python3 -m venv .venv
  .venv/bin/python -m pip install --quiet --upgrade pip
  .venv/bin/python -m pip install --quiet -r requirements.txt
elif [ requirements.txt -nt .venv/bin/python ]; then
  .venv/bin/python -m pip install --quiet -r requirements.txt
fi
echo "Job Hunt Autopilot running at http://localhost:$PORT  (Ctrl+C to stop)"
exec .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT"
