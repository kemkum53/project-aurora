#!/usr/bin/env bash
# Aurora PC on Linux, a smoke test in a desktop-less container (Xvfb + a D-Bus session): copy the repository in,
# then run   bash aurora/pc/tools/linux_smoke.sh <venv python> [seconds]
# It starts the app with its own home, waits, and prints the log's errors and what started.
set -u
PY=${1:-python3}
SECS=${2:-40}
cd "$(dirname "$0")/.."
export AURORA_HOME=$(mktemp -d)
export PYTHONPATH=../packages/plugin:../packages/adp:../packages/lang:../packages/stt
dbus-run-session -- xvfb-run -a timeout "$SECS" "$PY" agent.py > "$AURORA_HOME/stdout.txt" 2>&1
echo "== exit $? (124 = still running at the end: fine)"
echo "== stdout/stderr (last lines)"; tail -15 "$AURORA_HOME/stdout.txt"
echo "== log: errors and warnings"; grep -E "ERROR|WARNING|Traceback" "$AURORA_HOME/agent.log" | head -30
echo "== log: plugins and start"; grep -E "plugin |aurora pc|ADP|is for" "$AURORA_HOME/agent.log" | head -20
for f in "$AURORA_HOME"/logs/*.log; do [ -s "$f" ] && { echo "== $(basename "$f")"; tail -8 "$f"; }; done
