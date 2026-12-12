"""Per-run command-use flags (HEURISTIC; whole-token matches in the agent's commands only).

  runtests     a command names Django's test runner `runtests.py`
  test_sqlite  a command names the settings module `test_sqlite` (given by the context file)
  agents_md    a command names `AGENTS.md` (the agent opened or searched the context file)

Used in the report to show what the accurate file changes about how the agent runs tests,
and how rarely the agent reads the on-disk context file.
Usage: python -m phase2.command_use  -> phase2/results/command_use.csv (+ summary by condition)
"""
from __future__ import annotations

import json
import re

import pandas as pd

from phase1.config import ROOT, phase2_config
from phase2.detectors import RUNS, Step, load_steps

OUT = ROOT / "phase2" / "results" / "command_use.csv"
PATTERNS = {"runtests": re.compile(r"(?<![\w-])runtests\.py(?!\w)"),
            "test_sqlite": re.compile(r"(?<![\w-])test_sqlite(?!\w)"),
            "agents_md": re.compile(r"(?<![\w-])AGENTS\.md(?!\w)")}


def flags(steps: list[Step]) -> dict[str, bool]:
    cmds = [c for s in steps for c in s.commands]
    return {k: any(p.search(c) for c in cmds) for k, p in PATTERNS.items()}


def main() -> None:
    calib = phase2_config()["calibration_seed"]
    rows = []
    for t in sorted(RUNS.glob("*/s*/*/traj.json")):
        meta_p = t.parent / "meta.json"
        if not meta_p.exists():
            continue
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
        if meta.get("status") != "done" or meta["seed"] == calib:
            continue
        steps = load_steps(json.loads(t.read_text(encoding="utf-8")))
        rows.append({"instance_id": meta["instance_id"], "condition": meta["condition"],
                     "seed": meta["seed"], **flags(steps)})
    df = pd.DataFrame(rows)
    df.to_csv(OUT, index=False)
    print(f"{len(df)} runs -> {OUT.relative_to(ROOT)}")
    print(df.groupby("condition")[list(PATTERNS)].agg(["sum", "count"]).to_string())


if __name__ == "__main__":
    main()
