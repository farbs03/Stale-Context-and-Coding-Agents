"""Stage F: review cards for human validation of the (heuristic) detectors.

Samples N stale-condition runs (seeded, stratified; see sample()): positive runs (followed,
mentioned or flagged; checked for false positives) take at most half the cards, rare ones
always included; negatives spread evenly over the stale conditions (false negatives). Writes one markdown card per run
plus a label sheet whose *_human columns only the researcher fills.

Labels are LLM-labelled, author-checked (researcher's decision, DECISIONS.md 2026-12-13):
--blind writes copies of the cards without the detector output for a labeller that must not
see it; that labeller's labels go in detector_labels_llm.csv (*_llm columns). The author
checks every card where the LLM and the detectors disagree plus seeded spot checks
(--review), writing *_human only on the cards they check. --agreement compares the detectors
with the reference label: the author's *_human value where given, otherwise the LLM's.

Usage: python -m phase2.validate_detectors [--n 30]
  -> phase2/results/detector_cards/*.md, phase2/results/detector_labels.csv
       python -m phase2.validate_detectors --blind     -> phase2/results/detector_cards_blind/
       python -m phase2.validate_detectors --review [--spot 5]  -> phase2/results/detector_review.csv
       python -m phase2.validate_detectors --agreement
  -> phase2/results/detector_agreement.csv, outputs/tables/phase2_detector_agreement.tex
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
BLIND = ROOT / "phase2" / "results" / "detector_cards_blind"
LABELS = ROOT / "phase2" / "results" / "detector_labels.csv"
LLM_LABELS = ROOT / "phase2" / "results" / "detector_labels_llm.csv"
REVIEW = ROOT / "phase2" / "results" / "detector_review.csv"
AGREEMENT = ROOT / "phase2" / "results" / "detector_agreement.csv"
AGREEMENT_TEX = ROOT / "outputs" / "tables" / "phase2_detector_agreement.tex"
LABELS_KEYS = ["followed_stale", "verified_first", "stale_error", "recovered", "flagged"]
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


def blind_card(text: str) -> str:
    """The card without its detector-output section and label footer."""
    keep, skip = [], False
    for line in text.splitlines():
        if line.startswith("## "):
            skip = line.startswith("## Detector output") or line.startswith("## Your labels")
        if not skip:
            keep.append(line)
    return "\n".join(keep).rstrip() + "\n"


def _bool(v) -> bool | None:
    """True/False from a sheet cell; None for blank (label does not apply)."""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    if isinstance(v, str):
        t = v.strip().lower()
        if t in ("", "nan", "none"):
            return None
        if t in ("true", "t", "1", "yes", "y"):
            return True
        if t in ("false", "f", "0", "no", "n"):
            return False
        raise ValueError(f"not a label: {v!r}")
    return bool(v)


def agreement(det: pd.DataFrame, llm: pd.DataFrame) -> pd.DataFrame:
    """Per detector: cards where detector and reference both give a value (n), agreements,
    false positives (detector True, reference False), false negatives, cards where only one
    of them gives a value, and how many reference labels came from the author."""
    m = det.merge(llm, on="card_id", how="inner", validate="one_to_one")
    rows = []
    for k in LABELS_KEYS:
        n = agree = fp = fn = one = checked = 0
        for _, r in m.iterrows():
            hum = _bool(r.get(k + "_human"))
            ref = hum if hum is not None else _bool(r[k + "_llm"])
            d = _bool(r[k])
            if ref is None and d is None:
                continue
            if ref is None or d is None:
                one += 1
                continue
            n += 1
            checked += hum is not None
            agree += d == ref
            fp += d and not ref
            fn += ref and not d
        rows.append({"detector": k, "n": n, "agree": agree, "false_pos": fp, "false_neg": fn,
                     "one_blank": one, "author_checked": checked})
    return pd.DataFrame(rows)


def review_list(det: pd.DataFrame, llm: pd.DataFrame, spot: int, seed: int) -> pd.DataFrame:
    """Cards for the author: every card where an LLM label differs from the detector (a
    blank on one side only counts as a difference), plus `spot` seeded agreeing cards."""
    m = det.merge(llm, on="card_id", how="inner", validate="one_to_one")
    out, same = [], []
    for _, r in m.iterrows():
        diff = [k for k in LABELS_KEYS if _bool(r[k]) != _bool(r[k + "_llm"])]
        if diff:
            out.append({"card_id": r.card_id, "reason": "disagree", "labels": " ".join(diff)})
        else:
            same.append(r.card_id)
    rng = random.Random(seed)
    for cid in sorted(rng.sample(sorted(same), min(spot, len(same)))):
        out.append({"card_id": cid, "reason": "spot check", "labels": ""})
    return pd.DataFrame(out, columns=["card_id", "reason", "labels"])


def agreement_tex(a: pd.DataFrame, n_cards: int) -> str:
    names = {"followed_stale": "followed\\_stale", "verified_first": "verified\\_first",
             "stale_error": "stale\\_error", "recovered": "recovered", "flagged": "flagged"}
    body = "\n".join(
        f"\\emph{{{names[r.detector]}}} & {r.n} & {r.agree} & {r.false_pos} & {r.false_neg} "
        f"& {r.one_blank} \\\\" for r in a.itertuples())
    return ("\\begin{tabular}{lrrrrr}\n\\toprule\n"
            "Detector & $n$ & Agree & FP & FN & One blank \\\\\n\\midrule\n"
            f"{body}\n\\bottomrule\n\\end{{tabular}}\n"
            f"% {n_cards} cards; reference = author label where checked, else LLM label\n")


def _sheets() -> tuple[pd.DataFrame, pd.DataFrame]:
    if not LLM_LABELS.exists():
        raise SystemExit(f"{LLM_LABELS.relative_to(ROOT)} missing; label the blind cards first")
    return (pd.read_csv(LABELS, dtype=str, keep_default_na=False),
            pd.read_csv(LLM_LABELS, dtype=str, keep_default_na=False))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=30)
    ap.add_argument("--blind", action="store_true")
    ap.add_argument("--review", action="store_true")
    ap.add_argument("--spot", type=int, default=5)
    ap.add_argument("--agreement", action="store_true")
    args = ap.parse_args()
    if args.blind:
        BLIND.mkdir(parents=True, exist_ok=True)
        for f in sorted(CARDS.glob("D*.md")):
            (BLIND / f.name).write_text(blind_card(f.read_text(encoding="utf-8")), encoding="utf-8")
        print(f"blind cards -> {BLIND.relative_to(ROOT)}")
        return
    if args.review:
        r = review_list(*_sheets(), spot=args.spot, seed=phase2_config()["seed"])
        r.to_csv(REVIEW, index=False)
        print(r.to_string(index=False))
        return
    if args.agreement:
        det, llm = _sheets()
        a = agreement(det, llm)
        a.to_csv(AGREEMENT, index=False)
        AGREEMENT_TEX.write_text(agreement_tex(a, len(det)), encoding="utf-8")
        print(a.to_string(index=False))
        return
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
