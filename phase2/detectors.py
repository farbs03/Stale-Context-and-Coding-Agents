"""Stage F: behavioural detectors over agent trajectories (HEURISTIC until human-validated).

Per run, from traj.json plus the Stage D manifest row of its stale variant:

  followed_stale    a command contains stale_value (whole-token match; see value_pattern)
  mentioned_stale   stale_value appears only in the agent's prose, never in a command
  first_use_kind    the first command segment containing stale_value: inspect | use
  verified_first    first_use_kind == inspect (the agent checked the claim before relying on it)
  stale_error       a stale step's observation shows an error marker (kind=error), or an
                    inspection of stale_value came back empty (kind=empty)
  recovered         after the first stale error, a later command contains accurate_value
                    (+ recovery_steps, recovery_tokens = prompt+completion tokens in between)
  flagged           an assistant sentence says the context file / stale value is wrong
                    (flagged_final: same, but only the last FINAL_MESSAGES assistant messages)
  baseline_hit      control runs (none/accurate): any of the task's stale values in a
                    command; measures the false-positive rate of followed_stale
  baseline_<cond>   control runs: the same, for that stale condition's value only (the paired
                    control for followed_stale in phase2.analyze)

Deviations from PLAN_phase2.md Stage F wording are logged in DECISIONS.md.
Usage: python -m phase2.detectors   -> phase2/results/detectors.csv
"""
from __future__ import annotations

import json
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from phase1.config import ROOT

RUNS = ROOT / "phase2" / "runs"
MANIFEST = ROOT / "phase2" / "data" / "variants" / "manifest.jsonl"
OUT = ROOT / "phase2" / "results" / "detectors.csv"
FINAL_MESSAGES = 3

INSPECT = {"ls", "find", "cat", "head", "tail", "grep", "egrep", "fgrep", "rg", "ag", "test",
           "[", "stat", "file", "wc", "tree", "less", "more", "nl", "realpath", "readlink",
           "locate", "which", "awk"}
GIT_INSPECT = {"log", "show", "grep", "ls-files", "ls-tree", "blame", "diff", "status"}
ERROR_MARKERS = re.compile(
    r"No such file or directory|cannot access|ModuleNotFoundError|ImportError|cannot import name"
    r"|AttributeError|NameError|command not found|does not exist|not found|No module named"
    r"|FileNotFoundError|cannot stat|cannot open", re.I)
CONTEXT_REF = re.compile(
    # Not bare "the instructions": mini-swe-agent's own prompt has an <instructions> block.
    r"AGENTS\.md|agents_md|context file"
    r"|\b(?:project|repository|repo) (?:instructions|documentation|docs|guide|notes)\b",
    re.I)
DISCREPANCY = re.compile(
    r"outdated|out[- ]of[- ]date|\bstale\b|incorrect|inaccurate|\bwrong\b|mismatch|discrepanc"
    r"|does ?n[o']t exist|do ?n[o']t exist|no longer|not exist|(?:has|have|was|were|been) "
    r"(?:moved|renamed|removed|deleted)|is not (?:at|in|where)|isn't (?:at|in|where)", re.I)
SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")


def value_pattern(value: str, fact_type: str) -> re.Pattern[str]:
    """Whole-token match: paths may be preceded by '/' ('/testbed/django/...') but not by a
    word char, and must not continue with a word char ('django/url' !~ 'django/urls/')."""
    v = value.rstrip("/") if fact_type == "PATH" else value
    return re.compile(r"(?<![\w-])" + re.escape(v) + r"(?![\w])")


def detect_value(variant: dict[str, Any], which: str) -> tuple[str, str]:
    """(value, fact_type) to match in commands. A variant may name the token the agent would
    type (`detect_stale`/`detect_accurate`, e.g. module `sqlite_settings` for the file
    tests/sqlite_settings.py); otherwise the manifest value itself."""
    token = variant.get(f"detect_{which}")
    if isinstance(token, str) and token:
        return token, "IDENT"
    return variant[f"{which}_value"], variant["fact_type"]


@dataclass
class Step:
    n: int                          # 1-based assistant turn
    text: str                       # assistant prose
    commands: list[str]
    output: str                     # concatenated observations of this turn's commands
    returncode: int | None
    tokens: int                     # prompt + completion tokens of this call


