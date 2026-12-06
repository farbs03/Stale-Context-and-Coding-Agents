# Cluster setup handoff: vLLM server for the Phase 2 agent model

Give this file to a coding agent running on the HPC cluster (login node), or follow it by hand.

## Goal

Serve **`Qwen/Qwen3.6-27B-FP8`** at revision **`a56219b8202864dc6d3e565be5ff1eea01f54cb4`**
with vLLM on **one A100 40 GB**. The server must expose an OpenAI-compatible API with
**tool calling** enabled.

The researcher's laptop will reach it through an SSH tunnel:
`ssh -L 8000:<gpu-node>:8000 <login-node>`. On the laptop, a coding agent
(mini-swe-agent) will send ~500–700 runs of SWE-bench tasks over the next 5 days, up to
4 at a time.

The model id, revision, sampling settings and parser are fixed by the experiment design.
**Do not substitute anything without the researcher's approval.**

## Rules for the agent doing this setup

1. **Secrets.**
   - Never print, log, echo, or commit `VLLM_API_KEY` or any Hugging Face token. Write
     them only to `~/.stale-p2/env` (mode 600).
   - The researcher reads the key themselves with `cat ~/.stale-p2/env`.
   - The model is not gated, so no HF token is needed.
2. **Allocation.**
   - Use one GPU.
   - You may submit **test jobs of at most 1 hour**, and cancel each one (`scancel`) when
     done.
   - **Ask the researcher before submitting the 24-hour serving job.** It burns allocation
     while idle.
3. **Footprint.**
   - Touch only these locations: `~/.stale-p2/`, the venv directory you create, and the
     Hugging Face cache directory (on scratch).
   - Do not install system packages, change shell rc files, or modify other users'
     files.
4. **Report failures as failures.**
   - If the primary model does not run, stop and report the exact error (step 6).
   - Testing a fallback for information is fine. **Never make a fallback the serving
     model on your own.** The researcher must approve it and update the laptop config to
     match.
5. **Check the cluster's documentation.** Use `man`, `--help`, and the cluster's user
   guide rather than guessing scheduler flags, module names, or scratch paths. The
   commands below are typical Slurm and Lmod examples; adapt them.

## Steps

### 0. Discover the environment (login node)

Record each answer for the final report:

- **Scheduler and GPU partitions:** `sinfo -o "%P %G %l %D"`. Find partitions with A100
  40 GB GPUs and their maximum walltime. A 24 h job must be allowed; if it isn't, report
  the real limit.
- **Account to charge:**
  - Ask the researcher, or list your associations with
    `sacctmgr -n show assoc user=$USER format=account,partition`.
  - Clusters often have a balance tool (e.g. `slist`, `mybalance`); check the docs.
  - Do not write the account name into any file that will be committed.
- **Modules:** `module avail`, or `module spider python` / `module spider cuda`. You need
  Python 3.10–3.12; vLLM wheels bundle their own CUDA runtime.
- **Scratch directory:** e.g. `$SCRATCH`, `$RCAC_SCRATCH`, or `/scratch/...`. Check its
  quota. The model needs about 31 GB, and the venv about 10 GB.
- **Login-node hostname:** the researcher will SSH to it, as `CLUSTER_LOGIN=<user>@<host>`.

### 1. Python environment with vLLM ≥ 0.19.0

1. Create a venv on scratch or project storage, not in a small home quota. Example:
   `module load python/3.11`, then `python -m venv $SCRATCH/venvs/vllm`, then
   `source $SCRATCH/venvs/vllm/bin/activate`.
2. Run `pip install -U pip`, then `pip install "vllm>=0.19.0"`. The model card states
   0.19.0 or later is recommended for Qwen3.6.
3. On a **GPU node**, check that the NVIDIA driver supports the CUDA version of the
   installed torch wheel: compare `nvidia-smi` with
   `python -c "import torch; print(torch.version.cuda, torch.cuda.is_available())"`.
4. Record the versions from
   `python -c "import vllm, torch; print(vllm.__version__, torch.__version__)"`.

### 2. Download the weights at the pinned revision (login node)

```bash
export HF_HOME=$SCRATCH/hf          # adapt to the scratch path found in step 0
pip install -U "huggingface_hub[cli]"
hf download Qwen/Qwen3.6-27B-FP8 --revision a56219b8202864dc6d3e565be5ff1eea01f54cb4
# (older huggingface_hub: huggingface-cli download ... --revision ...)
```

The download is about 31 GB. If login nodes forbid long downloads, do it in a CPU job or
a data-transfer node, per the cluster's docs.

Find out whether **compute nodes have internet access** (`curl -sI https://huggingface.co`
inside a job). If they don't, set `HF_HUB_OFFLINE=1` in the env file (step 3).

### 3. Env file and API key

```bash
mkdir -p ~/.stale-p2 && chmod 700 ~/.stale-p2
umask 077
cat > ~/.stale-p2/env <<EOF
MODEL=Qwen/Qwen3.6-27B-FP8
REVISION=a56219b8202864dc6d3e565be5ff1eea01f54cb4
VLLM_VENV=<absolute path of the venv from step 1>
VLLM_API_KEY=$(openssl rand -hex 24)
TOOL_CALL_PARSER=qwen3_coder
EXTRA_ARGS="--reasoning-parser qwen3 --language-model-only"
MAX_MODEL_LEN=65536
MAX_NUM_SEQS=4
GPU_MEM_UTIL=0.92
PORT=8000
HF_HOME=<the HF_HOME from step 2>
# HF_HUB_OFFLINE=1   # uncomment if compute nodes have no internet
EOF
chmod 600 ~/.stale-p2/env
```

The key is generated inside the file and never shown. Don't `cat` it in your own output.

