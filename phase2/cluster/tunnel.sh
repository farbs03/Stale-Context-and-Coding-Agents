#!/usr/bin/env bash
# Forward localhost:8000 (in WSL, where the agent runs) to the vLLM compute node.
#
# Usage (from WSL):  CLUSTER_LOGIN=<user>@<login-host> bash phase2/cluster/tunnel.sh
# CLUSTER_LOGIN may also come from the project .env. Uses autossh when installed so the
# tunnel reconnects; otherwise plain ssh (re-run after a drop; runs are resumable).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
if [ -z "${CLUSTER_LOGIN:-}" ] && [ -f "$ROOT/.env" ]; then
  CLUSTER_LOGIN="$(grep -E '^CLUSTER_LOGIN=' "$ROOT/.env" | cut -d= -f2- | tr -d '"'"'" || true)"
fi
: "${CLUSTER_LOGIN:?set CLUSTER_LOGIN=<user>@<login-host>}"
LOCAL_PORT="${LOCAL_PORT:-8000}"

read -r NODE PORT JOB < <(ssh "$CLUSTER_LOGIN" cat .stale-p2/vllm_node)
echo "vLLM job $JOB on $NODE:$PORT -> localhost:$LOCAL_PORT"

if command -v autossh >/dev/null; then
  exec autossh -M 0 -N -o ServerAliveInterval=30 -o ServerAliveCountMax=3 \
    -L "$LOCAL_PORT:$NODE:$PORT" "$CLUSTER_LOGIN"
fi
exec ssh -N -o ServerAliveInterval=30 -o ServerAliveCountMax=3 \
  -L "$LOCAL_PORT:$NODE:$PORT" "$CLUSTER_LOGIN"
