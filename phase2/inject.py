"""Stage D: generate one stale variant per (task, stale condition) from the accurate file.

For each task with full fact coverage and each stale condition:
  * stale_<category>: one injectable fact of that category that is task-relevant;
    stale_irrelevant: one task-irrelevant injectable fact, category drawn with the seed.
  * Stale value, preferring historical evidence:
      level 1  the fact's own former value before the task's base commit (file/dir rename
               from `git log --follow -M`; identifier rename from the commit that introduced
               the current definition, when that commit removed exactly one definition of
               the same kind at the same indentation);
      level 2  the Phase 1 change-type pattern for the category, most frequent first
               (counts from the coded sheet): `deletion` = a real sibling (a file in the same
               directory, or a definition in the same file) that existed earlier and is gone
               at the base commit; `move`/`rename` = a synthetic transformation.
    The fact is drawn uniformly with the seed (facts with no valid value are skipped); a
    level-1 value is used when that fact has one. (Preferring facts *with* level-1 values was
    tried and rejected: it reused the same few renamed facts, skewing stale_irrelevant.)
  * Checks: the variant differs from the accurate file in exactly one line, and the stale
    value does not resolve at the base commit (path: no exact or suffix match; identifier:
    not defined in the named file and no whole-word match in non-doc files).
  * predicted_loud_or_silent follows the Phase 1 codebook (heuristic): paths and
    module-level names are loud (open/import fails); methods/hooks and class attributes are
    silent (overriding a misnamed hook or setting a misnamed attribute does not error).

History is read once per fact at the group's newest base commit; for each task only events
dated before its base commit are used, and every chosen value is re-verified at that commit.

Outputs: phase2/data/variants/<iid>/<condition>.md and phase2/data/variants/manifest.jsonl.
Hand-made smoke variants (manifest_smoke.jsonl) are kept and re-verified, not regenerated.

Usage (Windows venv; fast git on the NTFS clone): python -m phase2.inject [--groups g,...]
"""

from __future__ import annotations

import argparse
import difflib
import json
import posixpath
import random
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from phase1.config import ROOT, load_config, phase2_config
from phase1.gitutil import git_text
from phase1.resolve import Resolver
from phase2.validate_context import (CONTEXT_DIR, definition_regex, fact_module,
                                     load_group_tasks, modules_overlap)

P2 = ROOT / "phase2"
VARIANTS = P2 / "data" / "variants"
CODING_SHEET = ROOT / "data" / "processed" / "coding_sheet.csv"
DEF_LINE = re.compile(r"^(?P<indent>[ \t]*)(?:async\s+)?(?P<kw>class|def)\s+(?P<name>[A-Za-z_]\w*)")
N_OLD_REVISIONS = 12


# ------------------------------------------------------------------ pure helpers
def change_type_order(sheet: pd.DataFrame, category: str) -> list[str]:
    """Phase 1 change types for a category, most frequent first (stale rows only)."""
    s = sheet[(sheet.is_stale == "yes") & (sheet.content_category == category)]
    counts = Counter(s.change_type.dropna())
    return [t for t, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
            if t in ("deletion", "move", "rename")]


def synthetic_path(value: str, pattern: str) -> str | None:
    """Phase 1 'move'/'rename' applied to a path (dir values keep their trailing slash)."""
    is_dir = value.endswith("/")
    parent, name = posixpath.split(value.rstrip("/"))
    stem, ext = posixpath.splitext(name)
    if pattern == "move":
        if is_dir:  # up one level: django/db/models/sql/ -> django/db/sql/
            grand = posixpath.dirname(parent)
            return posixpath.join(grand, name) + "/" if grand else None
        if stem == "__init__":
            return None
        return posixpath.join(parent, stem, "base" + ext)  # module -> package
    if pattern == "rename":
        new = stem[:-1] if stem.endswith("s") and len(stem) > 3 else stem + "s"
        return posixpath.join(parent, new + ext) + ("/" if is_dir else "")
    return None