### 4. Install the job script

Save the following as `~/.stale-p2/vllm_serve.sbatch`. It is identical to
`phase2/cluster/vllm_serve.sbatch` in the project repo.

```bash
#!/bin/bash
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
```

If the cluster needs it, add a `--constraint`, a GPU-type gres (e.g. `--gres=gpu:a100:1`),
or a `module load` line. Keep the rest unchanged.

### 5. One-hour test job

```bash
cd ~/.stale-p2
sbatch --time=01:00:00 --account=<acct> --partition=<a100-partition> vllm_serve.sbatch
squeue -u $USER                       # wait for RUNNING
tail -f stale-p2-vllm-<jobid>.out     # wait for "Application startup complete"
```

**Read the log** and record:

- the GPU name and memory from `nvidia-smi`, which must be an A100 with about 40 GB;
- the vLLM version;
- which FP8 path was used. Note any warning that FP8 is emulated, uses Marlin
  weight-only kernels, or is unsupported on compute capability 8.0;
- the KV-cache size and the line **"Maximum concurrency for 65536 tokens per request:
  N.NNx"**. 4x or more is ideal; 2x or more is acceptable.
- any errors.

**Then test the API from the login node.** Read the key without printing it:

```bash
source ~/.stale-p2/env
read -r NODE PORT JOB < ~/.stale-p2/vllm_node
H="Authorization: Bearer $VLLM_API_KEY"
```

(a) **Model list.** This must list `Qwen/Qwen3.6-27B-FP8`:

```bash
curl -s -H "$H" http://$NODE:$PORT/v1/models
```

(b) **Tool call with thinking off.** The reply must contain `tool_calls` with function
`bash`, and no `<think>` text:

```bash
curl -s -H "$H" -H 'Content-Type: application/json' http://$NODE:$PORT/v1/chat/completions -d '{
  "model": "Qwen/Qwen3.6-27B-FP8",
  "messages": [{"role": "user", "content": "List the files in the current directory using the bash tool."}],
  "tools": [{"type": "function", "function": {"name": "bash", "description": "Execute a bash command",
     "parameters": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}}}],
  "temperature": 0.7, "top_p": 0.8, "top_k": 20, "presence_penalty": 1.5,
  "chat_template_kwargs": {"enable_thinking": false}, "max_tokens": 256}'
```

(c) **Seed reproducibility.** Send the same request twice with `"seed": 1` added, and
report whether the two replies are identical. This is informational; either answer is
fine.

(d) **Throughput.** Time a request with `"max_tokens": 512` and a prompt asking for a long
answer. Report completion tokens divided by seconds, from `usage` and wall time.

(e) **Tunnel path.** Steps (a)–(d) already prove the login node can reach
`$NODE:$PORT`, which is what the tunnel needs. Report whether that worked.

Finally, `scancel <jobid>`.

### 6. If something fails

Change one thing at a time, and record each attempt and its error.

- **Out of memory at load or KV-cache allocation:**
  1. `GPU_MEM_UTIL=0.95`.
  2. Add `--kv-cache-dtype fp8` to `EXTRA_ARGS`.
  3. `MAX_MODEL_LEN=49152`.

  Report the final values. Do not lower `MAX_NUM_SEQS` without reporting it.
- **The FP8 checkpoint will not load or run on the A100** (unsupported block-FP8 kernels
  on compute capability 8.0):
  - Stop and report the exact error.
  - For information only, you may test fallback B the same way:
    `mistralai/Devstral-Small-2-24B-Instruct-2512` with `TOOL_CALL_PARSER=mistral` and
    `EXTRA_ARGS=""`. Follow its model card for any extra flags, and pin its current
    commit sha from `https://huggingface.co/api/models/<repo>`.
  - Report both results. **Do not serve the fallback for real without the researcher's
    approval.**
- **Tool calls come back as plain text** instead of `tool_calls`: check the vLLM version
  and that `--enable-auto-tool-choice --tool-call-parser qwen3_coder` are in the command
  line printed in the log.

### 7. Serving job (only after the researcher says go)

```bash
cd ~/.stale-p2
sbatch --account=<acct> --partition=<a100-partition> vllm_serve.sbatch   # 24 h
```

When it shows "Application startup complete", tell the researcher. On the laptop, they
run the tunnel watcher in WSL. It reads `~/.stale-p2/vllm_node` over SSH to find the node.
(Superseded after setup: the server now runs as a standby-job chain and the laptop uses
`phase2/cluster/stale_tunnel.sh`; see `LAPTOP_HANDOFF.md`.)

When the job ends, resubmit the same command. The node may change; rerunning the tunnel
handles that, and the laptop runs are resumable.

## Report back to the researcher

Fill this in. Include no secrets and no account names unless the researcher asks.

```
cluster / login host (for CLUSTER_LOGIN):
A100 partition, max walltime, 24h allowed?:
GPU (nvidia-smi name, memory), driver / CUDA:
python, vllm, torch versions; venv path:
HF_HOME path; compute nodes have internet? (HF_HUB_OFFLINE set?):
model + revision loaded (confirm a56219b8...):
FP8 path / warnings on A100:
"Maximum concurrency for 65536 tokens per request":
final GPU_MEM_UTIL / MAX_MODEL_LEN / MAX_NUM_SEQS / EXTRA_ARGS:
(a) models list ok?  (b) tool call ok, no <think>?  (c) seed identical?  (d) tokens/s:
login node -> compute node port reachable?:
deviations from this file, and why:
fallback tested? result:
```

The researcher will copy `VLLM_API_KEY` from `~/.stale-p2/env` into the laptop project's
`.env` by hand, along with `CLUSTER_LOGIN`.
