"""Stage 4: drift detection (heuristic).

A version v_i is live from its commit S = c_i until E = first-parent(c_{i+1}), or HEAD for
the latest version. Each reference is resolved at S and E:
  resolves at S, fails at E -> DRIFT (staleness candidate)
  fails at S               -> NEVER_RESOLVED
  resolves at both          -> OK

Usage: python -m phase1.drift
Outputs: data/processed/candidates.jsonl, data/interim/drift_summary.csv,
         data/interim/drift_status.csv
"""

from __future__ import annotations

import hashlib
import itertools
import json
import posixpath
import re
import sys
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from pathlib import Path
from typing import Any, Iterator

import pandas as pd
from tqdm import tqdm

from phase1.config import DATA_INTERIM, DATA_PROCESSED, DATA_REPOS, phase1_config
from phase1.gitutil import GitError, git, git_text, repo_dir
from phase1.resolve import JUSTFILES, LOCKFILES, MAKEFILES, Resolver, tool_resolves

FLD = "\x1f"


# ------------------------------------------------------------ cause commits
def _log(repo: Path, rng: str, *args: str) -> list[dict[str, Any]]:
    """First-parent log over rng; newest first. args may end with '--' and pathspecs; the
    range must precede '--' or git reads it as a path and walks all of HEAD."""
    opts, paths = list(args), []
    if "--" in opts:
        k = opts.index("--")
        opts, paths = opts[:k], opts[k:]
    out = git_text(repo, "log", "--first-parent", f"--format=\x1e%H{FLD}%at{FLD}%s",
                   *opts, rng, *paths)
    commits = []
    for rec in out.split("\x1e"):
        rec = rec.strip("\n")
        if not rec:
            continue
        header, _, rest = rec.partition("\n")
        sha, ts, subject = header.split(FLD, 2)
        changes = [ln.split("\t") for ln in rest.splitlines() if ln.strip()]
        commits.append({"commit": sha, "timestamp": int(ts), "message": subject,
                        "changes": changes})
    return commits


def cause_for_path(repo: Path, s: str, e: str, paths: str) -> dict[str, Any] | None:
    """paths: the full path(s) the reference matched at S, ';'-separated."""
    targets = paths.split(";")
    commits = _log(repo, f"{s}..{e}", "--diff-filter=DR", "--find-renames", "--name-status",
                   "--", *targets)
    if not commits:
        return None
    c = commits[0]  # latest delete/rename in range: after it, the path(s) stay gone
    renamed_to = None
    # A path-limited log cannot see rename destinations; diff the cause commit unlimited.
    diff = git_text(repo, "diff", "--find-renames", "--name-status", "--diff-filter=R",
                    f"{c['commit']}^1", c["commit"])
    renames = [ln.split("\t") for ln in diff.splitlines() if ln.startswith("R")]
    path = next((t for t in targets if any(ch[1] == t or ch[1].startswith(t + "/")
                                           for ch in renames if len(ch) >= 3)), targets[0])
    renames = [ch for ch in renames if len(ch) >= 3
               and (ch[1] == path or ch[1].startswith(path + "/"))]
    if renames:
        exact = [ch for ch in renames if ch[1] == path]
        if exact:
            renamed_to = exact[0][2]
        else:  # directory: map old prefix to the most common new prefix
            prefixes = Counter()
            for ch in renames:
                old, new = ch[1], ch[2]
                if old.startswith(path + "/"):
                    rel = old[len(path) + 1:]
                    if new.endswith("/" + rel) or new == rel:
                        prefixes[new[: len(new) - len(rel)].rstrip("/")] += 1
            if prefixes:
                renamed_to = prefixes.most_common(1)[0][0]
    return {**c, "renamed_to": renamed_to}


def cause_for_ident(repo: Path, res: Resolver, s: str, e: str, ident: str,
                    extra: dict[str, Any]) -> dict[str, Any] | None:
    """Bisect the first-parent commits in S..E for the commit after which `ident` stops
    resolving (it resolves at S and fails at E). Equivalent to the pickaxe's "occurrences
    reach zero" commit when presence changes once in the range; otherwise it returns one
    present->absent transition (heuristic). Pickaxe (`git log -S`) diffs every commit in
    the range and took >10 min on large generated-code repos."""
    chron = list(reversed(_log(repo, f"{s}..{e}")))
    if not chron:
        return None

    def resolves(commit: str) -> bool:
        return res.resolve_ident(commit, ident, extra, res.idents_present(commit, {ident}))[0]

    lo, hi = -1, len(chron) - 1          # chron[lo] resolves (-1 = S); chron[hi] fails
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if resolves(chron[mid]["commit"]):
            lo = mid
        else:
            hi = mid
    return {**chron[hi], "renamed_to": None}


