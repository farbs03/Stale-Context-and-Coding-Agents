"""Stage D addendum: `stale_testing` variants (added 2026-12-07, researcher's decision).

Why: on seed 0 the agent never acted on the injected structure / impl_api / conventions facts
(Stage F), but followed the Running tests section closely. This condition makes one of the two
testing facts the agent demonstrably uses stale (Phase 1 category `testing`):

  runner    (T05) `runtests.py`          -> `run_tests.py`              every mention (4 lines)
  settings  (T06) `tests/test_sqlite.py` -> `tests/sqlite_settings.py`  one line

Neither file was ever renamed in Django's history (checked with git log), so both are level 2:
change type `rename`, the Phase 1 testing pattern that yields a replacement value. A real rename
leaves every mention stale, so the runner variant edits all four lines that name it (logged
deviation from the single-line rule). Facts are assigned by a seeded shuffle of the pool,
alternating, so the two kinds are balanced. Each stale value is checked not to exist at the
task's base commit. Rows are appended to manifest.jsonl (existing rows are never touched).

Usage: python -m phase2.inject_testing
"""
from __future__ import annotations

import json
import random

import pandas as pd

from phase1.config import DATA_REPOS, ROOT, phase2_config
from phase1.gitutil import git_text

DATA = ROOT / "phase2" / "data"
VARIANTS = DATA / "variants"
MANIFEST = VARIANTS / "manifest.jsonl"
CONDITION = "stale_testing"
REPO = DATA_REPOS / "django__django"

FACTS = {
    "runner": {"fact_id": "T05", "fact_type": "COMMAND", "accurate_value": "runtests.py",
               "stale_value": "run_tests.py", "detect_stale": "run_tests.py",
               "detect_accurate": "runtests.py", "stale_path": "tests/run_tests.py",
               "replace": ("runtests.py", "run_tests.py"), "all_mentions": True},
    "settings": {"fact_id": "T06", "fact_type": "PATH", "accurate_value": "tests/test_sqlite.py",
                 "stale_value": "tests/sqlite_settings.py", "detect_stale": "sqlite_settings",
                 "detect_accurate": "test_sqlite", "stale_path": "tests/sqlite_settings.py",
                 "replace": ("tests/test_sqlite.py", "tests/sqlite_settings.py"),
                 "all_mentions": False},
}


def assign(ids: list[str], seed: int) -> dict[str, str]:
    order = sorted(ids)
    random.Random(f"{seed}:{CONDITION}").shuffle(order)
    kinds = sorted(FACTS)
    return {iid: kinds[i % len(kinds)] for i, iid in enumerate(order)}


def make_variant(text: str, fact: dict) -> tuple[str, list[int]]:
    old, new = fact["replace"]
    lines = text.split("\n")
    hits = [i for i, l in enumerate(lines) if old in l]
    assert hits, f"{old!r} not in AGENTS.md"
    if not fact["all_mentions"]:
        assert len(hits) == 1, f"{old!r} on several lines: {hits}"
    for i in hits:
        lines[i] = lines[i].replace(old, new)
    out = "\n".join(lines)
    assert old not in out, "replacement incomplete"
    return out, [i + 1 for i in hits]


def stale_resolves(base: str, fact: dict) -> bool:
    files = git_text(REPO, "ls-tree", "-r", "--name-only", base).splitlines()
    name = fact["stale_path"].rsplit("/", 1)[-1]
    stem = name.removesuffix(".py")
    return any(f == fact["stale_path"] or f.endswith("/" + name) or f"/{stem}/" in f"/{f}"
               for f in files)


def main() -> None:
    cfg = phase2_config()
    tasks = pd.read_csv(DATA / "tasks.csv")
    pool = open(DATA / "pool_ids.txt").read().split()
    tasks = tasks[tasks.instance_id.isin(pool)].set_index("instance_id")
    kinds = assign(list(tasks.index), cfg["seed"])
    old_rows = [json.loads(l) for l in open(MANIFEST, encoding="utf-8")]
    keep = [r for r in old_rows if r["condition"] != CONDITION]
    rows, problems = [], []
    for iid in sorted(tasks.index):
        g, base = tasks.loc[iid, "group_id"], tasks.loc[iid, "base_commit"]
        fact = FACTS[kinds[iid]]
        if stale_resolves(base, fact):
            problems.append(f"{iid}: {fact['stale_path']} exists at base")
            continue
        acc = (DATA / "context" / g / "AGENTS.md").read_text(encoding="utf-8")
        text, line_nos = make_variant(acc, fact)
        (VARIANTS / iid).mkdir(parents=True, exist_ok=True)
        (VARIANTS / iid / f"{CONDITION}.md").write_text(text, encoding="utf-8")
        rows.append({"instance_id": iid, "condition": CONDITION, "fact_id": fact["fact_id"],
                     "category": "testing", "line_no": line_nos[0],
                     "accurate_value": fact["accurate_value"], "stale_value": fact["stale_value"],
                     "level": 2, "change_type": "rename",
                     "provenance": "synthetic rename (Phase 1 testing pattern; no rename in history)",
                     "relevant": True, "source": "phase2.inject_testing", "group_id": g,
                     "fact_type": fact["fact_type"], "changed_lines": len(line_nos),
                     "changed_line_nos": line_nos, "stale_resolves_at_base": False,
                     "predicted_loud_or_silent": "loud",
                     "loud_silent_rule": "heuristic (missing file/module raises an error)",
                     "detect_stale": fact["detect_stale"],
                     "detect_accurate": fact["detect_accurate"], "testing_fact": kinds[iid]})
    with open(MANIFEST, "w", encoding="utf-8") as f:
        for r in keep + rows:
            f.write(json.dumps(r) + "\n")
    print(f"{len(rows)} {CONDITION} variants written; problems: {problems or 'none'}")
    final = set(open(DATA / "final_ids.txt").read().split())
    print("fact kinds, all:", pd.Series([r["testing_fact"] for r in rows]).value_counts().to_dict(),
          "| final 40:", pd.Series([r["testing_fact"] for r in rows
                                    if r["instance_id"] in final]).value_counts().to_dict())


if __name__ == "__main__":
    main()
