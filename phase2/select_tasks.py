"""Final task selection for the main runs (plan: Dec 8-9, "Final tasks").

Rule (logged in DECISIONS.md):
  1. Eligible = full fact coverage (Stage C coverage.csv) and a variant for every stale
     condition (Stage D manifest.jsonl).
  2. Calibration-resolved tasks first (seed `calibration_seed`, condition none), so a
     resolve-rate floor does not leave nothing for stale context to break.
  3. If a tier has more tasks than remaining slots, draw a seeded sample, allocated across
     groups in proportion to the tier's group sizes (largest remainder).

Usage: python -m phase2.select_tasks   -> phase2/data/final_ids.txt, final_tasks.csv
"""
from __future__ import annotations

import json
import random
from pathlib import Path

import pandas as pd

from phase1.config import ROOT, phase2_config

DATA = ROOT / "phase2" / "data"


def allocate(sizes: dict[str, int], n: int) -> dict[str, int]:
    """Split n slots across groups proportionally to sizes (largest remainder, ties by name)."""
    total = sum(sizes.values())
    if n >= total:
        return dict(sizes)
    quota = {g: n * s / total for g, s in sizes.items()}
    out = {g: int(q) for g, q in quota.items()}
    rest = sorted(sizes, key=lambda g: (-(quota[g] - out[g]), g))
    for g in rest[: n - sum(out.values())]:
        out[g] += 1
    return out


def pick(tier: pd.DataFrame, n: int, rng: random.Random) -> list[str]:
    """Seeded, group-proportional sample of n instance ids from one tier."""
    sizes = tier.groupby("group_id").size().to_dict()
    chosen: list[str] = []
    for g, k in sorted(allocate(sizes, n).items()):
        ids = sorted(tier.loc[tier.group_id == g, "instance_id"])
        chosen += sorted(rng.sample(ids, k))
    return chosen


def select(cands: pd.DataFrame, n: int, seed: int) -> pd.DataFrame:
    """cands: instance_id, group_id, eligible, cal_resolved. Returns rows with `tier`, `selected`."""
    rng = random.Random(seed)
    df = cands.copy()
    df["tier"] = df.apply(lambda r: 0 if not r.eligible else (1 if r.cal_resolved else 2), axis=1)
    df["selected"] = False
    for tier in (1, 2):
        left = n - int(df.selected.sum())
        if left <= 0:
            break
        ids = pick(df[df.tier == tier], left, rng)
        df.loc[df.instance_id.isin(ids), "selected"] = True
    return df


def main() -> None:
    cfg = phase2_config()
    groups = sorted(p.name for p in (DATA / "context").iterdir() if p.is_dir())
    cov = pd.concat([pd.read_csv(DATA / "context" / g / "coverage.csv").assign(group_id=g)
                     for g in groups])
    stale = [c for c in cfg["conditions"] if c.startswith("stale_")]
    man = pd.DataFrame([json.loads(l) for l in open(DATA / "variants" / "manifest.jsonl")])
    have = man[man.condition.isin(stale)].groupby("instance_id").condition.nunique()
    cov["n_stale_variants"] = cov.instance_id.map(have).fillna(0).astype(int)

    res = pd.read_csv(ROOT / "phase2" / "results" / "results.csv")
    cal = res[(res.seed == cfg["calibration_seed"]) & (res.condition == "none")]
    cal = cal.set_index("instance_id").resolved
    missing = set(cov.instance_id) - set(cal.index)
    assert not missing, f"no calibration verdict for {sorted(missing)}"
    cov["cal_resolved"] = cov.instance_id.map(cal).astype(bool)
    cov["eligible"] = cov.full_coverage.astype(bool) & (cov.n_stale_variants == len(stale))

    out = select(cov, cfg["n_final_tasks"], cfg["seed"])
    out.sort_values("instance_id").to_csv(DATA / "final_tasks.csv", index=False)
    ids = sorted(out.loc[out.selected, "instance_id"])
    (DATA / "final_ids.txt").write_text("\n".join(ids) + "\n")
    print(f"{len(cov)} tasks, {int(cov.eligible.sum())} eligible, "
          f"{int((cov.eligible & cov.cal_resolved).sum())} eligible+calibration-resolved")
    print(f"selected {len(ids)}:", out[out.selected].groupby(["group_id", "tier"]).size().to_dict())
    print("difficulty:", out[out.selected].difficulty.value_counts().to_dict())


if __name__ == "__main__":
    main()