def cause_for_files(repo: Path, s: str, e: str, files: list[str]) -> list[dict[str, Any]]:
    return _log(repo, f"{s}..{e}", "--name-status", "--", *files) if files else []


def cause_for_script(repo: Path, res: Resolver, s: str, e: str, value: str,
                     extra: dict[str, Any], ctx_dir: str, file_at_s: str | None
                     ) -> dict[str, Any] | None:
    """Latest commit in range after which the script key/target is no longer defined."""
    if extra.get("kind") == "package":
        files = [file_at_s] if file_at_s else ["package.json"]
    else:
        names = MAKEFILES if extra.get("kind") == "make" else JUSTFILES
        d = extra.get("dir") or ""
        files = sorted({posixpath.join(dd, n) if dd else n
                        for dd in {d, ctx_dir, ""} for n in names})
    for c in cause_for_files(repo, s, e, files):  # newest first
        ok_after, *_ = res.resolve_script(c["commit"], value, extra, ctx_dir)
        ok_before, *_ = res.resolve_script(f"{c['commit']}^1", value, extra, ctx_dir)
        if ok_before and not ok_after:
            return {**c, "renamed_to": None}
    return None


def cause_for_tool(repo: Path, res: Resolver, s: str, e: str, value: str, ctx_dir: str
                   ) -> dict[str, Any] | None:
    locks = sorted({lf for lfs in LOCKFILES.values() for lf in lfs})
    files = sorted({posixpath.join(d, lf) if d else lf for d in {ctx_dir, ""} for lf in locks})
    for c in cause_for_files(repo, s, e, files):
        before = tool_resolves(value, res.lockfiles(f"{c['commit']}^1", ctx_dir))
        after = tool_resolves(value, res.lockfiles(c["commit"], ctx_dir))
        if before and not after:
            return {**c, "renamed_to": None}
    return None


# --------------------------------------------------------------- per repo
def ref_key(r: dict[str, Any]) -> tuple:
    extra = r.get("extra") or {}
    return (r["ref_type"], r["ref_value"], extra.get("kind"), extra.get("dir"),
            bool(extra.get("workspace")))


def candidate_id(repo: str, path: str, commit: str, key: tuple) -> str:
    h = hashlib.sha1(json.dumps([repo, path, commit, list(key)]).encode()).hexdigest()
    return h[:12]


def process_repo(repo_name: str, versions: list[dict[str, Any]], refs: list[dict[str, Any]],
                 cfg: dict[str, Any]) -> dict[str, Any]:
    owner, name = repo_name.split("/", 1)
    repo = repo_dir(DATA_REPOS, owner, name)
    excludes = cfg["drift"]["ident_grep_excludes"]
    fix_re = re.compile(cfg["drift"]["correction_message_regex"], re.I)
    res = Resolver(repo, excludes)
    res.set_ident_universe({r["ref_value"] for r in refs if r["ref_type"] == "IDENT"})
    counts: Counter = Counter()
    candidates: list[dict[str, Any]] = []

    refs_by_version: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for r in refs:
        refs_by_version.setdefault((r["path"], r["version_idx"]), []).append(r)

    try:
        chains: dict[str, list[dict[str, Any]]] = {}
        for v in versions:
            chains.setdefault(v["path"], []).append(v)
        for path, chain in chains.items():
            chain.sort(key=lambda v: v["version_idx"])
            head, head_ts = chain[0]["head_commit"], chain[0]["head_timestamp"]
            # Reference keys present in each version (for fix detection).
            keysets = {v["version_idx"]: {ref_key(r) for r in refs_by_version.get(
                (path, v["version_idx"]), [])} for v in chain}
            for i, v in enumerate(chain):
                vrefs = refs_by_version.get((path, v["version_idx"]))
                if not vrefs:
                    continue
                s = v["commit"]
                nxt = chain[i + 1] if i + 1 < len(chain) else None
                e = git_text(repo, "rev-parse", f"{nxt['commit']}^1").strip() if nxt else head
                ctx_dir = posixpath.dirname(v["path_at_commit"])
                # De-duplicate references within the version, keeping the first line.
                uniq: dict[tuple, dict[str, Any]] = {}
                for r in vrefs:
                    uniq.setdefault(ref_key(r), r)
                idents = {r["ref_value"] for r in uniq.values() if r["ref_type"] == "IDENT"}
                present_s = res.idents_present(s, idents) if idents else set()
                present_e = (present_s if e == s else res.idents_present(e, idents)) \
                    if idents else set()

                def resolve(r: dict[str, Any], commit: str, present: set[str]):
                    t, val, extra = r["ref_type"], r["ref_value"], r.get("extra") or {}
                    if t == "PATH":
                        return res.resolve_path(commit, val, ctx_dir)
                    if t == "SCRIPT":
                        return res.resolve_script(commit, val, extra, ctx_dir)
                    if t == "TOOL":
                        return res.resolve_tool(commit, val, ctx_dir)
                    return res.resolve_ident(commit, val, extra, present)

                for key, r in uniq.items():
                    t = r["ref_type"]
                    ok_s, ev_s, hit_s = resolve(r, s, present_s)
                    if not ok_s:
                        counts[(t, "NEVER_RESOLVED")] += 1
                        continue
                    ok_e, ev_e, _ = (ok_s, ev_s, None) if e == s else resolve(r, e, present_e)
                    if ok_e:
                        counts[(t, "OK")] += 1
                        continue
                    counts[(t, "DRIFT")] += 1
                    candidates.append(build_candidate(
                        repo, res, repo_name, path, chain, i, r, key, s, e, ctx_dir,
                        hit_s, ev_s, ev_e, keysets, head, head_ts, fix_re))
    finally:
        res.close()
    return {"repo": repo_name, "counts": dict(counts), "candidates": candidates}


