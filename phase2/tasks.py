"""Stage B: snapshot SWE-bench Verified and build the Django task table.

Downloads the dataset's parquet file(s) at a pinned Hugging Face revision into
data/raw/swebench_verified/<sha>/ (never modified afterwards), then writes
phase2/data/tasks.csv with one row per instance of the configured repos, grouped by
(repo, version). The `n_groups` largest groups are marked `in_pool`.

Usage: python -m phase2.tasks [--revision <sha>]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import requests

from phase1.config import DATA_RAW, DATA_REPOS, ROOT, phase2_config
from phase1.gitutil import GitError, git

P2_DATA = ROOT / "phase2" / "data"
RAW_DIR = DATA_RAW / "swebench_verified"
HF = "https://huggingface.co"

DIFF_HEADER = re.compile(r"^diff --git a/(\S+) b/(\S+)$", re.M)


def patch_files(patch: str) -> list[str]:
    """Files touched by a unified git diff (post-image path; pre-image for deletions)."""
    out: list[str] = []
    for a, b in DIFF_HEADER.findall(patch or ""):
        path = b if b != "/dev/null" else a
        if path not in out:
            out.append(path)
    return out


def module_of(path: str, depth: dict[str, int]) -> str:
    """Directory of `path` truncated to depth[top-level dir] components ('.' for root files)."""
    parts = path.split("/")[:-1]
    if not parts:
        return "."
    d = depth.get(parts[0], depth.get("default", 2))
    return "/".join(parts[:d])


def parse_test_list(value: Any) -> list[str]:
    if isinstance(value, str):
        return json.loads(value) if value.strip() else []
    return list(value) if value is not None else []


def snapshot(name: str, revision: str | None) -> Path:
    """Download the dataset parquet files at `revision` (default: current main sha)."""
    info = requests.get(f"{HF}/api/datasets/{name}" + (f"/revision/{revision}" if revision else ""),
                        timeout=60)
    info.raise_for_status()
    meta = info.json()
    sha = meta["sha"]
    dest = RAW_DIR / sha
    files = [s["rfilename"] for s in meta.get("siblings", [])
             if s["rfilename"].endswith(".parquet") and "test" in s["rfilename"]]
    if not files:
        raise RuntimeError(f"no test parquet files listed for {name}@{sha}")
    dest.mkdir(parents=True, exist_ok=True)
    for rf in files:
        out = dest / rf
        if out.exists():
            continue
        out.parent.mkdir(parents=True, exist_ok=True)
        r = requests.get(f"{HF}/datasets/{name}/resolve/{sha}/{rf}", timeout=300)
        r.raise_for_status()
        out.write_bytes(r.content)
        print(f"downloaded {rf} ({len(r.content) / 1e6:.1f} MB)")
    manifest = dest / "snapshot.json"
    if not manifest.exists():
        manifest.write_text(json.dumps({"dataset": name, "sha": sha, "files": files,
                                        "last_modified": meta.get("lastModified")}, indent=2),
                            encoding="utf-8")
    return dest


def load_snapshot(dest: Path) -> pd.DataFrame:
    files = json.loads((dest / "snapshot.json").read_text(encoding="utf-8"))["files"]
    return pd.concat([pd.read_parquet(dest / f) for f in files], ignore_index=True)


def commit_exists(repo: Path, sha: str) -> bool:
    try:
        git(repo, "cat-file", "-e", f"{sha}^{{commit}}", timeout=60)
        return True
    except GitError:
        return False


def build_tasks(df: pd.DataFrame, repos: list[str], depth: dict[str, int]) -> pd.DataFrame:
    rows = []
    for r in df[df["repo"].isin(repos)].itertuples(index=False):
        gold, tests = patch_files(r.patch), patch_files(r.test_patch)
        rows.append({
            "instance_id": r.instance_id,
            "repo": r.repo,
            "version": str(r.version),
            "group_id": f"{r.repo.replace('/', '__')}__{r.version}",
            "base_commit": r.base_commit,
            "environment_setup_commit": r.environment_setup_commit,
            "created_at": r.created_at,
            "difficulty": r.difficulty,
            "gold_files": ";".join(gold),
            "test_files": ";".join(tests),
            "gold_modules": ";".join(sorted({module_of(p, depth) for p in gold})),
            "test_modules": ";".join(sorted({module_of(p, depth) for p in tests})),
            "n_fail_to_pass": len(parse_test_list(r.FAIL_TO_PASS)),
        })
    return pd.DataFrame(rows).sort_values(["group_id", "created_at"]).reset_index(drop=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--revision", help="dataset revision sha (default: latest)")
    args = ap.parse_args(argv)
    cfg = phase2_config()

    existing = sorted(RAW_DIR.glob("*/snapshot.json"))
    if args.revision or not existing:
        dest = snapshot(cfg["dataset"]["name"], args.revision)
    else:
        dest = existing[-1].parent
        if len(existing) > 1:
            print(f"warning: {len(existing)} snapshots; using {dest.name} (pass --revision)")
    sha = dest.name
    df = load_snapshot(dest)
    print(f"dataset {cfg['dataset']['name']}@{sha}: {len(df)} rows")

    tasks = build_tasks(df, cfg["repos"], cfg["module_depth"])
    sizes = tasks.groupby("group_id").size().sort_values(ascending=False, kind="stable")
    pool = list(sizes.index[: cfg["n_groups"]])
    tasks["in_pool"] = tasks["group_id"].isin(pool)

    missing = []
    for repo, sub in tasks[tasks["in_pool"]].groupby("repo"):
        clone = DATA_REPOS / repo.replace("/", "__")
        missing += [s for s in sub["base_commit"] if not commit_exists(clone, s)]
    P2_DATA.mkdir(parents=True, exist_ok=True)
    tasks.to_csv(P2_DATA / "tasks.csv", index=False)
    (P2_DATA / "tasks_meta.json").write_text(json.dumps(
        {"dataset": cfg["dataset"]["name"], "revision": sha, "repos": cfg["repos"],
         "pool_groups": pool}, indent=2), encoding="utf-8")

    print(f"\n{len(tasks)} instances in {len(sizes)} groups; pool = {pool}")
    print(sizes.to_string())
    print("\ndifficulty by pool group:")
    print(pd.crosstab(tasks[tasks.in_pool].group_id, tasks[tasks.in_pool].difficulty).to_string())
    print(f"\nwrote {P2_DATA / 'tasks.csv'}")
    if missing:
        print(f"FAIL: {len(missing)} pool base commits missing from the clone: {missing[:5]}")
        return 1
    print("all pool base commits present in the clone")
    return 0


if __name__ == "__main__":
    sys.exit(main())
