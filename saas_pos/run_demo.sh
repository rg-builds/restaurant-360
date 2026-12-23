#!/usr/bin/env bash
# One-command local demo: installs deps, sets up the DB, seeds the demo restaurant, starts the server.
# Phones on the same Wi-Fi can scan the table QR codes.
set -euo pipefail
cd "$(dirname "$0")"
PORT="${PORT:-8001}"
export PORT
if command -v uv >/dev/null 2>&1; then
  [ -d .venv ] || uv venv -q --python 3.13 .venv
  uv pip install -q --python .venv/bin/python -r requirements.txt
else
  [ -d .venv ] || python3 -m venv .venv
  .venv/bin/python -m pip install -q -r requirements.txt
fi
.venv/bin/python manage.py migrate -v0
.venv/bin/python manage.py seed_demo
LAN_IP=$(ipconfig getifaddr en0 2>/dev/null || hostname -I 2>/dev/null | awk '{print $1}' || echo 127.0.0.1)
echo ""
echo "  Open on this laptop:  http://127.0.0.1:${PORT}/login/"
echo "  Open on a phone:      http://${LAN_IP}:${PORT}/login/   (same Wi-Fi)"
echo ""
exec .venv/bin/python manage.py runserver "0.0.0.0:${PORT}"
