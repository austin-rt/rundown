#!/bin/sh
# Runs Rundown on http://localhost:8080 with made-up data: no accounts, tokens or Docker needed.
# Needs Python 3.10+ and `pip install -r requirements.txt`. Ctrl-C stops both processes.
cd "$(dirname "$0")/.."
export TZ="${TZ:-UTC}" FEEDS_FILE=demo/feeds.json WAVE_API=http://localhost:9100 WAVE_TOKEN_FILE=demo/wave-token \
  WRITE_KEY_FILE=demo/write-key WAVE_ME=jordan WAVE_RECHECK_SECONDS=5 PORT="${PORT:-8080}"
python3 demo/serve.py &
trap 'kill $!' EXIT INT TERM
python3 app.py
