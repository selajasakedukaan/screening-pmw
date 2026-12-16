#!/usr/bin/env bash
# Menjalankan aplikasi di Linux/macOS:  ./run.sh
set -e
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv
source .venv/bin/activate
pip install -q -r requirements.txt
[ -f .env ] || cp .env.example .env
echo "Buka http://localhost:8000 di browser"
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
