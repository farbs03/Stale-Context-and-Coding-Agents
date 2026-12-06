#!/bin/bash
# Serve the Phase 2 agent model with vLLM on one A100 (40 GB).
#
# NOTE: original single 24 h job template. The server actually running is a self-requeueing
# chain of 4 h standby jobs with GPU_MEM_UTIL=0.95 and --kv-cache-dtype fp8 (set up on the
# cluster; see LAPTOP_HANDOFF.md and config.yaml phase2.model.server).
#
# Submit from a cluster login node (account/partition stay off git):
#   sbatch --account=<acct> --partition=<gpu-partition> phase2/cluster/vllm_serve.sbatch
#
# Required environment (put in ~/.stale-p2/env, chmod 600):
#   MODEL          HF model id (must match config.yaml phase2.model.hf_id)
#   REVISION       exact HF commit sha (phase2.model.revision)
#   VLLM_VENV      path to a venv with vllm installed
#   VLLM_API_KEY   shared secret; the port is reachable by other cluster users
#   TOOL_CALL_PARSER  vLLM tool parser matching the model (Qwen3.6: qwen3_coder);
#                  mini-swe-agent 2.x issues bash commands as tool calls
# Optional: MAX_MODEL_LEN (65536), MAX_NUM_SEQS (4), GPU_MEM_UTIL (0.92), PORT (8000),
#           HF_HOME (default $SCRATCH/hf or ~/hf), HF_HUB_OFFLINE (1 if compute nodes
#           have no internet and the weights are pre-downloaded), EXTRA_ARGS (extra
#           `vllm serve` flags; Qwen3.6: "--reasoning-parser qwen3 --language-model-only")
#
#SBATCH --job-name=stale-p2-vllm
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=8
#SBATCH --mem=64G
#SBATCH --time=24:00:00
#SBATCH --output=%x-%j.out

set -euo pipefail
[ -f "$HOME/.stale-p2/env" ] && source "$HOME/.stale-p2/env"
: "${MODEL:?set MODEL}" "${REVISION:?set REVISION}" "${VLLM_VENV:?set VLLM_VENV}"
: "${VLLM_API_KEY:?set VLLM_API_KEY}" "${TOOL_CALL_PARSER:?set TOOL_CALL_PARSER}"
MAX_MODEL_LEN="${MAX_MODEL_LEN:-65536}"
MAX_NUM_SEQS="${MAX_NUM_SEQS:-4}"
GPU_MEM_UTIL="${GPU_MEM_UTIL:-0.92}"
PORT="${PORT:-8000}"
read -r -a EXTRA <<< "${EXTRA_ARGS:-}"
export HF_HOME="${HF_HOME:-${SCRATCH:-$HOME}/hf}"

source "$VLLM_VENV/bin/activate"
mkdir -p "$HOME/.stale-p2"
# The laptop's tunnel script reads this to find the compute node.
echo "$(hostname) $PORT $SLURM_JOB_ID" > "$HOME/.stale-p2/vllm_node"

nvidia-smi --query-gpu=name,memory.total --format=csv
python -c "import vllm; print('vllm', vllm.__version__)"

exec vllm serve "$MODEL" \
  --revision "$REVISION" \
  --max-model-len "$MAX_MODEL_LEN" \
  --max-num-seqs "$MAX_NUM_SEQS" \
  --gpu-memory-utilization "$GPU_MEM_UTIL" \
  --enable-auto-tool-choice --tool-call-parser "$TOOL_CALL_PARSER" \
  --host 0.0.0.0 --port "$PORT" \
  --api-key "$VLLM_API_KEY" \
  "${EXTRA[@]}"
