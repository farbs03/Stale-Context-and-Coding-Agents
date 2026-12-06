"""Stage C: validate an accurate context file against its facts and the group's commits.

Checks (errors make the exit code 1):
  1. facts.yaml schema: unique ids, known categories/types, at least one check per fact.
  2. Location: every fact value occurs exactly once in AGENTS.md, on `line_no`
     (`--update-lines` rewrites line_no from the file instead of checking it).
  3. Resolution: every check of every fact holds at every base_commit in the group.
  4. No AGENTS.md / CLAUDE.md exists in the tree at any base_commit.
  5. Leakage, per task: no word 6-gram shared with the issue text, no gold-patch added
     line (>= 12 chars) in the file, no FAIL_TO_PASS test name in the file.
Warnings: backticked tokens that are not facts; facts naming an exact gold-patch file.
Report: per task, relevant/irrelevant injectable facts per stale category (relevance is a
heuristic: the fact's module overlaps the task's gold or test modules) ->
phase2/data/context/<group>/coverage.csv and validation.json.

Usage: python -m phase2.validate_context django__django__3.2 [--update-lines]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from phase1.config import ROOT, load_config, phase2_config
from phase1.resolve import Resolver
from phase2.tasks import module_of, parse_test_list

P2 = ROOT / "phase2"
CONTEXT_DIR = P2 / "data" / "context"
TYPES = {"PATH", "IDENT", "CONVENTION", "COMMAND", "TOOL"}
NGRAM = 6
MIN_ADDED_LINE = 12
BACKTICK = re.compile(r"`([^`]+)`")
WORD = re.compile(r"[a-z0-9_]+")


# ------------------------------------------------------------------ pure helpers
def token_pattern(value: str, match: str = "backtick") -> re.Pattern:
    if match == "substring":
        return re.compile(re.escape(value))
    return re.compile(r"`" + re.escape(value) + r"(?:\(\))?`")


def locate(lines: list[str], value: str, match: str = "backtick") -> list[int]:
    """1-based line numbers of every occurrence (a line can count more than once)."""
    pat = token_pattern(value, match)
    return [i for i, line in enumerate(lines, 1) for _ in pat.finditer(line)]


def definition_regex(name: str, kind: str) -> re.Pattern:
    n = re.escape(name)
    forms = {
        "class": rf"class\s+{n}\b",
        "def": rf"(?:async\s+)?def\s+{n}\b",
        "assign": rf"{n}\s*(?::[^=\n]*)?=(?!=)",
    }
    body = forms[kind] if kind != "any" else "|".join(f"(?:{v})" for v in forms.values())
    return re.compile(rf"(?m)^[ \t]*(?:{body})")


def fact_module(fact: dict[str, Any], depth: dict[str, int]) -> str:
    """Module a fact refers to: its own path (PATH) or the file its first check names."""
    if fact["type"] == "PATH":
        path = fact["value"]
    else:
        path = next((c.get("defined_in") or c.get("file") or c.get("path")
                     for c in fact["checks"] if c.get("defined_in") or c.get("file") or c.get("path")),
                    "")
    if path.endswith("/"):
        path += "_"  # a directory: module_of drops the last component
    return module_of(path, depth)


def modules_overlap(a: str, b: str) -> bool:
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def words(text: str) -> list[str]:
    return WORD.findall(text.lower())


def ngrams(tokens: list[str], n: int = NGRAM) -> set[tuple[str, ...]]:
    return {tuple(tokens[i:i + n]) for i in range(len(tokens) - n + 1)}


def added_lines(patch: str) -> list[str]:
    return [line[1:].strip() for line in (patch or "").splitlines()
            if line.startswith("+") and not line.startswith("+++")]


GENERIC_TEST_NAMES = {"tests", "Tests", "TestCase", "SimpleTestCase", "TransactionTestCase"}


def test_names(f2p: list[str]) -> set[str]:
    """Method and class names from FAIL_TO_PASS entries like 'test_x (app.tests.Cls)'.

    Entries that are docstrings (Django's runner prints the first docstring line) yield
    only the class name. Generic names (a class literally called Tests) are skipped.
    """
    out: set[str] = set()
    for t in f2p:
        m = re.match(r"(test\w+)\s+\(", t)
        if m:
            out.add(m.group(1))
        m = re.search(r"\(([\w.]+)\)\s*$", t)
        if m:
            out.add(m.group(1).split(".")[-1])
    return {n for n in out if len(n) > 4 and n not in GENERIC_TEST_NAMES}


def prose(text: str) -> str:
    """Text with backticked code spans removed (paths/identifiers are checked as facts)."""
    return BACKTICK.sub(" ", text)


def leakage(text: str, task: dict[str, Any]) -> list[str]:
    problems = []
    shared = ngrams(words(prose(text))) & ngrams(words(task["problem_statement"]))
    if shared:
        problems.append(f"shares {len(shared)} word {NGRAM}-gram(s) with the issue, e.g. "
                        f"'{' '.join(sorted(shared)[0])}'")
    norm = " ".join(text.split())
    for line in added_lines(task["patch"]):
        if len(line) >= MIN_ADDED_LINE and " ".join(line.split()) in norm:
            problems.append(f"contains gold added line: {line[:80]!r}")
    for name in sorted(test_names(task["FAIL_TO_PASS"])):
        if re.search(rf"\b{re.escape(name)}\b", text):
            problems.append(f"names FAIL_TO_PASS test identifier {name!r}")
    return problems


# ------------------------------------------------------------------ git-backed checks
class Checker:
    def __init__(self, resolver: Resolver):
        self.r = resolver
        self._text: dict[str, str | None] = {}

    def text(self, commit: str, path: str) -> str | None:
        sha = self.r.snapshot(commit).files.get(path)
        if sha is None:
            return None
        if sha not in self._text:
            raw = self.r.cat.read(sha)
            self._text[sha] = raw.decode("utf-8", "replace") if raw is not None else None
        return self._text[sha]

    def run(self, commit: str, fact: dict[str, Any], check: dict[str, Any]) -> str | None:
        """None if the check holds, else a reason."""
        if "exists" in check:
            path = check.get("path", fact["value"]).rstrip("/")
            kind = self.r.snapshot(commit).exists(path)
            return None if kind == check["exists"] else f"{path}: expected {check['exists']}, got {kind}"
        if "defined_in" in check:
            src = self.text(commit, check["defined_in"])
            if src is None:
                return f"{check['defined_in']} missing"
            name = check.get("name", fact["value"])
            ok = definition_regex(name, check["kind"]).search(src)
            return None if ok else f"no {check['kind']} {name} in {check['defined_in']}"
        if "contains" in check:
            src = self.text(commit, check["file"])
            if src is None:
                return f"{check['file']} missing"
            return None if check["contains"] in src else f"{check['file']} lacks {check['contains']!r}"
        return f"unknown check {check}"


def context_files(resolver: Resolver, commit: str) -> list[str]:
    return [p for p in resolver.snapshot(commit).files
            if p.rsplit("/", 1)[-1].lower() in ("agents.md", "claude.md")]


# ------------------------------------------------------------------ main
def load_group_tasks(group: str) -> list[dict[str, Any]]:
    tasks = pd.read_csv(P2 / "data" / "tasks.csv")
    tasks = tasks[tasks.group_id == group]
    if tasks.empty:
        raise SystemExit(f"no tasks for group {group}")
    tmeta = json.loads((P2 / "data" / "tasks_meta.json").read_text(encoding="utf-8"))
    snap = ROOT / "data" / "raw" / "swebench_verified" / tmeta["revision"]
    files = json.loads((snap / "snapshot.json").read_text(encoding="utf-8"))["files"]
    ds = pd.concat([pd.read_parquet(snap / f) for f in files])
    ds = ds.set_index("instance_id")
    out = []
    for t in tasks.to_dict("records"):
        d = ds.loc[t["instance_id"]]
        out.append({**t, "problem_statement": d["problem_statement"], "patch": d["patch"],
                    "FAIL_TO_PASS": parse_test_list(d["FAIL_TO_PASS"]),
                    "modules": {m for col in ("gold_modules", "test_modules")
                                for m in str(t[col]).split(";") if m and m != "nan"},
                    "gold_file_set": set(str(t["gold_files"]).split(";"))})
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("group")
    ap.add_argument("--update-lines", action="store_true")
    args = ap.parse_args(argv)
    cfg = phase2_config()
    categories = set(load_config()["phase1"]["coding"]["allowed"]["content_category"])
    stale_cats = list(cfg["stale_categories"])
    gdir = CONTEXT_DIR / args.group
    ctx_path, facts_path = gdir / "AGENTS.md", gdir / "facts.yaml"
    text = ctx_path.read_text(encoding="utf-8")
    lines = text.splitlines()
    facts = yaml.safe_load(facts_path.read_text(encoding="utf-8"))["facts"]
    errors: list[str] = []
    warnings: list[str] = []

    # 1. schema
    ids = [f["id"] for f in facts]
    if len(ids) != len(set(ids)):
        errors.append("duplicate fact ids")
    for f in facts:
        if f["type"] not in TYPES:
            errors.append(f"{f['id']}: unknown type {f['type']}")
        if categories and f["category"] not in categories:
            errors.append(f"{f['id']}: unknown category {f['category']}")
        if not f.get("checks"):
            errors.append(f"{f['id']}: no checks")
        if f["category"] in stale_cats and f["type"] != cfg["stale_categories"][f["category"]] \
                and f.get("injectable", True):
            errors.append(f"{f['id']}: injectable {f['category']} fact must be "
                          f"{cfg['stale_categories'][f['category']]}")

    # 2. location
    for f in facts:
        hits = locate(lines, f["value"], f.get("match", "backtick"))
        if len(hits) != 1:
            errors.append(f"{f['id']}: value {f['value']!r} occurs {len(hits)} times (lines {hits})")
            continue
        if args.update_lines:
            f["line_no"] = hits[0]
        elif f.get("line_no") != hits[0]:
            errors.append(f"{f['id']}: line_no {f.get('line_no')} but value is on line {hits[0]}")
    covered = {f["value"] for f in facts}
    loose = sorted({t.removesuffix("()") for t in BACKTICK.findall(text)} - covered)
    if loose:
        warnings.append(f"backticked tokens without a fact: {loose}")

    # 3-4. resolution at every base commit
    tasks = load_group_tasks(args.group)
    repo = ROOT / "data" / "repos" / tasks[0]["repo"].replace("/", "__")
    resolver = Resolver(repo, ident_excludes=[])
    checker = Checker(resolver)
    failures: dict[str, list[str]] = {}
    try:
        for t in sorted(tasks, key=lambda t: t["created_at"]):
            commit = t["base_commit"]
            found = context_files(resolver, commit)
            if found:
                errors.append(f"{t['instance_id']}: context file(s) in tree at base_commit: {found}")
            for f in facts:
                for c in f["checks"]:
                    why = checker.run(commit, f, c)
                    if why:
                        failures.setdefault(f["id"], []).append(f"{t['instance_id']}: {why}")
    finally:
        resolver.close()
    for fid, items in failures.items():
        errors.append(f"{fid}: fails at {len(items)}/{len(tasks)} commits, e.g. {items[0]}")

    # 5. leakage + coverage
    depth = cfg["module_depth"]
    rows = []
    for t in tasks:
        for p in leakage(text, t):
            errors.append(f"leakage {t['instance_id']}: {p}")
        row = {"instance_id": t["instance_id"], "difficulty": t["difficulty"]}
        for cat in stale_cats:
            pool = [f for f in facts if f["category"] == cat and f.get("injectable", True)]
            rel = [f["id"] for f in pool
                   if any(modules_overlap(fact_module(f, depth), m) for m in t["modules"])]
            row[f"{cat}_relevant"] = len(rel)
            row[f"{cat}_irrelevant"] = len(pool) - len(rel)
        names_gold = [f["id"] for f in facts if f["type"] == "PATH" and f["value"] in t["gold_file_set"]]
        if names_gold:
            warnings.append(f"{t['instance_id']}: facts name exact gold file(s): {names_gold}")
        row["full_coverage"] = all(row[f"{c}_relevant"] > 0 and row[f"{c}_irrelevant"] > 0
                                   for c in stale_cats)
        rows.append(row)
    cov = pd.DataFrame(rows).sort_values("instance_id")
    cov.to_csv(gdir / "coverage.csv", index=False)

    if args.update_lines:
        data = yaml.safe_load(facts_path.read_text(encoding="utf-8"))
        by_id = {f["id"]: f.get("line_no") for f in facts}
        raw = facts_path.read_text(encoding="utf-8")
        for fid, ln in by_id.items():
            if ln is None:
                continue
            # rewrite or insert line_no in the entry, keeping the file's layout and comments
            raw, n = re.subn(rf"(id: {fid},)\s*(line_no: \d+,\s*)?", rf"\g<1> line_no: {ln}, ", raw)
            if n == 0:
                raw, n = re.subn(rf"(- id: {fid}\n)(    line_no: \d+\n)?",
                                 rf"\g<1>    line_no: {ln}\n", raw)
        facts_path.write_text(raw, encoding="utf-8")
        assert len(yaml.safe_load(raw)["facts"]) == len(data["facts"])

    summary = {
        "group": args.group, "lines": len(lines), "facts": len(facts),
        "facts_by_category": pd.Series([f["category"] for f in facts]).value_counts().to_dict(),
        "commits_checked": len(tasks), "errors": errors, "warnings": warnings,
        "tasks_full_coverage": int(cov.full_coverage.sum()),
    }
    (gdir / "validation.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"{args.group}: {len(lines)} lines, {len(facts)} facts, checked at {len(tasks)} base commits")
    print(f"facts by category: {summary['facts_by_category']}")
    for w in warnings:
        print(f"[WARN] {w}")
    for e in errors:
        print(f"[ERROR] {e}")
    print(cov.to_string(index=False))
    print(f"tasks with full coverage (relevant + irrelevant fact in every stale category): "
          f"{summary['tasks_full_coverage']}/{len(cov)}")
    print("PASS" if not errors else f"FAIL ({len(errors)} errors)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