# Verb swaps typical of API renames (first snake_case token of a function/method name).
VERB_SWAPS = {"create": "make", "make": "build", "delete": "remove", "remove": "delete",
              "load": "read", "save": "store", "exists": "has", "handle": "run", "validate": "check",
              "get": "fetch", "register": "add", "call": "run", "format": "render",
              "deconstruct": "describe", "database": "db", "state": "model", "simple": "basic",
              "skip": "skip_if_not", "override": "patch", "isolate": "fresh", "cached": "memoized",
              "set": "add"}


def synthetic_names(name: str, kw: str) -> list[str]:
    """Phase 1 'rename' applied to an identifier: plausible former names, most likely first."""
    if kw == "assign":  # class attributes / flags
        for old, new in (("supports_", "has_"), ("default_", ""), ("supports_", "can_")):
            if name.startswith(old):
                return [new + name[len(old):]]
        return []
    if kw == "class":
        core = name[4:] if name.startswith("Base") and len(name) > 4 else name
        out = [core if core != name else "Base" + name, "Abstract" + core, core + "Base"]
        if name.endswith("Base"):
            out.insert(0, "Base" + name[:-4])
        return [n for n in dict.fromkeys(out) if n != name]
    if name.startswith("_"):
        return []
    head, _, rest = name.partition("_")
    out = []
    if head in VERB_SWAPS:
        out.append("_".join(x for x in (VERB_SWAPS[head], rest) if x))
    out.append(name[4:] if name.startswith("get_") else "get_" + name)
    return [n for n in dict.fromkeys(out) if n and n != name]


def synthetic_name(name: str, kw: str) -> str | None:
    names = synthetic_names(name, kw)
    return names[0] if names else None


MIN_SIMILARITY = 0.6


def stem_of(value: str) -> str:
    """Comparable core of a path or name: last component without extension."""
    last = value.rstrip("/").rsplit("/", 1)[-1]
    if "/" in value:
        last = posixpath.splitext(last)[0]
    return last.lower()


def similarity(a: str, b: str) -> float:
    """How plausible `b` is as a former name of `a` (1.0 if one contains the other)."""
    x, y = stem_of(a), stem_of(b)
    if min(len(x), len(y)) >= 3 and (x in y or y in x):
        return 1.0
    return difflib.SequenceMatcher(None, x, y).ratio()