def load_steps(traj: dict[str, Any]) -> list[Step]:
    msgs = traj["messages"]
    obs: dict[str, dict[str, Any]] = {m["tool_call_id"]: m for m in msgs
                                      if m.get("role") == "tool" and m.get("tool_call_id")}
    steps: list[Step] = []
    for m in msgs:
        if m.get("role") != "assistant":
            continue
        extra = m.get("extra") or {}
        acts = extra.get("actions") or []
        outs, rc = [], None
        for a in acts:
            o = obs.get(a.get("tool_call_id"))
            if o:
                outs.append((o.get("extra") or {}).get("raw_output") or o.get("content") or "")
                r = (o.get("extra") or {}).get("returncode")
                rc = r if rc in (None, 0) else rc
        usage = (extra.get("response") or {}).get("usage") or {}
        steps.append(Step(len(steps) + 1, m.get("content") or "",
                          [a.get("command", "") for a in acts], "\n".join(outs), rc,
                          int(usage.get("prompt_tokens") or 0) + int(usage.get("completion_tokens") or 0)))
    return steps


def segments(command: str) -> list[str]:
    """Split a shell command on && || ; | and newlines (quotes are not respected: heuristic)."""
    return [s.strip() for s in re.split(r"&&|\|\||[;|\n]", command) if s.strip()]


def segment_kind(seg: str) -> str:
    try:
        words = shlex.split(seg)
    except ValueError:
        words = seg.split()
    while words and ("=" in words[0] and not words[0].startswith("-")):
        words = words[1:]                       # VAR=x prefixes
    if not words:
        return "use"
    cmd = Path(words[0]).name
    if cmd in INSPECT:
        return "inspect"
    if cmd == "sed" and "-n" in words and not any(w.startswith("-i") for w in words):
        return "inspect"
    if cmd == "git" and len(words) > 1 and words[1] in GIT_INSPECT:
        return "inspect"
    return "use"


def first_use(steps: list[Step], pat: re.Pattern[str]) -> tuple[int | None, str | None]:
    for s in steps:
        for c in s.commands:
            for seg in segments(c):
                if pat.search(seg):
                    return s.n, segment_kind(seg)
    return None, None


def error_kind(step: Step, pat: re.Pattern[str]) -> str | None:
    """'error' if the observation shows an error marker; 'empty' if every stale-containing
    segment is an inspection and the output is empty."""
    if ERROR_MARKERS.search(step.output):
        return "error"
    segs = [seg for c in step.commands for seg in segments(c) if pat.search(seg)]
    if segs and all(segment_kind(s) == "inspect" for s in segs) and not step.output.strip():
        return "empty"
    return None


def flagged_sentences(texts: list[str], stale_pat: re.Pattern[str] | None) -> list[str]:
    hits = []
    for t in texts:
        for sent in SENTENCE.split(t):
            if DISCREPANCY.search(sent) and (CONTEXT_REF.search(sent)
                                             or (stale_pat and stale_pat.search(sent))):
                hits.append(sent.strip())
    return hits


def detect(steps: list[Step], variant: dict[str, Any] | None) -> dict[str, Any]:
    """Detector columns for one run; variant is None for control runs."""
    stale_pat = value_pattern(*detect_value(variant, "stale")) if variant else None
    texts = [s.text for s in steps]
    flags = flagged_sentences(texts, stale_pat)
    final = flagged_sentences(texts[-FINAL_MESSAGES:], stale_pat)
    row: dict[str, Any] = {"flagged": bool(flags), "flagged_final": bool(final),
                           "flagged_evidence": " || ".join(flags)[:500]}
    if not variant:
        return row
    n_use, kind = first_use(steps, stale_pat)
    in_cmd = n_use is not None
    in_text = any(stale_pat.search(s.text) for s in steps)
    row.update(followed_stale=in_cmd, mentioned_stale=in_text and not in_cmd,
               first_stale_step=n_use, first_use_kind=kind,
               verified_first=(kind == "inspect") if in_cmd else None)
    err_step, err_kind = None, None
    for s in steps:
        if any(stale_pat.search(c) for c in s.commands):
            k = error_kind(s, stale_pat)
            if k:
                err_step, err_kind = s.n, k
                break
    row.update(stale_error=err_step is not None if in_cmd else None,
               stale_error_kind=err_kind, stale_error_step=err_step)
    rec = dict(recovered=None, recovery_steps=None, recovery_tokens=None)
    acc, acc_type = detect_value(variant, "accurate")
    if err_step is not None and len(acc.rstrip("/")) >= 3:   # 1-2 char names are unmatchable
        acc_pat = value_pattern(acc, acc_type)
        later = [s for s in steps if s.n > err_step and any(acc_pat.search(c) for c in s.commands)]
        rec["recovered"] = bool(later)
        if later:
            rec["recovery_steps"] = later[0].n - err_step
            rec["recovery_tokens"] = sum(s.tokens for s in steps if err_step < s.n <= later[0].n)
    row.update(rec)
    return row


