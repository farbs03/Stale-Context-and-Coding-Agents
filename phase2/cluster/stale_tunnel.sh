#!/usr/bin/env bash
# stale_tunnel.sh: keep localhost:$LOCAL_PORT tunnelled to the current stale-p2 vLLM node
# on the cluster, following the standby chain as it moves between nodes. Runs on the laptop (WSL).
#
# Usage:
#   CLUSTER_LOGIN=user@host ./stale_tunnel.sh login    # once, interactive (password/Duo/key)
#   CLUSTER_LOGIN=user@host ./stale_tunnel.sh watch    # loop forever; Ctrl-C to quit
#   CLUSTER_LOGIN=user@host ./stale_tunnel.sh status   # one-shot check
#   CLUSTER_LOGIN=user@host ./stale_tunnel.sh stop     # close the tunnel + SSH master
# CLUSTER_LOGIN may also come from ./.env (only that variable is read from it).
#
# How it works: one SSH "master" connection (ControlMaster) carries everything. Each poll
# reads ~/.stale-p2/vllm_node (written by the job on start: "<node> <port> <jobid>") and the
# job state over that master. When the node changes, the old -L forward is cancelled and a new
# one added. Readiness is checked with GET /health, which needs no API key. The script never
# reads or prints VLLM_API_KEY.
#
# Status lines on stdout (stable prefixes, meant for an agent or a grep):
#   READY <node> <job>        server answering /health through the tunnel
#   STARTING <node> <job>     job running, model still loading (normal for ~3-6 min)
#   WAITING <reason>          no running server (queued, between chain jobs, STOP set, ...)
#   NEEDS_LOGIN               SSH master is down and non-interactive reconnect failed:
#                             a human must run `stale_tunnel.sh login`
#   ERROR <msg>               e.g. local port already in use
# A line is printed only when the state changes, plus a heartbeat every 30 min.

set -uo pipefail
LOCAL_PORT="${LOCAL_PORT:-8000}"
POLL_SECS="${POLL_SECS:-30}"
CTL="${CTL:-$HOME/.ssh/cm-stale-p2-%C}"

if [ -z "${CLUSTER_LOGIN:-}" ] && [ -f .env ]; then
  CLUSTER_LOGIN=$(grep -E '^CLUSTER_LOGIN=' .env | tail -1 | cut -d= -f2- | tr -d '"'"'"' \r')
fi
: "${CLUSTER_LOGIN:?set CLUSTER_LOGIN=user@host (env or ./.env)}"

SSH_OPTS=(-o ControlPath="$CTL" -o ServerAliveInterval=30 -o ServerAliveCountMax=4)
ssh_m() { ssh "${SSH_OPTS[@]}" -o BatchMode=yes "$CLUSTER_LOGIN" "$@"; }
master_up() { ssh "${SSH_OPTS[@]}" -O check "$CLUSTER_LOGIN" >/dev/null 2>&1; }
start_master() {  # $1 = "batch" for a non-interactive attempt
  local extra=(); [ "${1:-}" = batch ] && extra=(-o BatchMode=yes -o ConnectTimeout=15)
  # A socket left behind by a dead master (e.g. after `wsl --shutdown`) makes ssh skip
  # multiplexing silently; remove it (only called when master_up has just failed).
  rm -f "${CTL%%%C}"* 2>/dev/null
  ssh "${SSH_OPTS[@]}" "${extra[@]}" -o ControlMaster=yes -o ControlPersist=yes \
      -o ExitOnForwardFailure=no -fN "$CLUSTER_LOGIN"
}
FWD=""   # current forward spec, e.g. 8000:gilbreth-n013.rcac.purdue.edu:8000
set_forward() {  # $1 = node, $2 = remote port
  local want="$LOCAL_PORT:$1:$2"
  [ "$want" = "$FWD" ] && return 0
  [ -n "$FWD" ] && ssh "${SSH_OPTS[@]}" -O cancel -L "$FWD" "$CLUSTER_LOGIN" 2>/dev/null
  FWD=""
  if ssh "${SSH_OPTS[@]}" -O forward -L "$want" "$CLUSTER_LOGIN" 2>/dev/null; then
    FWD="$want"
  else
    say "ERROR cannot forward localhost:$LOCAL_PORT (port in use? stop tunnel.sh / other ssh -L)"
    return 1
  fi
}
LAST=""; LAST_T=0
say() {
  local now; now=$(date +%s)
  if [ "$1" != "$LAST" ] || [ $((now - LAST_T)) -ge 1800 ]; then
    echo "$(date '+%F %T') $1"; LAST="$1"; LAST_T=$now
  fi
}

poll_once() {
  if ! master_up; then
    FWD=""   # forwards die with the master
    start_master batch 2>/dev/null || { say "NEEDS_LOGIN"; return; }
  fi
  # One round trip: node file, job state, STOP flag.
  local out node port job state stop
  out=$(ssh_m 'f=~/.stale-p2/vllm_node; [ -f $f ] && cat $f || echo "- - -";
               read -r n p j < $f 2>/dev/null; s=$(squeue -h -j "${j:-0}" -o %T 2>/dev/null);
               echo "${s:-NONE}"; [ -e ~/.stale-p2/STOP ] && echo STOP || echo GO' 2>/dev/null) \
    || { say "WAITING ssh command failed (network?)"; return; }
  read -r node port job <<<"$(sed -n 1p <<<"$out")"
  state=$(sed -n 2p <<<"$out"); stop=$(sed -n 3p <<<"$out")
  if [ "$state" != RUNNING ]; then
    local why="job ${job} is ${state}"
    [ "$stop" = STOP ] && why="$why; STOP file set on cluster (chain halted, see ~/.stale-p2/STOP)"
    say "WAITING $why"; return
  fi
  set_forward "$node" "$port" || return
  if curl -s -m 5 -o /dev/null -w '%{http_code}' "http://127.0.0.1:$LOCAL_PORT/health" | grep -q '^200$'; then
    say "READY ${node%%.*} $job"
  else
    say "STARTING ${node%%.*} $job"
  fi
}

case "${1:-watch}" in
  login)  if master_up; then echo "master already up"
          elif start_master; then echo "master up; now run: $0 watch"
          else echo "login failed" >&2; exit 1; fi ;;
  status) LAST="__"; poll_once ;;
  stop)   ssh "${SSH_OPTS[@]}" -O exit "$CLUSTER_LOGIN" 2>/dev/null; echo "tunnel closed" ;;
  watch)  trap 'echo; echo "$(date "+%F %T") watcher exiting (tunnel left up; use: $0 stop)"; exit 0' INT TERM
          while true; do poll_once; sleep "$POLL_SECS"; done ;;
  *)      echo "usage: $0 login|watch|status|stop" >&2; exit 2 ;;
esac
