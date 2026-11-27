#!/bin/bash
# Start Hindi Video Studio → http://localhost:8000
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  PY=$(command -v python3.11 || command -v python3.12 || command -v python3)
  "$PY" -m venv .venv && .venv/bin/pip install -q -r requirements.txt
fi
[ -f requirements-bhim.txt ] && .venv/bin/pip install -q -r requirements-bhim.txt   # packages BHIM's Tools Manager installed
[ -f .env ] || cp .env.example .env
command -v ffmpeg >/dev/null || { echo "ffmpeg not found: brew install ffmpeg"; exit 1; }
exec .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
