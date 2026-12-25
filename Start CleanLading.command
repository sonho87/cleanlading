#!/bin/bash
# Double-click to start CleanLading and open it in your browser.
cd "$(dirname "$0")" || exit 1
URL="http://localhost:4500"
if ! lsof -ti tcp:4500 -sTCP:LISTEN >/dev/null 2>&1; then
  nohup .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 4500 > server.log 2>&1 &
  for i in $(seq 1 20); do curl -s -o /dev/null "$URL/health" && break; sleep 0.5; done
fi
open "$URL"
