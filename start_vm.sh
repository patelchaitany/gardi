#!/usr/bin/env bash
# Start Gardi on this VM: aggregator (untrusted compute) and rider app on localhost; nginx serves the app at https://how2me.me/gardi/
cd "$(dirname "$0")"
pkill -f "uvicorn gardi.aggregator:app --host 127.0.0.1 --port 8095" 2>/dev/null
pkill -f "uvicorn gardi.metro:app --host 127.0.0.1 --port 8081" 2>/dev/null
sleep 1
setsid nohup .venv/bin/uvicorn gardi.aggregator:app --host 127.0.0.1 --port 8095 > aggregator.log 2>&1 < /dev/null &
set -a; . ./.env; set +a
AGGREGATOR_URL=http://127.0.0.1:8095 setsid nohup .venv/bin/uvicorn gardi.metro:app --host 127.0.0.1 --port 8081 --timeout-keep-alive 120 > app.log 2>&1 < /dev/null &
sleep 6
curl -s -o /dev/null -w "aggregator %{http_code}\n" http://127.0.0.1:8095/health
curl -s -o /dev/null -w "app %{http_code}\n" http://127.0.0.1:8081/health
