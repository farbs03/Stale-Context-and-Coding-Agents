"""Stage E: score finished agent runs with the SWE-bench harness and build results.csv.

For each (condition, seed), runs with status "done" and no verdict yet are written to one
predictions JSONL and evaluated in a fresh harness run (`run_id` p2_<cond>_s<seed>_<time>)
against the pinned dataset snapshot. Each run's verdict goes to
phase2/runs/<cond>/s<seed>/<iid>/eval.json; phase2/results/results.csv is then rebuilt from
all run directories (meta.json + eval.json), so re-running is safe.

Verdicts: `resolved` comes only from the harness's per-instance report.json. Empty patches
are unresolved without a harness call (the harness does not test them either). A missing
report or a harness infra failure is recorded as eval_status harness_error / infra_failure
with resolved empty, never guessed.

Usage (WSL): python -m phase2.evaluate [--conditions c,...] [--seeds s,...] [--workers 4]
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pandas as pd

from phase1.config import ROOT, phase2_config
from phase2.run import RUNS, parse_list

P2 = ROOT / "phase2"
HARNESS_DIR = P2 / "harness"
RESULTS = P2 / "results" / "results.csv"

RESULT_COLUMNS = [
    "instance_id", "group_id", "condition", "seed", "status", "exit_status", "resolved",
    "eval_status", "harness_run_id", "steps", "input_tokens", "output_tokens", "wall_time_s",
    "active_time_s", "interrupted", "n_outages", "patch_empty", "context_hunk_stripped",
    "context_file_edited", "vllm_version",
]


def model_label(condition: str, seed: int) -> str:
    """Harness `model_name_or_path`; also its log subdirectory name (no slashes)."""
    return f"p2_{condition}_s{seed}"


def prediction(instance_id: str, condition: str, seed: int, patch: str) -> dict[str, str]:
    return {"instance_id": instance_id, "model_name_or_path": model_label(condition, seed),
            "model_patch": patch}


def read_verdict(report_path: Path, instance_id: str) -> dict[str, Any]:
    """Per-instance harness report -> {resolved, eval_status}."""
    if not report_path.exists():
        return {"resolved": None, "eval_status": "harness_error"}
    rep = json.loads(report_path.read_text(encoding="utf-8")).get(instance_id, {})
    if rep.get("infra_failure"):
        return {"resolved": None, "eval_status": "infra_failure"}
    if not rep.get("patch_successfully_applied", False):
        return {"resolved": False, "eval_status": "patch_failed_to_apply"}
    return {"resolved": bool(rep.get("resolved")), "eval_status": "evaluated"}


def pending_runs(condition: str, seed: int) -> list[Path]:
    base = RUNS / condition / f"s{seed}"
    if not base.exists():
        return []
    out = []
    for d in sorted(p for p in base.iterdir() if p.is_dir()):
        meta = d / "meta.json"
        if (meta.exists() and json.loads(meta.read_text(encoding="utf-8")).get("status") == "done"
                and not (d / "eval.json").exists()):
            out.append(d)
    return out


def dataset_path() -> Path:
    tmeta = json.loads((P2 / "data" / "tasks_meta.json").read_text(encoding="utf-8"))
    snap = ROOT / "data" / "raw" / "swebench_verified" / tmeta["revision"]
    files = json.loads((snap / "snapshot.json").read_text(encoding="utf-8"))["files"]
    if len(files) != 1:
        raise SystemExit(f"expected one parquet file in the snapshot, got {files}")
    return snap / files[0]


def evaluate_group(condition: str, seed: int, workers: int, timeout_s: int) -> int:
    dirs = pending_runs(condition, seed)
    if not dirs:
        return 0
    stamp = time.strftime("%Y%m%d-%H%M%S")
    run_id = f"{model_label(condition, seed)}_{stamp}"
    preds, ids = [], []
    for d in dirs:
        iid = d.name
        patch = (d / "patch.diff").read_text(encoding="utf-8")
        if not patch.strip():
            write_eval(d, {"resolved": False, "eval_status": "empty_patch", "harness_run_id": None})
            continue
        preds.append(prediction(iid, condition, seed, patch))
        ids.append(iid)
    if preds:
        HARNESS_DIR.mkdir(parents=True, exist_ok=True)
        pred_file = HARNESS_DIR / f"{run_id}.jsonl"
        pred_file.write_text("".join(json.dumps(p) + "\n" for p in preds), encoding="utf-8")
        cmd = [sys.executable, "-m", "swebench.harness.run_evaluation",
               "-d", str(dataset_path()), "-s", "test", "-p", str(pred_file),
               "-id", run_id, "--max_workers", str(workers), "-t", str(timeout_s),
               "--report_dir", ".", "-i", *ids]
        print(f"harness {run_id}: {len(ids)} predictions")
        proc = subprocess.run(cmd, cwd=HARNESS_DIR)
        if proc.returncode != 0:
            print(f"harness exited {proc.returncode}; missing reports are recorded as harness_error")
        for iid in ids:
            rp = (HARNESS_DIR / "logs" / "run_evaluation" / run_id / model_label(condition, seed)
                  / iid / "report.json")
            v = read_verdict(rp, iid)
            write_eval(RUNS / condition / f"s{seed}" / iid, {**v, "harness_run_id": run_id})
    return len(dirs)


def write_eval(d: Path, verdict: dict[str, Any]) -> None:
    verdict = {**verdict, "evaluated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    (d / "eval.json").write_text(json.dumps(verdict, indent=2), encoding="utf-8")


def result_row(meta: dict[str, Any], ev: dict[str, Any] | None) -> dict[str, Any]:
    ev = ev or {}
    outages = meta.get("outages") or []
    row = {k: meta.get(k) for k in RESULT_COLUMNS}
    row.update({"resolved": ev.get("resolved"), "eval_status": ev.get("eval_status", "not_evaluated"),
                "harness_run_id": ev.get("harness_run_id"), "n_outages": len(outages),
                "interrupted": bool(outages),
                "active_time_s": meta.get("active_time_s", meta.get("wall_time_s"))})
    return row


def build_results() -> pd.DataFrame:
    rows = []
    for meta_path in sorted(RUNS.glob("*/s*/*/meta.json")):
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        ev_path = meta_path.with_name("eval.json")
        ev = json.loads(ev_path.read_text(encoding="utf-8")) if ev_path.exists() else None
        rows.append(result_row(meta, ev))
    df = pd.DataFrame(rows, columns=RESULT_COLUMNS)
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(RESULTS, index=False)
    return df


def main(argv: list[str] | None = None) -> int:
    cfg = phase2_config()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--conditions", default=",".join(cfg["conditions"]))
    ap.add_argument("--seeds", default=",".join(str(s) for s in cfg["seeds"]))
    ap.add_argument("--workers", type=int, default=cfg["eval"]["harness_workers"])
    args = ap.parse_args(argv)
    n = 0
    for seed in [int(s) for s in parse_list(args.seeds)]:
        for cond in parse_list(args.conditions):
            n += evaluate_group(cond, seed, args.workers, cfg["eval"]["test_timeout_seconds"])
    df = build_results()
    done = df[df.status == "done"]
    print(f"evaluated {n} new runs; results.csv: {len(df)} rows, {len(done)} done, "
          f"{int((done.resolved == True).sum())} resolved, "  # noqa: E712 - None-safe
          f"{int(done.resolved.isna().sum())} without a verdict")
    return 0


if __name__ == "__main__":
    sys.exit(main())
