#!/usr/bin/env bash
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv
echo "Checking the installation..."
.venv/bin/python -m pip install -q -r requirements.txt
[ -f .env ] || cp .env.example .env
echo "Open http://localhost:8501 in the browser"
exec .venv/bin/python -m uvicorn server:app --port 8501 "$@"
