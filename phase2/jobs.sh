#!/bin/bash
# Start long-running Phase 2 jobs detached inside WSL (setsid + nohup), so they survive the
# shell that launched them. Progress goes to logs/<name>.log.
#
#   bash phase2/jobs.sh watcher                  # tunnel watcher (run `stale_tunnel.sh login` first)
#   bash phase2/jobs.sh pilot                    # calibration (resumes), then the smoke test
#   bash phase2/jobs.sh run <name> <run args>    # any phase2.run batch, then phase2.evaluate
#   bash phase2/jobs.sh main <seed> [<seed> ...]  # main runs on final_ids.txt, all 6 conditions, seed-major
#   bash phase2/jobs.sh status                   # running jobs + agent containers
set -euo pipefail
cd "$(dirname "$0")/.."
PY="$HOME/.venvs/stale-p2/bin/python"
export PYTHONUNBUFFERED=1
mkdir -p logs

start() {  # $1 = log name, rest = shell command
  local name=$1; shift
  setsid nohup bash -c "$*" >> "logs/$name.log" 2>&1 < /dev/null &
  local pid=$!
  # Give the child time to leave this session: if `wsl.exe ... jobs.sh` returns first, WSL
  # kills it (observed 2026-12-06). Then confirm it is alive.
  sleep 2
  if kill -0 "$pid" 2>/dev/null; then
    echo "$name started (pid $pid), log: logs/$name.log"
  else
    echo "$name FAILED to start; see logs/$name.log" >&2; return 1
  fi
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
  main)  # main runs, seed-major: bash phase2/jobs.sh main 1 2  (evaluates after each seed)
    # Optional env: CONDS=c1,c2 (default: the six original conditions), JOB_NAME=<log name>,
    # AFTER=<pid> (wait for that job to exit first, so two batches never share the server).
    shift; cmd=""
    conds=${CONDS:-none,accurate,stale_structure,stale_impl_api,stale_conventions,stale_irrelevant}
    if [ -n "${AFTER+x}" ] && ! kill -0 "${AFTER:-x}" 2>/dev/null; then
      echo "AFTER='${AFTER}' is not a running pid; refusing to start (batches must not overlap)" >&2
      exit 1
    fi
    [ -n "${AFTER:-}" ] && cmd="$stamp waiting for pid $AFTER; while kill -0 $AFTER 2>/dev/null; do sleep 60; done; "
    for s in "$@"; do
      cmd+="$stamp seed $s start; $PY -m phase2.run --instances @phase2/data/final_ids.txt \
--conditions $conds --seeds $s --workers 4; $PY -m phase2.evaluate --conditions $conds --seeds $s; "
    done
    start "${JOB_NAME:-main_s$(IFS=; echo "$*")}" "$cmd $stamp done" ;;
  status)
    pgrep -af "phase2[.]|stale_tunnel[.]sh watch" | cut -c1-160 || echo "no jobs running"
    docker ps --format '{{.Names}} {{.Status}}' --filter name=minisweagent- ;;
  *)
    sed -n '2,10p' "$0"; exit 2 ;;
esac
