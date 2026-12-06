"""Stage E: run mini-swe-agent on (instance, condition, seed) triples.

Context delivery (DECISIONS.md): for every condition except `none`, the context file is
(1) rendered into the first user message inside one fixed wrapper and (2) written to
/testbed/AGENTS.md, hidden from git via .git/info/exclude. Any AGENTS.md hunk is stripped
from the submitted patch.

Outputs per run: phase2/runs/<condition>/s<seed>/<instance_id>/{traj.json,patch.diff,meta.json}.
A run is skipped when its meta.json exists with status "done"; runs that hit an
infrastructure error (model endpoint unreachable, Docker failure) get status
"infra_error" and are retried on the next invocation, never counted as unresolved.

Usage (WSL): python -m phase2.run --instances django__django-13023,... \
                 --conditions none,accurate --seeds 0 [--workers 4]
"""

from __future__ import annotations

import argparse
import base64
import concurrent.futures
import hashlib
import json
import os
import platform
import re
import sys
import time
import traceback
from importlib import metadata
from pathlib import Path
from typing import Any

import pandas as pd
import requests
import yaml

from phase1.config import ROOT, load_dotenv, phase2_config

P2 = ROOT / "phase2"
RUNS = P2 / "runs"
CONTEXT_DIR = P2 / "data" / "context"
VARIANTS_DIR = P2 / "data" / "variants"
CONTEXT_FILENAME = "AGENTS.md"

# The single fixed wrapper (identical across all context conditions).
CONTEXT_BLOCK = (
    "{% if context %}<agents_md>\n"
    "This repository contains an AGENTS.md file with project instructions:\n\n"
    "{{context}}\n"
    "</agents_md>\n\n"
    "{% endif %}"
)

INFRA_EXCEPTIONS = {"APIConnectionError", "ServiceUnavailableError", "InternalServerError",
                    "Timeout", "APITimeoutError", "CalledProcessError", "TimeoutExpired",
                    "BadGatewayError"}

_DIFF_SPLIT = re.compile(r"(?m)^(?=diff --git )")


# ------------------------------------------------------------------ pure helpers
def strip_context_hunks(patch: str, filename: str = CONTEXT_FILENAME) -> tuple[str, bool]:
    """Remove per-file diff sections that touch `filename`. Returns (patch, removed_any)."""
    if not patch:
        return patch or "", False
    parts = _DIFF_SPLIT.split(patch)
    kept, removed = [], False
    for part in parts:
        m = re.match(r"diff --git a/(\S+) b/(\S+)", part)
        if m and filename in (m.group(1), m.group(2)):
            removed = True
            continue
        kept.append(part)
    return "".join(kept), removed


def usage_totals(messages: list[dict]) -> tuple[int, int]:
    """Sum prompt/completion tokens over all model responses stored in the trajectory."""
    inp = out = 0
    for m in messages:
        resp = (m.get("extra") or {}).get("response")
        usage = resp.get("usage") if isinstance(resp, dict) else None
        if usage:
            inp += int(usage.get("prompt_tokens") or 0)
            out += int(usage.get("completion_tokens") or 0)
    return inp, out


def context_path(instance_id: str, group_id: str, condition: str) -> Path | None:
    if condition == "none":
        return None
    if condition == "accurate":
        return CONTEXT_DIR / group_id / CONTEXT_FILENAME
    return VARIANTS_DIR / instance_id / f"{condition}.md"


def write_context_command(text: str) -> str:
    b64 = base64.b64encode(text.encode("utf-8")).decode("ascii")
    return (f"echo {b64} | base64 -d > /testbed/{CONTEXT_FILENAME} && "
            f"grep -qxF {CONTEXT_FILENAME} .git/info/exclude 2>/dev/null || "
            f"echo {CONTEXT_FILENAME} >> .git/info/exclude")


def run_dir(condition: str, seed: int, instance_id: str) -> Path:
    return RUNS / condition / f"s{seed}" / instance_id


def is_done(d: Path) -> bool:
    meta = d / "meta.json"
    return meta.exists() and json.loads(meta.read_text(encoding="utf-8")).get("status") == "done"


