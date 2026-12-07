#!/usr/bin/env bash
# macOS / Linux 실행 스크립트
set -e
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv
source .venv/bin/activate
pip install -q -r requirements.txt
[ -f .env ] || cp .env.example .env
echo "▶ http://localhost:8000 에서 대시보드를 여세요"
uvicorn app.main:app --host 127.0.0.1 --port 8000
