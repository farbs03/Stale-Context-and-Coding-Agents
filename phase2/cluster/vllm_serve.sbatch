#!/bin/bash
# Serve the Phase 2 agent model with vLLM on one A100 (40 GB).
#
# Submit from a cluster login node (account/partition stay off git):
#   sbatch --account=<acct> --partition=<gpu-partition> phase2/cluster/vllm_serve.sbatch
#
# Required environment (export before sbatch, or put in ~/.stale-p2/env):
#   MODEL          HF model id (must match config.yaml phase2.model.hf_id)
#   REVISION       exact HF commit sha (phase2.model.revision)
#   VLLM_VENV      path to a venv/conda env with vllm installed
#   VLLM_API_KEY   shared secret; the port is reachable by other cluster users
#   TOOL_CALL_PARSER  vLLM tool parser matching the model (e.g. hermes, qwen3_coder,
#                  mistral); mini-swe-agent 2.x issues bash commands as tool calls
# Optional: MAX_MODEL_LEN (65536), PORT (8000), HF_HOME (default $SCRATCH/hf or ~/hf)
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
PORT="${PORT:-8000}"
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
  --max-num-seqs 4 \
  --enable-auto-tool-choice --tool-call-parser "$TOOL_CALL_PARSER" \
  --host 0.0.0.0 --port "$PORT" \
  --api-key "$VLLM_API_KEY"