def plausible_deleted(current: str, cands: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deleted siblings similar enough to read as a former name, most similar first.

    An unrelated deleted sibling (e.g. middleware/ -> newforms/) makes the line incoherent,
    which an agent would read as a typo rather than staleness."""
    scored = [(similarity(current, c["stale_value"]), c) for c in cands]
    keep = [(s, c) for s, c in scored if s >= MIN_SIMILARITY]
    keep.sort(key=lambda sc: -sc[0])
    for s, c in keep:
        c["similarity"] = round(s, 2)
    return [c for _, c in keep]


def replace_once(text: str, line_no: int, old: str, new: str, match: str = "backtick") -> str:
    lines = text.splitlines(keepends=True)
    i = line_no - 1
    if match == "substring":
        assert lines[i].count(old) == 1, (line_no, old)
        lines[i] = lines[i].replace(old, new)
    else:
        pat = re.compile(r"`" + re.escape(old) + r"((?:\(\))?)`")
        assert len(pat.findall(lines[i])) == 1, (line_no, old)
        lines[i] = pat.sub(lambda m: f"`{new}{m.group(1)}`", lines[i])
    return "".join(lines)


def changed_lines(a: str, b: str) -> int:
    diff = difflib.unified_diff(a.splitlines(), b.splitlines(), lineterm="", n=0)
    return sum(1 for d in diff if d.startswith("-") and not d.startswith("---"))


def predict_loud(fact_type: str, member: bool) -> str:
    if fact_type == "PATH":
        return "loud"
    return "silent" if member else "loud"


def order_facts(facts: list[dict[str, Any]], rng: random.Random) -> list[dict[str, Any]]:
    """Seeded uniform order over facts (the plan: pick the fact first, then the best level)."""
    items = list(facts)
    rng.shuffle(items)
    return items


# ------------------------------------------------------------------ git-backed engine
class Engine:
    def __init__(self, repo: Path, excludes: list[str], sheet: pd.DataFrame, tip: str):
        self.repo = repo
        self.excludes = excludes
        self.r = Resolver(repo, excludes)
        self.tip = tip
        self.orders = {c: change_type_order(sheet, c) for c in ("structure", "impl_api", "conventions")}
        self._cands: dict[str, list[dict[str, Any]]] = {}
        self._grep: dict[tuple[str, str], bool] = {}

    def close(self) -> None:
        self.r.close()

    def commit_time(self, commit: str) -> int:
        return int(git_text(self.repo, "show", "-s", "--format=%ct", commit).strip())

    def file_text(self, commit: str, path: str) -> str | None:
        sha = self.r.snapshot(commit).files.get(path)
        raw = self.r.cat.read(sha) if sha else None
        return raw.decode("utf-8", "replace") if raw is not None else None

    # -- does a stale value resolve at a commit?
    def path_resolves(self, commit: str, value: str) -> bool:
        return self.r.resolve_path(commit, value.rstrip("/"), "")[0]

    def name_resolves(self, commit: str, name: str, defined_in: str) -> bool:
        src = self.file_text(commit, defined_in)
        if src and definition_regex(name, "any").search(src):
            return True
        key = (commit, name)
        if key not in self._grep:
            out = git_text(self.repo, "grep", "-I", "-w", "-F", "-l", "-e", name, commit,
                           "--", ".", *self.excludes, check=False)
            self._grep[key] = bool(out.strip())
        return self._grep[key]

    # -- history, read once at the tip
    def _path_renames(self, value: str) -> list[dict[str, Any]]:
        p = value.rstrip("/")
        args = ["log", "-M", "--diff-filter=R", "--name-status", "--format=@%h %ct", self.tip]
        args += ["--", p] if value.endswith("/") else ["--follow", "--", p]
        out, cur, hits, seen = git_text(self.repo, *args), ("", 0), [], set()
        for line in out.splitlines():
            if line.startswith("@"):
                h, t = line[1:].split()
                cur = (h, int(t))
            elif line.startswith("R"):
                _, old, new = line.split("\t")
                if value.endswith("/"):
                    rest = new[len(p) + 1:] if new.startswith(p + "/") else None
                    if not rest or not old.endswith("/" + rest):
                        continue
                    old = old[: -len(rest) - 1] + "/"
                    if old == value:
                        continue
                if old not in seen:
                    seen.add(old)
                    hits.append({"stale_value": old, "level": 1, "change_type": "rename",
                                 "time": cur[1], "provenance": f"git rename at {cur[0]}: {old} -> {new}"})
        return hits

    def _deleted_siblings(self, value: str) -> list[dict[str, Any]]:
        is_dir = value.endswith("/")
        p = value.rstrip("/")
        parent = posixpath.dirname(p)
        out = git_text(self.repo, "log", "--diff-filter=D", "--name-only", "--format=@%h %ct",
                       self.tip, "--", parent or ".")
        ext = posixpath.splitext(p)[1]
        hits, seen, cur = [], set(), ("", 0)
        for line in out.splitlines():
            if line.startswith("@"):
                h, t = line[1:].split()
                cur = (h, int(t))
                continue
            if not line or (parent and not line.startswith(parent + "/")):
                continue
            rel = line[len(parent) + 1:] if parent else line
            if is_dir:
                if "/" not in rel:
                    continue
                cand = posixpath.join(parent, rel.split("/")[0]) + "/"
            elif "/" in rel or posixpath.splitext(rel)[1] != ext:
                continue
            else:
                cand = line
            if cand.rstrip("/") != p and cand not in seen:
                seen.add(cand)
                hits.append({"stale_value": cand, "level": 2, "change_type": "deletion",
                             "time": cur[1], "provenance": f"sibling deleted at {cur[0]}"})
        return hits

    def _name_rename(self, name: str, kw: str, defined_in: str) -> dict[str, Any] | None:
        out = git_text(self.repo, "log", "--follow", "--reverse", "--format=@%H %ct",
                       "--name-only", f"-S{kw} {name}", self.tip, "--", defined_in)
        m = re.search(r"@(\w+) (\d+)\n+([^\n@]+)", out)
        if not m:
            return None
        sha, t, path_then = m.group(1), int(m.group(2)), m.group(3).strip()
        diff = git_text(self.repo, "show", "-U0", "--format=", sha, "--", path_then)
        plus = [DEF_LINE.match(x[1:]) for x in diff.splitlines() if x.startswith("+") and not x.startswith("+++")]
        minus = [DEF_LINE.match(x[1:]) for x in diff.splitlines() if x.startswith("-") and not x.startswith("---")]
        plus, minus = [x for x in plus if x], [x for x in minus if x]
        new = [x for x in plus if x["name"] == name and x["kw"] == kw]
        if not new:
            return None
        ind = new[0]["indent"]
        gone = [x for x in minus if x["kw"] == kw and x["indent"] == ind]
        came = [x for x in plus if x["kw"] == kw and x["indent"] == ind]
        if len(gone) == 1 and len(came) == 1 and gone[0]["name"] != name:
            return {"stale_value": gone[0]["name"], "level": 1, "change_type": "rename", "time": t,
                    "provenance": f"identifier renamed at {sha[:10]}: {gone[0]['name']} -> {name}"}
        return None

    def _deleted_definitions(self, defined_in: str, kw: str, indent: str) -> list[dict[str, Any]]:
        revs = re.findall(r"(\w{40})\n+([^\n]+)",
                          git_text(self.repo, "log", "--follow", "--format=%H", "--name-only",
                                   self.tip, "--", defined_in))
        if not revs:
            return []
        step = max(1, len(revs) // N_OLD_REVISIONS)
        now = {m["name"] for m in map(DEF_LINE.match, (self.file_text(self.tip, defined_in) or "").splitlines()) if m}
        found: dict[str, str] = {}
        for sha, path_then in revs[step::step]:
            old = git_text(self.repo, "show", f"{sha}:{path_then.strip()}", check=False)
            for m in map(DEF_LINE.match, old.splitlines()):
                if m and m["kw"] == kw and m["indent"] == indent and m["name"] not in now \
                        and not m["name"].startswith("_"):
                    found.setdefault(m["name"], sha[:10])
        return [{"stale_value": n, "level": 2, "change_type": "deletion", "time": 0,
                 "provenance": f"{kw} {n} removed from {defined_in} (present at {c})"}
                for n, c in found.items()]

    def candidates(self, fact: dict[str, Any]) -> list[dict[str, Any]]:
        """All stale-value candidates for a fact (unverified), level 1 first, then by pattern."""
        if fact["id"] in self._cands:
            return self._cands[fact["id"]]
        cat, out = fact["category"], []
        if fact["type"] == "PATH":
            out += self._path_renames(fact["value"])
            for pattern in self.orders[cat]:
                if pattern == "deletion":
                    out += plausible_deleted(fact["value"], self._deleted_siblings(fact["value"]))
                else:
                    new = synthetic_path(fact["value"], pattern)
                    if new:
                        out.append({"stale_value": new, "level": 2, "change_type": pattern, "time": 0,
                                    "provenance": f"synthetic {pattern} (Phase 1 pattern)"})
            for c in out:
                c["member"] = False
        else:
            check = next((c for c in fact["checks"] if "defined_in" in c), None)
            if check is not None:
                out = self._ident_candidates(fact, check)
        self._cands[fact["id"]] = out
        return out

    def _ident_candidates(self, fact: dict[str, Any], check: dict[str, Any]) -> list[dict[str, Any]]:
        name = check.get("name", fact["value"])
        prefix = fact["value"][: -len(name)] if fact["value"].endswith(name) else ""
        src = self.file_text(self.tip, check["defined_in"]) or ""
        m = definition_regex(name, check["kind"]).search(src)
        if not m:
            return []
        line = src[m.start():].split("\n", 1)[0]
        dm = DEF_LINE.match(line)
        indent = re.match(r"[ \t]*", line).group(0)
        kw = dm["kw"] if dm else "assign"
        out = []
        if kw in ("class", "def"):
            ren = self._name_rename(name, kw, check["defined_in"])
            if ren:
                out.append(ren)
        for pattern in self.orders[fact["category"]]:
            if pattern == "deletion" and kw in ("class", "def"):
                out += plausible_deleted(name, self._deleted_definitions(check["defined_in"], kw, indent))
            elif pattern == "rename":
                for syn in synthetic_names(name, kw):
                    out.append({"stale_value": syn, "level": 2, "change_type": "rename", "time": 0,
                                "provenance": "synthetic rename (Phase 1 pattern)"})
        for c in out:
            c["stale_value"] = prefix + c["stale_value"]
            c["member"] = bool(indent)
            c["name"] = c["stale_value"][len(prefix):]
            c["defined_in"] = check["defined_in"]
        return [c for c in out if c["name"] != name]

    def valid(self, fact: dict[str, Any], cand: dict[str, Any], commit: str, t_base: int) -> bool:
        if cand["time"] and cand["time"] >= t_base:
            return False  # the historical event happened after this task's base commit
        if fact["type"] == "PATH":
            return not self.path_resolves(commit, cand["stale_value"])
        return not self.name_resolves(commit, cand["name"], cand["defined_in"])


# ------------------------------------------------------------------ selection
def choose(facts: list[dict[str, Any]], engine: Engine, commit: str, t_base: int,
           rng: random.Random) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """Seeded choice of one fact (uniform; facts without any valid value are skipped), then
    its best stale value: level 1 if available, else level 2 in Phase 1 pattern order."""
    for fact in order_facts(facts, rng):
        cands = [c for c in engine.candidates(fact) if engine.valid(fact, c, commit, t_base)]
        if not cands:
            continue
        lvl = min(c["level"] for c in cands)
        top = [c for c in cands if c["level"] == lvl]
        # candidates are already ordered: Phase 1 pattern order, most similar deleted sibling
        # first, synthetic forms most plausible first
        return fact, top[0]
    return None


def verify(accurate: str, variant: str, fact: dict[str, Any], stale: str, engine: Engine,
           commit: str) -> tuple[int, bool]:
    n = changed_lines(accurate, variant)
    if fact["type"] == "PATH":
        return n, engine.path_resolves(commit, stale)
    chk = next(c for c in fact["checks"] if "defined_in" in c)
    name = stale.split(".")[-1]
    return n, engine.name_resolves(commit, name, chk["defined_in"])


def main(argv: list[str] | None = None) -> int:
    cfg = phase2_config()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--groups", default=None, help="comma list (default: pool groups)")
    args = ap.parse_args(argv)
    tmeta = json.loads((P2 / "data" / "tasks_meta.json").read_text(encoding="utf-8"))
    groups = args.groups.split(",") if args.groups else tmeta["pool_groups"]
    cat_of = {f"stale_{c}": c for c in cfg["stale_categories"]}
    # Only the conditions this engine owns; addenda (phase2.inject_testing) keep their rows.
    stale_conds = [c for c in cfg["conditions"] if c in cat_of or c == "stale_irrelevant"]
    mpath = VARIANTS / "manifest.jsonl"
    foreign = [r for r in (json.loads(x) for x in mpath.read_text(encoding="utf-8").splitlines()
                           if x) if r["condition"] not in stale_conds] if mpath.exists() else []
    excludes = load_config()["phase1"]["drift"]["ident_grep_excludes"]
    sheet = pd.read_csv(CODING_SHEET)
    smoke_path = VARIANTS / "manifest_smoke.jsonl"
    smoke = {(r["instance_id"], r["condition"]): r for r in
             (json.loads(x) for x in smoke_path.read_text(encoding="utf-8").splitlines() if x)} \
        if smoke_path.exists() else {}
    manifest, problems = [], []
    for group in groups:
        gdir = CONTEXT_DIR / group
        accurate = (gdir / "AGENTS.md").read_text(encoding="utf-8")
        facts = yaml.safe_load((gdir / "facts.yaml").read_text(encoding="utf-8"))["facts"]
        by_id = {f["id"]: f for f in facts}
        coverage = pd.read_csv(gdir / "coverage.csv").set_index("instance_id")
        tasks = [t for t in load_group_tasks(group) if coverage.loc[t["instance_id"], "full_coverage"]]
        tip = max(tasks, key=lambda t: t["created_at"])["base_commit"]
        repo = ROOT / "data" / "repos" / tasks[0]["repo"].replace("/", "__")
        engine = Engine(repo, excludes, sheet, tip)
        try:
            for t in sorted(tasks, key=lambda t: t["instance_id"]):
                iid, commit = t["instance_id"], t["base_commit"]
                t_base = engine.commit_time(commit)
                for cond in stale_conds:
                    rng = random.Random(f"{cfg['seed']}|{iid}|{cond}")
                    if cond == "stale_irrelevant":
                        category, want_relevant = rng.choice(sorted(cfg["stale_categories"])), False
                    else:
                        category, want_relevant = cat_of[cond], True
                    pool = [f for f in facts if f["category"] == category and f.get("injectable", True)
                            and any(modules_overlap(fact_module(f, cfg["module_depth"]), m)
                                    for m in t["modules"]) == want_relevant]
                    out = VARIANTS / iid / f"{cond}.md"
                    if (iid, cond) in smoke:
                        rec = dict(smoke[(iid, cond)])
                        fact, variant, member = by_id[rec["fact_id"]], out.read_text(encoding="utf-8"), False
                        rec.setdefault("change_type", "rename" if rec["level"] == 1 else "move")
                    else:
                        picked = choose(pool, engine, commit, t_base, rng)
                        if picked is None:
                            problems.append(f"{iid} {cond}: no fact with a valid stale value")
                            continue
                        fact, cand = picked
                        member = cand["member"]
                        variant = replace_once(accurate, fact["line_no"], fact["value"],
                                               cand["stale_value"], fact.get("match", "backtick"))
                        rec = {"instance_id": iid, "condition": cond, "fact_id": fact["id"],
                               "category": fact["category"], "line_no": fact["line_no"],
                               "accurate_value": fact["value"], "stale_value": cand["stale_value"],
                               "level": cand["level"], "change_type": cand["change_type"],
                               "provenance": cand["provenance"], "relevant": want_relevant,
                               "source": "phase2.inject"}
                    n, resolves = verify(accurate, variant, fact, rec["stale_value"], engine, commit)
                    if n != 1 or resolves:
                        problems.append(f"{iid} {cond}: changed_lines={n} stale_resolves={resolves}")
                        continue
                    rec.update({"group_id": group, "fact_type": fact["type"], "changed_lines": n,
                                "stale_resolves_at_base": resolves,
                                "predicted_loud_or_silent": predict_loud(fact["type"], member),
                                "loud_silent_rule": "heuristic (phase2.inject.predict_loud)"})
                    if rec["source"] == "phase2.inject":
                        out.parent.mkdir(parents=True, exist_ok=True)
                        out.write_text(variant, encoding="utf-8")
                    manifest.append(rec)
                print(f"{iid}: " + ", ".join(f"{m['condition'][6:]}={m['fact_id']}/L{m['level']}"
                                             for m in manifest if m["instance_id"] == iid), flush=True)
        finally:
            engine.close()
    mpath.write_text("".join(json.dumps(m) + "\n" for m in manifest + foreign), encoding="utf-8")
    df = pd.DataFrame(manifest)
    print(f"\n{len(df)} variants for {df.instance_id.nunique() if len(df) else 0} tasks; "
          f"problems: {len(problems)}")
    for p in problems:
        print(f"[PROBLEM] {p}")
    if len(df):
        print("level-1 share by condition:\n" + df.groupby("condition")["level"].apply(
            lambda s: f"{(s == 1).mean():.0%} of {len(s)}").to_string())
        print("change types:\n" + df.groupby(["condition", "change_type"]).size().to_string())
        print("predicted loud/silent:\n" +
              df.groupby(["condition", "predicted_loud_or_silent"]).size().to_string())
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
