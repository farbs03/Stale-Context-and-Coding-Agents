# Laptop handoff: connect mini-swe-agent to the cluster vLLM server

Give this file to the coding agent on the researcher's laptop (WSL). It is the
counterpart to the cluster setup handoff, which is now done.

## Where things stand

The cluster side is set up and tested:

- **Model:** `Qwen/Qwen3.6-27B-FP8`, pinned to revision `a56219b8202864dc6d3e565be5ff1eea01f54cb4`.
- **Server:** vLLM 0.34.0 on one A100 40 GB, with an OpenAI-compatible API and an API key.
- **Tool calling:** enabled through the `qwen3_coder` parser, with reasoning parser `qwen3`.
- **Server settings:** `MAX_MODEL_LEN=65536` and `MAX_NUM_SEQS=4`, so up to **4 concurrent requests**.
- **Deviations from the original design** (the researcher decides whether to keep them):
  - `GPU_MEM_UTIL` is 0.95 instead of 0.92.
  - `--kv-cache-dtype fp8` was added, because without it only about 1 full-length request fit at a time.
  - With these changes there is room for 3.45 full-length (65,536-token) requests at once.
- **Tested:** model list, a tool call with thinking off (returned `bash` → `ls -la`, no `<think>`), identical output for `seed` 1, and throughput.
  - Throughput is about 39 tokens/s for one request, and about 150 tokens/s in total across 4 concurrent requests.

**How the server runs:** it runs as a chain of 4-hour Slurm jobs on the cluster's
low-priority "standby" queue, and each job queues the next one itself. Consequences:

- The server **restarts about every 4 hours, possibly on a different compute node.**
- At each restart it is offline for about 5–10 minutes or longer, depending on the queue: requests in progress fail, and the node name changes.
- The chain stops by itself at a set end date, after an early crash, or when the
  researcher creates `~/.stale-p2/STOP` on the cluster.

Until the researcher starts the chain, no server is running and the watcher reports `WAITING`.

## Rules

1. **Secrets.**
   - Never print, log, or commit `VLLM_API_KEY`. The researcher puts it in the project's `.env` by hand.
   - Read it from `.env` only to configure the client, or for the smoke test below, without echoing it.
2. **Leave the cluster side alone.**
   - Do not submit, cancel, or modify Slurm jobs.
   - Do not create or remove the `STOP` file.
   - Do not edit anything under `~/.stale-p2/` on the cluster.
   - If the cluster side needs a change, report it to the researcher.
3. **Do not change the experiment.**
   - Keep the model id, sampling settings, and parser as they are.
   - Keep concurrency at **4 at most**.
   - Ask before deviating from any of these.
4. **Report failures as failures.** Do not work around a broken server by switching models or endpoints.

## 1. Files and config

- The watcher script is `phase2/cluster/stale_tunnel.sh`, copied from the cluster.
  - Run it with `bash`; it may not have execute permission after copying from Windows.
- `.env` in the project root must contain these lines, which the researcher fills in:
  ```
  CLUSTER_LOGIN=<user>@gilbreth.rcac.purdue.edu
  VLLM_API_KEY=<from ~/.stale-p2/env on the cluster>
  ```
- Point mini-swe-agent's model config at the tunnel:
  - base URL: `http://localhost:8000/v1`
  - model: `Qwen/Qwen3.6-27B-FP8`, the exact string the server lists
  - API key: `VLLM_API_KEY`
- **Set sampling settings explicitly on every request.** If a request leaves them out,
  the server falls back to the model's own defaults (`temperature 1.0`, `top_p 0.95`), not the experiment's.
  These are the values used in testing:
  - `temperature 0.7`, `top_p 0.8`, `top_k 20`, `presence_penalty 1.5`
  - `chat_template_kwargs: {"enable_thinking": false}`

  Use whatever the experiment design specifies; if it differs from these values, ask the researcher.
- **Do not run the old `phase2/cluster/tunnel.sh` alongside the watcher.** Both use local port 8000.

## 2. Start the tunnel watcher

The watcher holds one SSH connection to the cluster and does the following:

