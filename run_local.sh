#!/usr/bin/env bash
# Local demo: aggregator :8081, metro :8080, rider edge (phone emulator) :8082
set -e
cd "$(dirname "$0")"
[ -f .env ] && { set -a; . ./.env; set +a; }
[ -d .venv ] || { uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt; }
trap 'kill 0' EXIT
.venv/bin/uvicorn gardi.aggregator:app --port 8081 &
.venv/bin/uvicorn gardi.metro:app --port 8080 &
sleep 2; .venv/bin/python -m gardi.rider_edge serve --port 8082 &
echo "Dashboard http://localhost:8080   Rider phone http://localhost:8082"
wait