def build_candidate(repo: Path, res: Resolver, repo_name: str, path: str,
                    chain: list[dict[str, Any]], i: int, r: dict[str, Any], key: tuple,
                    s: str, e: str, ctx_dir: str, hit_s: str | None, ev_s: str, ev_e: str,
                    keysets: dict[int, set], head: str, head_ts: int,
                    fix_re: re.Pattern) -> dict[str, Any]:
    v = chain[i]
    t, val, extra = r["ref_type"], r["ref_value"], r.get("extra") or {}
    try:
        if t == "PATH":
            cause = cause_for_path(repo, s, e, hit_s or val)
        elif t == "IDENT":
            cause = cause_for_ident(repo, res, s, e, val, extra)
            ev_s = f"{ev_s} (e.g. {', '.join(res.ident_files(s, val, 3))})"
        elif t == "SCRIPT":
            cause = cause_for_script(repo, res, s, e, val, extra, ctx_dir, hit_s)
        else:
            cause = cause_for_tool(repo, res, s, e, val, ctx_dir)
        cause_error = None
    except GitError as ex:
        cause, cause_error = None, str(ex)[:200]

    # Fix: first later version where the reference disappears or its line changes.
    fix, fix_kind = None, None
    line = r["line_text"].strip()
    for later in chain[i + 1:]:
        if later["deleted"]:
            fix, fix_kind = later, "file_deleted"
            break
        if later.get("is_alias"):
            fix, fix_kind = later, "file_became_alias"
            break
        if later.get("duplicate_of_other_chain") or later["content"] is None:
            continue
        if key not in keysets.get(later["version_idx"], set()):
            fix, fix_kind = later, "reference_removed"
            break
        if line not in {ln.strip() for ln in later["content"].splitlines()}:
            fix, fix_kind = later, "line_changed"
            break

    cause_ts = cause["timestamp"] if cause else None
    end_ts = fix["timestamp"] if fix else head_ts
    resolves_at_head = None
    if not fix:
        ok_head, *_ = (res.resolve_path(head, val, ctx_dir) if t == "PATH" else
                       res.resolve_script(head, val, extra, ctx_dir) if t == "SCRIPT" else
                       res.resolve_tool(head, val, ctx_dir) if t == "TOOL" else
                       res.resolve_ident(head, val, extra, res.idents_present(head, {val})))
        resolves_at_head = ok_head
    return {
        "candidate_id": candidate_id(repo_name, path, v["commit"], key),
        "repo": repo_name,
        "context_path": path,
        "context_path_at_version": v["path_at_commit"],
        "version_idx": v["version_idx"],
        "version_commit": v["commit"],
        "version_timestamp": v["timestamp"],
        "live_end_commit": e,
        "line_no": r["line_no"],
        "line_text": r["line_text"],
        "ref_type": t,
        "ref_value": val,
        "ref_context": r["context"],
        "ref_extra": extra,
        "resolved_target_at_start": hit_s,
        "evidence_start": ev_s,
        "evidence_end": ev_e,
        "cause_commit": cause["commit"] if cause else None,
        "cause_message": cause["message"] if cause else None,
        "cause_timestamp": cause_ts,
        "cause_error": cause_error,
        "renamed_to": cause["renamed_to"] if cause else None,
        "fix_commit": fix["commit"] if fix else None,
        "fix_message": fix["message"] if fix else None,
        "fix_timestamp": fix["timestamp"] if fix else None,
        "fix_kind": fix_kind,
        "still_stale_at_head": fix is None,
        "resolves_again_at_head": resolves_at_head,
        "stale_duration_days": round((end_ts - cause_ts) / 86400, 2) if cause_ts else None,
        "right_censored": fix is None,
        "correction_message_flag": bool(fix and fix_re.search(fix["message"] or "")),
    }