- Reads `~/.stale-p2/vllm_node` (`<node> <port> <jobid>`) and the job's state every 30 seconds.
- Points `localhost:8000` at whichever node is serving.
- Checks readiness with `GET /health`, which does not use the API key.

1. **Log in once.** This step is interactive (password, Duo, or SSH key), so **the researcher must do it in a terminal**:
   ```bash
   bash phase2/cluster/stale_tunnel.sh login
   ```
2. **Run the watcher** in the background and follow its output:
   ```bash
   bash phase2/cluster/stale_tunnel.sh watch > logs/tunnel.log 2>&1 &
   ```
   Other subcommands:
   - `status` does one check.
   - `stop` closes the tunnel and the SSH connection.

The watcher prints one line whenever the state changes, plus a heartbeat every 30 minutes:

| Line | Meaning | What you do |
|---|---|---|
| `READY <node> <job>` | The server answers through the tunnel | Run tasks, at most 4 at a time |
| `STARTING <node> <job>` | Job is running and the model is loading (about 3–6 min) | Hold new runs |
| `WAITING job … is PENDING/NONE` | Between chain jobs, or queued | Hold new runs and wait |
| `WAITING … STOP file set` | The chain has halted on purpose or after a crash | Stop and tell the researcher; do not restart anything |
| `NEEDS_LOGIN` | The SSH connection dropped (e.g. the laptop slept) and could not reconnect on its own | Stop and ask the researcher to run `stale_tunnel.sh login` |
| `ERROR cannot forward localhost:8000` | Something else holds port 8000 (e.g. old `tunnel.sh`) | Report it; do not kill processes you did not start |

## 3. Smoke test, the first time the watcher reports `READY`

Run these without echoing the key:

```bash
set -a; source .env; set +a
H="Authorization: Bearer $VLLM_API_KEY"
curl -s -H "$H" http://localhost:8000/v1/models          # must list Qwen/Qwen3.6-27B-FP8
curl -s -H "$H" -H 'Content-Type: application/json' http://localhost:8000/v1/chat/completions -d '{
  "model": "Qwen/Qwen3.6-27B-FP8",
  "messages": [{"role": "user", "content": "List the files in the current directory using the bash tool."}],
  "tools": [{"type": "function", "function": {"name": "bash", "description": "Execute a bash command",
     "parameters": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}}}],
  "temperature": 0.7, "top_p": 0.8, "top_k": 20, "presence_penalty": 1.5,
  "chat_template_kwargs": {"enable_thinking": false}, "max_tokens": 256}'
```

Expected:

- The second call returns `tool_calls` with function `bash`, `content` null, and no `<think>`.
- Then run **one** SWE-bench task end to end before starting a batch.

**Untested assumption:** the watcher assumes `/health` works without the key.

- **Symptom if wrong:** the watcher stays on `STARTING` while `curl` with the key to `/v1/models` succeeds.
- **What to do:** report it to the researcher, who will have the script switched to an authenticated check.

## 4. Running the batch

The batch is about 500–700 SWE-bench runs over about 5 days, with up to 4 running at once.

- Only start new runs while the latest watcher line is `READY`.
- **Every ~4 hours the server goes away mid-run.** When that happens:
  - Treat connection errors and HTTP 5xx during `STARTING` or `WAITING` as an interruption, not a task failure.
  - Re-queue the interrupted runs once the watcher reports `READY` again; the runs can be resumed.
  - If mini-swe-agent's retry logic would mark an interrupted run as failed, fix that first. For example, gate it on the watcher's state, or retry with backoff for at least 20 minutes.
  - Keep a record of which runs were interrupted.
- Do not raise concurrency above 4. The server's limit is 4 sequences at a time, so extra requests only wait in its queue.
- Expect roughly 35–40 tokens/s per request at 4-way concurrency. It will be slower with long contexts.

## 5. Report back to the researcher

```
watcher started? login method (key / Duo):
first READY seen (node, time):
smoke test: models list ok? tool call ok, no <think>?
/health assumption held?
one end-to-end SWE-bench task ok?
batch progress: completed / interrupted-and-requeued / failed:
restarts observed and typical downtime:
anything that needed the cluster side changed:
```
