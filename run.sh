#!/bin/bash
# Start AI Video Studio → http://127.0.0.1:8000  (only this computer can reach it)
set -euo pipefail
cd "$(dirname "$0")"

command -v ffmpeg >/dev/null || { echo "ffmpeg not found: brew install ffmpeg"; exit 1; }

if [ ! -d .venv ]; then
  PY=$(command -v python3.12 || command -v python3.11 || command -v python3)
  "$PY" -m venv .venv
fi

# Install exactly the tested versions (requirements.lock) - only when they changed, not on every start.
want=$(cat requirements.lock requirements-bhim.txt 2>/dev/null | shasum | cut -d' ' -f1)
if [ "$(cat .venv/.installed 2>/dev/null)" != "$want" ]; then
  echo "Installing packages…"
  .venv/bin/pip install -q --disable-pip-version-check -r requirements.lock
  [ -s requirements-bhim.txt ] && .venv/bin/pip install -q --disable-pip-version-check -r requirements-bhim.txt
  echo "$want" > .venv/.installed
fi

[ -f .env ] || cp .env.example .env
chmod 600 .env            # API keys: readable only by you

# one worker: the job queues live in this process (a second copy refuses to start)
exec .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
