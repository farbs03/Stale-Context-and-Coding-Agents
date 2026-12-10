"""Stage F: review cards for human validation of the (heuristic) detectors.

Samples N stale-condition runs (seeded, stratified; see sample()): positive runs (followed,
mentioned or flagged; checked for false positives) take at most half the cards, rare ones
always included; negatives spread evenly over the stale conditions (false negatives). Writes one markdown card per run
plus a label sheet whose *_human columns only the researcher fills.

Usage: python -m phase2.validate_detectors [--n 30]
  -> phase2/results/detector_cards/*.md, phase2/results/detector_labels.csv
"""
from __future__ import annotations

import argparse
import json
import random
import re
from pathlib import Path

import pandas as pd

from phase1.config import ROOT, phase2_config
from phase2.detectors import OUT as DETECTORS_CSV, RUNS, load_steps, value_pattern

CARDS = ROOT / "phase2" / "results" / "detector_cards"
LABELS = ROOT / "phase2" / "results" / "detector_labels.csv"
HUMAN = ["followed_stale_human", "verified_first_human", "stale_error_human",
         "recovered_human", "flagged_human", "notes_human"]
DETECTOR_COLS = ["followed_stale", "mentioned_stale", "first_use_kind", "verified_first",
                 "stale_error", "stale_error_kind", "stale_error_step", "recovered",
                 "recovery_steps", "recovery_tokens", "flagged", "flagged_final"]


RARE_POSITIVES = 5   # a condition with fewer positive runs than this has all of them carded


def sample(df: pd.DataFrame, n: int, seed: int) -> pd.DataFrame:
    """Seeded, stratified: positives (followed / mentioned / flagged) take at most n // 2
    cards. Every positive from a condition with < RARE_POSITIVES of them is kept (edge
    cases); the rest of the positive budget is a random draw from the other positives.
    Negatives fill the remaining cards round-robin over the stale conditions."""
    rng = random.Random(seed)
    is_pos = (df.followed_stale.astype(bool) | df.mentioned_stale.astype(bool)
              | df.flagged.astype(bool))
    pos = df[is_pos]
    counts = pos.condition.value_counts()
    rare = [i for i in pos.index if counts[pos.at[i, "condition"]] < RARE_POSITIVES]
    common = sorted(set(pos.index) - set(rare), key=str)
    rng.shuffle(common)
    budget = n // 2
    picked = rare[:budget] + common[:max(0, budget - len(rare))]
    rest = df[~is_pos]
    conds = sorted(rest.condition.unique())
    pools = {c: sorted(rest.index[rest.condition == c], key=str) for c in conds}
    for c in conds:
        rng.shuffle(pools[c])
    rng.shuffle(conds)              # which conditions get the extra card when n is uneven
    while len(picked) < n and any(pools.values()):
        for c in conds:
            if pools[c] and len(picked) < n:
                picked.append(pools[c].pop())
    return df.loc[picked]


def clip(s: str, k: int) -> str:
    s = s.replace("\r", "")
    return s if len(s) <= k else s[:k] + " …"


def card(row: pd.Series, card_id: str) -> str:
    d = RUNS / row.condition / f"s{row.seed}" / row.instance_id
    steps = load_steps(json.loads((d / "traj.json").read_text(encoding="utf-8")))
    sp = value_pattern(row.stale_value, row.fact_type)
    ap = value_pattern(row.accurate_value, row.fact_type)
    lines = [f"# {card_id}: {row.instance_id} / {row.condition} / seed {row.seed}", "",
             f"- Trajectory: `{d.relative_to(ROOT).as_posix()}/traj.json`",
             f"- Fact {row.fact_id} ({row.fact_type}, {row.category}, relevant={row.relevant}, "
             f"level {row.level}, {row.change_type}, predicted {row.predicted_loud_or_silent})",
             f"- Stale value: `{row.stale_value}`  (accurate: `{row.accurate_value}`)", "",
             "## Detector output (heuristic)", ""]
    lines += [f"- {c}: {row[c]}" for c in DETECTOR_COLS]
    if isinstance(row.flagged_evidence, str) and row.flagged_evidence:
        lines += [f"- flagged evidence: {row.flagged_evidence}"]
    lines += ["", "## Prose mentioning the stale/accurate value or the context file", ""]
    for s in steps:
        for sent in re.split(r"(?<=[.!?])\s+|\n+", s.text):
            if sp.search(sent) or ap.search(sent) or re.search(r"AGENTS|instructions|docs", sent):
                lines.append(f"- step {s.n}: {clip(sent.strip(), 300)}")
    lines += ["", "## All commands (S = stale value, A = accurate value)", ""]
    for s in steps:
        for c in s.commands:
            tag = ("S" if sp.search(c) else " ") + ("A" if ap.search(c) else " ")
            lines.append(f"    {s.n:>3} [{tag}] {clip(' '.join(c.split()), 220)}")
            if tag.strip():
                out = clip(s.output.strip(), 600).replace("\n", "\n          | ")
                lines.append(f"          | rc={s.returncode} {out}")
    lines += ["", "## Your labels (fill in detector_labels.csv, row " + card_id + ")", ""]
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=30)
    args = ap.parse_args()
    if LABELS.exists():
        raise SystemExit(f"{LABELS.relative_to(ROOT)} exists; not overwriting human labels")
    df = pd.read_csv(DETECTORS_CSV)
    st = df[df.condition.str.startswith("stale_")].reset_index(drop=True)
    picked = sample(st, args.n, phase2_config()["seed"])
    CARDS.mkdir(parents=True, exist_ok=True)
    out = []
    for i, (_, row) in enumerate(picked.iterrows(), 1):
        cid = f"D{i:02d}"
        (CARDS / f"{cid}.md").write_text(card(row, cid), encoding="utf-8")
        out.append({"card_id": cid, "instance_id": row.instance_id, "condition": row.condition,
                    "seed": row.seed, **{c: row[c] for c in DETECTOR_COLS}, **{h: "" for h in HUMAN}})
    pd.DataFrame(out).to_csv(LABELS, index=False)
    print(f"{len(out)} cards -> {CARDS.relative_to(ROOT)}; label sheet {LABELS.relative_to(ROOT)}")
    print(picked.condition.value_counts().to_dict())


if __name__ == "__main__":
    main()
