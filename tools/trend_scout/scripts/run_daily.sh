#!/usr/bin/env bash
# Daily trend-scout run for cron. Usage: scripts/run_daily.sh [extra args for `run`]
set -euo pipefail

TOOL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$TOOL_DIR"

if [[ -f .venv/bin/activate ]]; then
  # shellcheck disable=SC1091
  source .venv/bin/activate
fi

mkdir -p logs
LOG="logs/trend_scout_$(date +%F).log"

# flock prevents two runs overlapping (e.g. a slow run + the next cron tick)
exec 9>"$TOOL_DIR/logs/.run.lock"
if ! flock -n 9; then
  echo "$(date -Is) another run is in progress, skipping" >>"$LOG"
  exit 0
fi

echo "=== $(date -Is) start ===" >>"$LOG"
status=0
python -m trend_scout run "$@" >>"$LOG" 2>&1 || status=$?
echo "=== $(date -Is) exit $status ===" >>"$LOG"
exit $status
