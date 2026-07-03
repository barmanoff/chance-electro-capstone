#!/usr/bin/env bash
# Launch the 3 A2A agent servers, run the orchestrator once, then shut them down.
# Dry run (no Claude calls, deterministic):  CAPSTONE_MOCK=1 ./run_all.sh
# Live napkin demo:                          ./run_all.sh --napkin plan.jpg
set -euo pipefail
cd "$(dirname "$0")"
PY=.venv/bin/python

# Pre-flight: free the agent ports so a stale server from a previous session can't
# answer in place of the fresh code (a backgrounded bind failure is silent under set -e).
free_ports() {
  for port in "$@"; do
    local stale; stale=$(lsof -ti "tcp:$port" -sTCP:LISTEN 2>/dev/null || true)
    [ -n "$stale" ] && echo "pre-flight: freeing port $port ($stale)" && kill $stale 2>/dev/null || true
  done
}
free_ports 8001 8002 8003 8004

pids=()
cleanup() { for p in "${pids[@]:-}"; do kill "$p" 2>/dev/null || true; done; }
trap cleanup EXIT

# MCP pricing server first — the agents are its clients (price/margin/nomenclature over MCP).
$PY mcp_server.py --http 8004 & pids+=($!)
until curl -s -o /dev/null "http://localhost:8004/mcp"; do sleep 0.3; done

$PY serve.py analyst 8001 & pids+=($!)
$PY serve.py document_factory 8002 & pids+=($!)
$PY serve.py profitability 8003 & pids+=($!)

# Wait for the agent cards to be reachable.
for port in 8001 8002 8003; do
  until curl -sf "http://localhost:$port/.well-known/agent-card.json" >/dev/null 2>&1; do
    sleep 0.3
  done
done

$PY orchestrator.py "$@"