# ------------------------------------------------------------------ agent setup
def build_agent_config(cfg: dict[str, Any]) -> dict[str, Any]:
    from minisweagent.config import builtin_config_dir

    base = yaml.safe_load((builtin_config_dir / "benchmarks" / "swebench.yaml").read_text())
    base["agent"]["instance_template"] = CONTEXT_BLOCK + base["agent"]["instance_template"]
    base["agent"]["step_limit"] = cfg["agent"]["step_limit"]
    base["agent"]["cost_limit"] = 0          # cost is 0 for a self-hosted model; tokens cap instead
    base["environment"]["timeout"] = cfg["agent"]["command_timeout_seconds"]
    m = cfg["model"]
    base["model"]["model_name"] = m["model_name"]
    base["model"]["cost_tracking"] = m["cost_tracking"]
    base["model"]["model_kwargs"] = {
        **base["model"]["model_kwargs"],
        "api_base": m["api_base"],
        "api_key": os.environ.get(m["api_key_env"], "EMPTY"),
        "temperature": m["temperature"],
        **(m.get("model_kwargs") or {}),
    }
    return base


def make_agent_class(max_tokens: int):
    from minisweagent.agents.default import DefaultAgent
    from minisweagent.exceptions import LimitsExceeded

    class TokenCappedAgent(DefaultAgent):
        def query(self) -> dict:
            if max_tokens and sum(usage_totals(self.messages)) >= max_tokens:
                raise LimitsExceeded({"role": "exit", "content": "TokenLimitExceeded",
                                      "extra": {"exit_status": "TokenLimitExceeded",
                                                "submission": ""}})
            return super().query()

    return TokenCappedAgent


def endpoint_ok(cfg: dict[str, Any]) -> bool:
    m = cfg["model"]
    key = os.environ.get(m["api_key_env"], "")
    try:
        r = requests.get(m["api_base"].rstrip("/") + "/models", timeout=15,
                         headers={"Authorization": f"Bearer {key}"} if key else {})
        return r.status_code == 200 and m["hf_id"] in [x["id"] for x in r.json().get("data", [])]
    except requests.RequestException:
        return False


def versions() -> dict[str, str]:
    out = {"python": platform.python_version()}
    for p in ("mini-swe-agent", "swebench", "litellm"):
        try:
            out[p] = metadata.version(p)
        except metadata.PackageNotFoundError:
            out[p] = "missing"
    return out


