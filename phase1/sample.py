"""Stage 5: deduplicate DRIFT candidates, draw the stratified coding sample, write the
coding sheet and one coding card per instance.

Usage:
  python -m phase1.sample            # build sheet + cards
  python -m phase1.sample --verify   # acceptance: re-read sheet, check N permalinks load

Coding columns are created empty; `phase1.apply_codes` fills them from LLM codes (recorded in
`coded_by`). `human_review` is the researcher's column and is never filled by code.
Refuses to overwrite a sheet that already has codes unless --force is given.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import pandas as pd
import requests

from phase1.config import DATA_INTERIM, DATA_PROCESSED, DATA_REPOS, phase1_config
from phase1.gitutil import GitError, git_text, repo_dir

CODING_COLUMNS = ["is_stale", "content_category", "change_type", "loud_or_silent", "coder_notes"]
PROVENANCE_COLUMN = "coded_by"
HUMAN_COLUMNS = ["human_review"]                 # researcher only: ok / changed
SHEET_COLUMNS = CODING_COLUMNS + [PROVENANCE_COLUMN] + HUMAN_COLUMNS
TYPE_ORDER = ["TOOL", "SCRIPT", "IDENT", "PATH"]   # rarest first gets first pick under the repo cap


# ------------------------------------------------------------------ dedupe
def dedupe(cands: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Same repo + same reference + same cause commit = one instance (earliest version kept)."""
    groups: dict[tuple, list[dict[str, Any]]] = {}
    for c in cands:
        cause = c["cause_commit"] or f"nocause:{c['version_commit']}"
        groups.setdefault((c["repo"], c["ref_type"], c["ref_value"], cause), []).append(c)
    out = []
    for members in groups.values():
        members.sort(key=lambda c: (c["version_timestamp"], c["context_path"], c["line_no"]))
        keep = dict(members[0])
        keep["n_merged_duplicates"] = len(members) - 1
        keep["also_in_paths"] = ";".join(sorted({m["context_path"] for m in members[1:]}
                                                - {keep["context_path"]}))
        out.append(keep)
    out.sort(key=lambda c: c["candidate_id"])
    return out


# ------------------------------------------------------------------ sample
def allocate(pop: dict[str, int], n: int, floor: int) -> dict[str, int]:
    """Proportional allocation with a per-stratum floor, capped by availability."""
    total = sum(pop.values())
    if total <= n:
        return dict(pop)
    alloc = {t: min(pop[t], floor) for t in pop}
    remaining = n - sum(alloc.values())
    while remaining > 0:
        open_ = {t: pop[t] - alloc[t] for t in pop if pop[t] > alloc[t]}
        if not open_:
            break
        weight = sum(pop[t] for t in open_)
        shares = {t: remaining * pop[t] / weight for t in open_}
        added = 0
        for t in sorted(open_, key=lambda t: (-(shares[t] - math.floor(shares[t])), t)):
            k = min(open_[t], math.floor(shares[t]))
            alloc[t] += k
            added += k
        if added == 0:  # hand out the remainder one at a time by largest share
            for t in sorted(open_, key=lambda t: (-shares[t], t)):
                if remaining - added <= 0:
                    break
                alloc[t] += 1
                added += 1
        remaining -= added
    return alloc


def draw_sample(cands: list[dict[str, Any]], n: int, max_per_repo: int, floor: int,
                seed: int) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    by_type: dict[str, list[dict[str, Any]]] = {}
    for c in cands:
        by_type.setdefault(c["ref_type"], []).append(c)
    pop = {t: len(v) for t, v in by_type.items()}
    alloc = allocate(pop, n, floor)
    per_repo: Counter = Counter()
    picked: dict[str, list[dict[str, Any]]] = {t: [] for t in by_type}
    pools: dict[str, list[dict[str, Any]]] = {}
    order = [t for t in TYPE_ORDER if t in by_type] + sorted(set(by_type) - set(TYPE_ORDER))
    for t in order:
        pools[t] = list(by_type[t])
        rng.shuffle(pools[t])

    def take(t: str, quota: int) -> None:
        rest = []
        for c in pools[t]:
            if len(picked[t]) < quota and per_repo[c["repo"]] < max_per_repo:
                per_repo[c["repo"]] += 1
                picked[t].append(c)
            else:
                rest.append(c)
        pools[t] = rest

    for t in order:
        take(t, alloc[t])
    # Top-up: quota left unfilled because of the per-repo cap goes to the largest strata.
    for t in sorted(order, key=lambda t: (-pop[t], t)):
        short = min(n, sum(pop.values())) - sum(len(v) for v in picked.values())
        if short <= 0:
            break
        take(t, len(picked[t]) + short)

    chosen = []
    for t in order:
        for c in picked[t]:
            c = dict(c)
            c["stratum_population"] = pop[t]
            c["stratum_sample"] = len(picked[t])
            c["sampling_weight"] = round(pop[t] / len(picked[t]), 4)
            chosen.append(c)
    rng.shuffle(chosen)
    return chosen


