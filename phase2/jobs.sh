#!/bin/bash
# Start long-running Phase 2 jobs detached inside WSL (setsid + nohup), so they survive the
# shell that launched them. Progress goes to logs/<name>.log.
#
#   bash phase2/jobs.sh watcher                  # tunnel watcher (run `stale_tunnel.sh login` first)
#   bash phase2/jobs.sh pilot                    # calibration (resumes), then the smoke test
#   bash phase2/jobs.sh run <name> <run args>    # any phase2.run batch, then phase2.evaluate
#   bash phase2/jobs.sh status                   # running jobs + agent containers
set -euo pipefail
cd "$(dirname "$0")/.."
PY="$HOME/.venvs/stale-p2/bin/python"
export PYTHONUNBUFFERED=1
mkdir -p logs

start() {  # $1 = log name, rest = shell command
  local name=$1; shift
  setsid nohup bash -c "$*" >> "logs/$name.log" 2>&1 < /dev/null &
  echo "$name started (pid $!), log: logs/$name.log"
}
stamp='echo "$(date "+%F %T")"'

SMOKE_IDS=django__django-13023,django__django-13512,django__django-13741

case "${1:-}" in
  watcher)
    start tunnel "exec bash phase2/cluster/stale_tunnel.sh watch" ;;
  pilot)
    start pilot "$stamp calibration start;
      $PY -m phase2.run --instances @phase2/data/pool_ids.txt --conditions none --seeds 1000 --workers 4;
      $PY -m phase2.evaluate --conditions none --seeds 1000;
      $stamp smoke start;
      $PY -m phase2.run --instances $SMOKE_IDS --conditions none,accurate,stale_structure --seeds 0 --workers 4;
      $PY -m phase2.evaluate --conditions none,accurate,stale_structure --seeds 0;
      $stamp pilot done" ;;
  run)
    name=$2; shift 2
    start "$name" "$stamp start; $PY -m phase2.run $*; $PY -m phase2.evaluate; $stamp done" ;;
  status)
    pgrep -af "phase2[.]|stale_tunnel[.]sh watch" | cut -c1-160 || echo "no jobs running"
    docker ps --format '{{.Names}} {{.Status}}' --filter name=minisweagent- ;;
  *)
    sed -n '2,9p' "$0"; exit 2 ;;
esac
