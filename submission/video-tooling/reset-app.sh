#!/usr/bin/env bash
# Restart the backend on a freshly seeded demo database (demo mode, no LLM, simulated integrations).
set -e
cd "$(dirname "$0")/../../backend"
pkill -f "uvicorn app.main:app" || true; sleep 1
export LLM_PROVIDER=rule_based EMBEDDING_PROVIDER=hashing TRANSCRIPTION_PROVIDER=disabled INTEGRATION_MODE=demo
.venv/bin/python -m app.seed --reset
nohup .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 > "${LOG:-/dev/null}" 2>&1 &
for i in $(seq 40); do curl -sf http://127.0.0.1:8000/api/health >/dev/null && exit 0; sleep 0.5; done; exit 1