# ------------------------------------------------------------------ one run
def run_one(instance: dict, group_id: str, condition: str, seed: int,
            cfg: dict[str, Any], agent_cfg: dict[str, Any]) -> dict[str, Any]:
    from minisweagent.models import get_model
    from minisweagent.run.benchmarks.swebench import get_sb_environment

    iid = instance["instance_id"]
    d = run_dir(condition, seed, iid)
    d.mkdir(parents=True, exist_ok=True)
    cpath = context_path(iid, group_id, condition)
    context = cpath.read_text(encoding="utf-8") if cpath else ""
    m = cfg["model"]
    meta: dict[str, Any] = {
        "instance_id": iid, "group_id": group_id, "condition": condition, "seed": seed,
        "context_path": str(cpath.relative_to(ROOT)).replace("\\", "/") if cpath else None,
        "context_sha256": hashlib.sha256(context.encode()).hexdigest() if context else None,
        "model": {k: m.get(k) for k in ("hf_id", "revision", "quantization", "model_name",
                                        "temperature", "model_kwargs")},
        "step_limit": cfg["agent"]["step_limit"],
        "max_tokens_per_run": cfg["agent"]["max_tokens_per_run"],
        "versions": versions(),
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    agent_conf = json.loads(json.dumps(agent_cfg))
    agent_conf["model"]["model_kwargs"]["seed"] = seed
    agent_conf["agent"]["output_path"] = d / "traj.json"
    t0 = time.time()
    env = agent = None
    exit_status, submission, error = None, "", None
    try:
        env = get_sb_environment(agent_conf, instance)
        if context:
            out = env.execute({"command": write_context_command(context)})
            if out["returncode"] != 0:
                raise RuntimeError(f"writing {CONTEXT_FILENAME} failed: {out['output'][:300]}")
        model = get_model(config=agent_conf["model"])
        agent = make_agent_class(cfg["agent"]["max_tokens_per_run"])(
            model, env, **agent_conf["agent"])
        info = agent.run(instance["problem_statement"], context=context)
        exit_status, submission = info.get("exit_status"), info.get("submission") or ""
        if context:  # did the agent modify the on-disk context file? (RQ4 signal)
            h = env.execute({"command": f"sha256sum {CONTEXT_FILENAME} 2>/dev/null | cut -c1-64"})
            meta["context_file_edited"] = h["output"].strip() != meta["context_sha256"]
    except Exception as e:  # noqa: BLE001 - recorded, not swallowed
        exit_status, error = type(e).__name__, f"{e}\n{traceback.format_exc()[-2000:]}"
    finally:
        if env is not None:
            env.cleanup()
    patch, stripped = strip_context_hunks(submission)
    messages = agent.messages if agent else []
    inp, outp = usage_totals(messages)
    meta.update({
        "finished_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "wall_time_s": round(time.time() - t0, 1),
        "steps": agent.n_calls if agent else 0,
        "input_tokens": inp, "output_tokens": outp,
        "exit_status": exit_status, "error": error,
        "patch_empty": not patch.strip(), "context_hunk_stripped": stripped,
        "status": "infra_error" if exit_status in INFRA_EXCEPTIONS else "done",
    })
    (d / "patch.diff").write_text(patch, encoding="utf-8")
    (d / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


# ------------------------------------------------------------------ CLI
def load_instances(ids: list[str]) -> tuple[dict[str, dict], dict[str, str]]:
    tmeta = json.loads((P2 / "data" / "tasks_meta.json").read_text(encoding="utf-8"))
    snap = ROOT / "data" / "raw" / "swebench_verified" / tmeta["revision"]
    files = json.loads((snap / "snapshot.json").read_text(encoding="utf-8"))["files"]
    df = pd.concat([pd.read_parquet(snap / f) for f in files])
    df = df[df.instance_id.isin(ids)]
    missing = set(ids) - set(df.instance_id)
    if missing:
        raise SystemExit(f"unknown instance ids: {sorted(missing)}")
    tasks = pd.read_csv(P2 / "data" / "tasks.csv")
    groups = dict(zip(tasks.instance_id, tasks.group_id))
    rows = {r["instance_id"]: {k: (v.tolist() if hasattr(v, "tolist") else v) for k, v in r.items()}
            for r in df.to_dict("records")}
    return rows, groups


def parse_list(spec: str) -> list[str]:
    if spec.startswith("@"):
        return [x.strip() for x in Path(spec[1:]).read_text(encoding="utf-8").split() if x.strip()]
    return [x.strip() for x in spec.split(",") if x.strip()]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--instances", required=True, help="comma list or @file")
    ap.add_argument("--conditions", required=True, help="comma list")
    ap.add_argument("--seeds", required=True, help="comma list of ints")
    ap.add_argument("--workers", type=int, default=None)
    args = ap.parse_args(argv)
    load_dotenv()
    cfg = phase2_config()
    if cfg["paid_api"]:
        raise SystemExit("paid_api is enabled in config.yaml; refusing (project rule 5)")
    missing = [k for k in ("hf_id", "model_name", "temperature") if cfg["model"].get(k) is None]
    if missing:
        raise SystemExit(f"config.yaml phase2.model missing: {missing}")
    ids, conds = parse_list(args.instances), parse_list(args.conditions)
    seeds = [int(s) for s in parse_list(args.seeds)]
    bad = [c for c in conds if c not in cfg["conditions"]]
    if bad:
        raise SystemExit(f"unknown conditions: {bad}")
    instances, groups = load_instances(ids)

    jobs = []  # seed-major order: a cutoff leaves a balanced design
    for seed in seeds:
        for iid in ids:
            for cond in conds:
                if is_done(run_dir(cond, seed, iid)):
                    continue
                cpath = context_path(iid, groups[iid], cond)
                if cpath and not cpath.exists():
                    raise SystemExit(f"missing context file for {iid}/{cond}: {cpath}")
                jobs.append((iid, cond, seed))
    print(f"{len(jobs)} runs to do ({len(ids)} instances x {len(conds)} conditions x "
          f"{len(seeds)} seeds, minus completed)")
    if not jobs:
        return 0
    if not endpoint_ok(cfg):
        raise SystemExit("model endpoint not reachable or wrong model; run phase2.check_env")
    agent_cfg = build_agent_config(cfg)
    workers = args.workers or cfg["agent"]["workers"]
    n_infra = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(run_one, instances[i], groups[i], c, s, cfg, agent_cfg): (i, c, s)
                for i, c, s in jobs}
        for k, fut in enumerate(concurrent.futures.as_completed(futs), 1):
            i, c, s = futs[fut]
            meta = fut.result()
            n_infra += meta["status"] == "infra_error"
            print(f"[{k}/{len(jobs)}] {i} {c} s{s}: {meta['exit_status']} "
                  f"steps={meta['steps']} tok={meta['input_tokens']}+{meta['output_tokens']} "
                  f"{meta['wall_time_s']}s{' INFRA_ERROR' if meta['status'] != 'done' else ''}")
    if n_infra:
        print(f"{n_infra} runs hit infrastructure errors; re-run the same command to retry them")
    return 1 if n_infra else 0


if __name__ == "__main__":
    sys.exit(main())