# ------------------------------------------------------------------- driver
def iter_jsonl(path: Path) -> Iterator[dict[str, Any]]:
    with open(path, encoding="utf-8") as f:
        for ln in f:
            yield json.loads(ln)


def grouped_inputs() -> Iterator[tuple[str, list[dict], list[dict]]]:
    """Yield (repo, versions, refs); both files are written in the same repo order."""
    refs_iter = itertools.groupby(iter_jsonl(DATA_INTERIM / "references.jsonl"),
                                  key=lambda r: r["repo"])
    pending: dict[str, list[dict]] = {}
    for repo, vs in itertools.groupby(iter_jsonl(DATA_INTERIM / "versions.jsonl"),
                                      key=lambda v: v["repo"]):
        while repo not in pending:
            try:
                rrepo, rs = next(refs_iter)
            except StopIteration:
                break
            pending[rrepo] = list(rs)
        yield repo, list(vs), pending.pop(repo, [])


def main() -> int:
    cfg = phase1_config()
    DATA_PROCESSED.mkdir(parents=True, exist_ok=True)
    totals: Counter = Counter()
    status, n_cand = [], 0
    workers = cfg["drift"]["workers"]
    with open(DATA_PROCESSED / "candidates.jsonl", "w", encoding="utf-8") as fout, \
            ProcessPoolExecutor(max_workers=workers) as ex:
        inflight = {}
        inputs = grouped_inputs()
        bar = tqdm(desc="drift", unit="repo")

        def drain(done):
            nonlocal n_cand
            for fut in done:
                repo = inflight.pop(fut)
                try:
                    out = fut.result()
                except Exception as err:  # noqa: BLE001 - log and continue per repo
                    status.append({"repo": repo, "ok": False, "error": repr(err)[:300]})
                    continue
                for (t, outcome), n in out["counts"].items():
                    totals[(t, outcome)] += n
                for c in out["candidates"]:
                    fout.write(json.dumps(c) + "\n")
                n_cand += len(out["candidates"])
                status.append({"repo": repo, "ok": True, "error": "",
                               "n_drift": len(out["candidates"])})
                bar.update(1)

        for repo, versions, refs in inputs:
            inflight[ex.submit(process_repo, repo, versions, refs, cfg)] = repo
            if len(inflight) >= workers * 2:
                done, _ = wait(inflight, return_when=FIRST_COMPLETED)
                drain(done)
        while inflight:
            done, _ = wait(inflight, return_when=FIRST_COMPLETED)
            drain(done)
        bar.close()

    pd.DataFrame(status).to_csv(DATA_INTERIM / "drift_status.csv", index=False)
    table = pd.DataFrame([{"ref_type": t, "outcome": o, "n": n} for (t, o), n in totals.items()])
    if not table.empty:
        table = table.pivot(index="ref_type", columns="outcome", values="n").fillna(0).astype(int)
        table = table.reindex(columns=["DRIFT", "NEVER_RESOLVED", "OK"], fill_value=0)
        table.loc["TOTAL"] = table.sum()
    table.to_csv(DATA_INTERIM / "drift_summary.csv")
    print("\n=== Stage 4 summary (reference-version pairs) ===")
    print(table.to_string())
    failed = [s for s in status if not s["ok"]]
    print(f"repos processed: {len(status) - len(failed)} ok, {len(failed)} failed")
    for s in failed:
        print(f"  FAILED {s['repo']}: {s['error']}")
    print(f"DRIFT candidates written: {n_cand}")
    if n_cand < 100:
        print("WARNING: fewer than ~100 DRIFT candidates; consider increasing n_repos.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