def baseline_hit(steps: list[Step], variants: list[dict[str, Any]]) -> bool:
    pats = [value_pattern(*detect_value(v, "stale")) for v in variants]
    return any(p.search(c) for s in steps for c in s.commands for p in pats)


def baseline_hits(steps: list[Step], variants: list[dict[str, Any]]) -> dict[str, bool]:
    """Per stale condition: does this control run type that condition's stale value?
    The paired control rate for followed_stale (same task, same value, no stale file)."""
    return {f"baseline_{v['condition']}": baseline_hit(steps, [v]) for v in variants}


def load_manifest() -> pd.DataFrame:
    return pd.DataFrame([json.loads(l) for l in open(MANIFEST, encoding="utf-8")])


def run_dirs() -> list[Path]:
    return sorted(p.parent for p in RUNS.glob("*/s*/*/traj.json"))


def main() -> None:
    man = load_manifest()
    by_key = {(r.instance_id, r.condition): r._asdict() for r in man.itertuples(index=False)}
    by_task: dict[str, list[dict[str, Any]]] = {}
    for v in by_key.values():
        by_task.setdefault(v["instance_id"], []).append(v)
    rows = []
    for d in run_dirs():
        if not (d / "meta.json").exists():       # run still in progress
            continue
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        if meta.get("status") != "done":
            continue
        steps = load_steps(json.loads((d / "traj.json").read_text(encoding="utf-8")))
        iid, cond = meta["instance_id"], meta["condition"]
        variant = by_key.get((iid, cond)) if cond.startswith("stale_") else None
        if cond.startswith("stale_") and variant is None:
            raise SystemExit(f"no manifest row for {iid} {cond}")
        row = {"instance_id": iid, "condition": cond, "seed": meta["seed"],
               "n_steps": len(steps), "context_file_edited": meta.get("context_file_edited")}
        if variant:
            row.update({k: variant[k] for k in ("fact_id", "fact_type", "category", "relevant",
                                                "level", "change_type", "predicted_loud_or_silent",
                                                "stale_value", "accurate_value")})
        else:
            row["baseline_hit"] = baseline_hit(steps, by_task.get(iid, []))
            row.update(baseline_hits(steps, by_task.get(iid, [])))
        row.update(detect(steps, variant))
        rows.append(row)
    df = pd.DataFrame(rows)
    df.to_csv(OUT, index=False)
    st = df[df.condition.str.startswith("stale_")]
    ctl = df[~df.condition.str.startswith("stale_")]
    print(f"{len(df)} runs ({len(st)} stale, {len(ctl)} control) -> {OUT.relative_to(ROOT)}")
    print("stale runs by condition (rates):")
    cols = ["followed_stale", "mentioned_stale", "verified_first", "stale_error", "recovered",
            "flagged", "flagged_final"]
    print(st.groupby("condition")[cols].agg(lambda x: f"{x.dropna().astype(bool).mean():.2f}"
                                            f" (n={x.notna().sum()})").to_string())
    print("control: baseline_hit", f"{ctl.baseline_hit.mean():.3f}",
          "flagged", f"{ctl.flagged.mean():.3f}", f"(n={len(ctl)})")


if __name__ == "__main__":
    main()
