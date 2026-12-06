"""Stage C prep: shape of real context files in the Phase 1 corpus.

Takes the latest live version of each repo-root context file in
data/interim/versions.jsonl (not deleted, not an alias, not a duplicate chain) and
reports the line-count distribution and the most common H2 headings. The accurate
Phase 2 files are modeled on these numbers.

Usage: python -m phase2.corpus_profile [--top 20]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter

import pandas as pd

from phase1.config import DATA_INTERIM, ROOT

OUT = ROOT / "phase2" / "data" / "corpus_profile.json"
H2 = re.compile(r"^##\s+(.+?)\s*#*\s*$")


def normalize_heading(text: str) -> str:
    """Lowercase, drop emoji/punctuation/numbering: '## 1. Running Tests 🧪' -> 'running tests'."""
    text = re.sub(r"[^\w\s&/-]", " ", text.lower())
    text = re.sub(r"^\s*\d+[\s.)-]*", "", text)
    return re.sub(r"\s+", " ", text).strip()


def headings(content: str) -> list[str]:
    out, in_fence = [], False
    for line in content.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        m = None if in_fence else H2.match(line)
        if m:
            out.append(normalize_heading(m.group(1)))
    return out


def latest_root_versions(path) -> list[dict]:
    latest: dict[tuple[str, str], dict] = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            if r["deleted"] or r["is_alias"] or r["is_symlink"] or r["duplicate_of_other_chain"]:
                continue
            if "/" in r["path"]:          # nested (package-level) context files
                continue
            key = (r["repo"], r["path"])
            if key not in latest or r["version_idx"] > latest[key]["version_idx"]:
                latest[key] = {"repo": r["repo"], "path": r["path"],
                               "version_idx": r["version_idx"], "content": r["content"]}
    return list(latest.values())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--top", type=int, default=20)
    args = ap.parse_args(argv)
    files = latest_root_versions(DATA_INTERIM / "versions.jsonl")
    if not files:
        print("FAIL: no root-level context-file versions found")
        return 1
    lines = pd.Series([len(f["content"].splitlines()) for f in files])
    per_file = [set(headings(f["content"])) for f in files]
    counts = Counter(h for hs in per_file for h in hs)
    n_h2 = pd.Series([len(hs) for hs in per_file])
    top = [{"heading": h, "files": c, "share": round(c / len(files), 3)}
           for h, c in counts.most_common(args.top)]
    profile = {
        "n_files": len(files),
        "n_repos": len({f["repo"] for f in files}),
        "lines": {q: float(lines.quantile(p)) for q, p in
                  [("p25", .25), ("median", .5), ("p75", .75)]},
        "h2_per_file_median": float(n_h2.median()),
        "top_h2_headings": top,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(profile, indent=2), encoding="utf-8")
    print(f"{profile['n_files']} root context files in {profile['n_repos']} repos")
    print(f"lines: p25 {profile['lines']['p25']:.0f}, median {profile['lines']['median']:.0f}, "
          f"p75 {profile['lines']['p75']:.0f}; median H2 sections {profile['h2_per_file_median']:.0f}")
    for t in top:
        print(f"  {t['share']:6.1%}  {t['heading']}")
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