# ------------------------------------------------------------------- cards
def permalink(c: dict[str, Any]) -> str:
    return (f"https://github.com/{c['repo']}/blob/{c['version_commit']}/"
            f"{c['context_path_at_version']}#L{c['line_no']}")


def commit_link(repo: str, sha: str | None) -> str:
    return f"https://github.com/{repo}/commit/{sha}" if sha else "(not found)"


def clip(line: str, needle: str, max_chars: int) -> str:
    """Shorten a long diff line (e.g. minified code) to a window around `needle`."""
    if len(line) <= max_chars:
        return line
    at = line.find(needle)
    start = 0 if at < 0 else max(0, at - max_chars // 2)
    start = min(start, len(line) - max_chars)
    head = line[:1] if start > 0 and line[:1] in "+-" else ""
    return (f"{head}...{line[start:start + max_chars]}..."
            f" [{len(line)} chars]" if start > 0 else f"{line[:max_chars]}... [{len(line)} chars]")


def diff_snippet(c: dict[str, Any], max_lines: int, excludes: list[str],
                 max_chars: int) -> str:
    sha = c["cause_commit"]
    if not sha:
        return "(no cause commit identified)"
    owner, name = c["repo"].split("/", 1)
    repo = repo_dir(DATA_REPOS, owner, name)
    t, val = c["ref_type"], c["ref_value"]
    try:
        if t == "PATH":
            targets = (c["resolved_target_at_start"] or val).split(";")
            out = git_text(repo, "diff", "--find-renames", "--name-status", f"{sha}^1", sha)
            lines = [ln for ln in out.splitlines()
                     if any(p == t or p.startswith(t + "/")
                            for p in ln.split("\t")[1:] for t in targets)]
        elif t == "TOOL":
            out = git_text(repo, "diff", "--name-status", f"{sha}^1", sha)
            lines = [ln for ln in out.splitlines()
                     if ln.split("\t")[-1].rsplit("/", 1)[-1] in
                     {"package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml", "yarn.lock",
                      "bun.lock", "bun.lockb", "uv.lock", "poetry.lock"}]
        elif t == "SCRIPT":
            f = c["resolved_target_at_start"]
            out = git_text(repo, "diff", "--unified=1", f"{sha}^1", sha, "--", *([f] if f else []))
            lines = [ln for ln in out.splitlines() if not ln.startswith(("diff --git", "index "))]
        else:
            out = git_text(repo, "diff", "--unified=0", f"{sha}^1", sha, "--", ".", *excludes)
            lines = [ln for ln in out.splitlines()
                     if ln.startswith(("+++", "---")) or (ln[:1] in "+-" and val in ln)]
            # Keep file headers only when followed by a matching line.
            kept, header = [], []
            for ln in lines:
                if ln.startswith(("+++", "---")):
                    header = header + [ln] if ln.startswith("+++") else [ln]
                else:
                    kept += header + [ln]
                    header = []
            lines = kept
    except GitError as e:
        return f"(diff unavailable: {e})"
    if not lines:
        return "(no matching lines in diff)"
    lines = [clip(ln, val, max_chars) for ln in lines]
    if len(lines) > max_lines:
        lines = lines[:max_lines] + [f"... ({len(lines) - max_lines} more lines)"]
    return "\n".join(lines)


def ts(t: int | None) -> str:
    if t is None or pd.isna(t) or not t:
        return "-"
    return pd.Timestamp(int(t), unit="s", tz="UTC").strftime("%Y-%m-%d")


def write_card(c: dict[str, Any], content: str, out_dir: Path, ctx: int, max_diff: int,
               excludes: list[str], max_chars: int) -> Path:
    lines = content.splitlines()
    lo, hi = max(1, c["line_no"] - ctx), min(len(lines), c["line_no"] + ctx)
    excerpt = "\n".join(f"{'>>' if i == c['line_no'] else '  '} {i:4d} | {lines[i - 1]}"
                        for i in range(lo, hi + 1))
    fence = "````"
    fix = (f"[{c['fix_commit'][:10]}]({commit_link(c['repo'], c['fix_commit'])}) "
           f"({ts(c['fix_timestamp'])}, {c['fix_kind']}): {c['fix_message']}"
           if c["fix_commit"] else
           f"none (still stale at HEAD; resolves again at HEAD: {c['resolves_again_at_head']})")
    md = f"""# Candidate {c['candidate_id']} ({c['ref_type']}: `{c['ref_value']}`)

- **Sample position:** {c['sample_order']} ({'PILOT' if c['pilot'] else 'main'})
- **Repo:** [{c['repo']}](https://github.com/{c['repo']}), file `{c['context_path_at_version']}`
- **Context file at version (permalink):** {permalink(c)}
- **Version written:** {ts(c['version_timestamp'])}, commit [{c['version_commit'][:10]}]({commit_link(c['repo'], c['version_commit'])})
- **Version live until:** commit [{c['live_end_commit'][:10]}]({commit_link(c['repo'], c['live_end_commit'])})

## Stale line (±{ctx} lines)

{fence}text
{excerpt}
{fence}

## Cause commit

[{(c['cause_commit'] or '')[:10] or '(not found)'}]({commit_link(c['repo'], c['cause_commit'])}) ({ts(c['cause_timestamp'])}): {c['cause_message'] or '-'}
{f"- **Renamed to:** `{c['renamed_to']}`" if c['renamed_to'] else ''}

{fence}diff
{diff_snippet(c, max_diff, excludes, max_chars)}
{fence}

## Fix

{fix}

- Stale duration: {c['stale_duration_days']} days{' (right-censored)' if c['right_censored'] else ''}
- Correction-message flag (heuristic): {c['correction_message_flag']}

## Resolution evidence (heuristic detector)

- **At version commit (S):** {c['evidence_start']}
- **At end of live window (E):** {c['evidence_end']}
"""
    path = out_dir / f"{c['candidate_id']}.md"
    path.write_text(md, encoding="utf-8")
    return path


# ------------------------------------------------------------------- verify
def verify(cfg: dict[str, Any]) -> int:
    sheet = pd.read_csv(DATA_PROCESSED / "coding_sheet.csv", encoding="utf-8-sig", dtype=str,
                        keep_default_na=False)
    print(f"coding_sheet.csv parses: {len(sheet)} rows x {len(sheet.columns)} columns")
    missing = [c for c in SHEET_COLUMNS if c not in sheet.columns]
    filled = {c: int((sheet[c].str.strip() != "").sum()) for c in SHEET_COLUMNS
              if c in sheet.columns}
    coded = sheet["is_stale"].str.strip() != "" if "is_stale" in sheet.columns else None
    unattributed = int((coded & (sheet[PROVENANCE_COLUMN].str.strip() == "")).sum())         if coded is not None and PROVENANCE_COLUMN in sheet.columns else 0
    print(f"coding columns present: {not missing} {missing or ''}; filled per column: {filled}")
    print(f"coded rows without coded_by: {unattributed}")
    n = cfg["sample"]["n_permalinks_to_verify"]
    rows = sheet.sample(n=min(n, len(sheet)), random_state=cfg["seed"])
    ok_all = not missing and unattributed == 0
    for r in rows.itertuples():
        page = requests.get(r.permalink, timeout=30)
        raw_url = (f"https://raw.githubusercontent.com/{r.repo}/{r.version_commit}/"
                   f"{r.context_path_at_version}")
        raw = requests.get(raw_url, timeout=30)
        line_ok = False
        if raw.status_code == 200:
            raw_lines = raw.text.splitlines()
            ln = int(r.line_no)
            line_ok = ln <= len(raw_lines) and raw_lines[ln - 1].rstrip() == r.line_text.rstrip()
        ok = page.status_code == 200 and line_ok
        ok_all &= ok
        print(f"[{'OK' if ok else 'FAIL'}] page HTTP {page.status_code}, raw HTTP "
              f"{raw.status_code}, line matches: {line_ok}  {r.permalink}")
    print(f"acceptance: {'PASS' if ok_all else 'FAIL'}")
    return 0 if ok_all else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--force", action="store_true",
                    help="overwrite a coding sheet that already contains codes")
    args = ap.parse_args()
    cfg = phase1_config()
    if args.verify:
        return verify(cfg)
    sheet_path = DATA_PROCESSED / "coding_sheet.csv"
    if sheet_path.exists() and not args.force:
        old = pd.read_csv(sheet_path, encoding="utf-8-sig", dtype=str, keep_default_na=False)
        cols = [c for c in SHEET_COLUMNS if c in old.columns]
        if cols and (old[cols].apply(lambda col: col.str.strip() != "")).any().any():
            print(f"{sheet_path} already contains codes; refusing to overwrite (use --force).")
            return 1

    cands = [json.loads(ln) for ln in open(DATA_PROCESSED / "candidates.jsonl", encoding="utf-8")]
    uniq = dedupe(cands)
    print(f"DRIFT candidates: {len(cands)}; after dedupe: {len(uniq)}")
    print("deduplicated by type:", dict(Counter(c["ref_type"] for c in uniq)))
    sample = draw_sample(uniq, cfg["n_code_sample"], cfg["max_per_repo_in_sample"],
                         cfg["sample"]["min_per_stratum"], cfg["seed"])
    for i, c in enumerate(sample, start=1):
        c["sample_order"] = i
        c["pilot"] = i <= cfg["n_pilot"]
        c["permalink"] = permalink(c)

    # Version contents for the excerpts.
    need = {(c["repo"], c["context_path"], c["version_idx"]) for c in sample}
    contents = {}
    with open(DATA_INTERIM / "versions.jsonl", encoding="utf-8") as f:
        for ln in f:
            v = json.loads(ln)
            k = (v["repo"], v["path"], v["version_idx"])
            if k in need:
                contents[k] = v["content"]

    cards_dir = DATA_PROCESSED / "coding_cards"
    cards_dir.mkdir(parents=True, exist_ok=True)
    for old in cards_dir.glob("*.md"):
        old.unlink()
    cc = cfg["coding_cards"]
    for c in sample:
        p = write_card(c, contents[(c["repo"], c["context_path"], c["version_idx"])], cards_dir,
                       cc["context_lines"], cc["diff_snippet_max_lines"],
                       cfg["drift"]["ident_grep_excludes"], cc["diff_line_max_chars"])
        c["card_path"] = p.relative_to(DATA_PROCESSED).as_posix()

    df = pd.DataFrame(sample)
    df["ref_extra"] = df["ref_extra"].map(json.dumps)
    for col in ("version_timestamp", "cause_timestamp", "fix_timestamp"):
        df[col.replace("timestamp", "date")] = df[col].map(ts)
    front = ["sample_order", "pilot", "candidate_id", "repo", "context_path", "line_no",
             "line_text", "ref_type", "ref_value", "permalink", "card_path"]
    rest = [c for c in df.columns if c not in front]
    df = df[front + rest]
    for col in SHEET_COLUMNS:
        df[col] = ""
    df.to_csv(DATA_PROCESSED / "coding_sheet.csv", index=False, encoding="utf-8-sig")
    print(f"sample: {len(df)} rows (pilot {int(df['pilot'].sum())}); by type: "
          f"{df['ref_type'].value_counts().to_dict()}; repos: {df['repo'].nunique()}; "
          f"max per repo: {df['repo'].value_counts().max()}")
    print(f"wrote {DATA_PROCESSED / 'coding_sheet.csv'} and {len(df)} cards in {cards_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
