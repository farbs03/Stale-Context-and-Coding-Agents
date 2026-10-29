"""Resolve extracted references against a repository snapshot (one commit).

Heuristic resolvers; see the table in PLAN_phase1.md Stage 3.
"""

from __future__ import annotations

import fnmatch
import json
import posixpath
import re
import subprocess
from collections import OrderedDict
from pathlib import Path
from typing import Any

from phase1.gitutil import GIT_ENV, git

LOCKFILES = {
    "npm": ["package-lock.json", "npm-shrinkwrap.json"],
    "pnpm": ["pnpm-lock.yaml"],
    "yarn": ["yarn.lock"],
    "bun": ["bun.lock", "bun.lockb"],
    "uv": ["uv.lock"],
    "poetry": ["poetry.lock"],
    "pip": [],
}
ECOSYSTEM = {"npm": "js", "pnpm": "js", "yarn": "js", "bun": "js",
             "pip": "py", "uv": "py", "poetry": "py"}
MAKEFILES = ["GNUmakefile", "makefile", "Makefile"]
JUSTFILES = ["justfile", "Justfile", ".justfile"]

MAKE_RULE = re.compile(r"^(?P<targets>[^\s#=:][^#=:]*?)\s*::?(?!=)")
JUST_RECIPE = re.compile(r"^@?(?P<name>[A-Za-z_][\w-]*)(?:\s+[^:]*?)?\s*:(?!=)")
JUST_ALIAS = re.compile(r"^alias\s+(?P<name>[\w-]+)\s*:=")
WORD_CHAIN = re.compile(r"[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*")   # git grep -w word chars
MAX_DOTTED_SEGMENTS = 8


# --------------------------------------------------------------- parsers
def parse_package_scripts(text: str) -> set[str] | None:
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return None
    scripts = data.get("scripts") if isinstance(data, dict) else None
    return set(scripts) if isinstance(scripts, dict) else set()


def parse_make_targets(text: str) -> set[str]:
    targets: set[str] = set()
    for line in text.splitlines():
        if line.startswith(("\t", " ", "#")) or "$(" in line.split(":", 1)[0]:
            continue
        m = MAKE_RULE.match(line)
        if m:
            targets.update(t for t in m.group("targets").split() if not t.startswith("."))
    return targets


def make_target_matches(target: str, targets: set[str]) -> bool:
    if target in targets:
        return True
    return any("%" in t and fnmatch.fnmatchcase(target, t.replace("%", "*")) for t in targets)


def parse_just_recipes(text: str) -> set[str]:
    names: set[str] = set()
    for line in text.splitlines():
        if not line or line[0].isspace() or line.startswith(("#", "set ", "export ", "import ")):
            continue
        m = JUST_ALIAS.match(line) or JUST_RECIPE.match(line)
        if m:
            names.add(m.group("name"))
    return names


def tool_resolves(tool: str, present_locks: set[str]) -> bool:
    """Resolves unless a conflicting same-ecosystem lockfile is present and ours is absent."""
    own = set(LOCKFILES[tool])
    if own & present_locks:
        return True
    conflicting = {lf for t, lfs in LOCKFILES.items()
                   if t != tool and ECOSYSTEM[t] == ECOSYSTEM[tool] for lf in lfs}
    return not (conflicting & present_locks)


# --------------------------------------------------------------- git access
class CatFile:
    """Persistent `git cat-file --batch` reader keyed by blob sha."""

    def __init__(self, repo: Path) -> None:
        self.proc = subprocess.Popen(["git", "-C", str(repo), "cat-file", "--batch"],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, env=GIT_ENV)

    def read(self, sha: str) -> bytes | None:
        assert self.proc.stdin and self.proc.stdout
        self.proc.stdin.write(sha.encode() + b"\n")
        self.proc.stdin.flush()
        header = self.proc.stdout.readline().split()
        if len(header) < 3 or header[1] == b"missing":
            return None
        size = int(header[2])
        data = self.proc.stdout.read(size)
        self.proc.stdout.read(1)  # trailing newline
        return data

    def close(self) -> None:
        if self.proc.poll() is None:
            self.proc.stdin.close()  # type: ignore[union-attr]
            self.proc.wait(timeout=30)


class Snapshot:
    """Files and directories of one commit."""

    def __init__(self, files: dict[str, str]) -> None:
        self.files = files                       # path -> blob sha
        dirs: set[str] = set()
        for p in files:
            parts = p.split("/")
            for k in range(1, len(parts)):
                dirs.add("/".join(parts[:k]))
        self.dirs = dirs
        self._suffixes: dict[str, list[str]] | None = None

    def exists(self, path: str) -> str | None:
        if path in self.files:
            return "file"
        if path in self.dirs:
            return "dir"
        return None

    def suffix_matches(self, suffix: str) -> list[str]:
        """Full paths (files or dirs) ending in '/<suffix>', e.g. 'components/Button.tsx'."""
        if self._suffixes is None:
            idx: dict[str, list[str]] = {}
            for p in list(self.files) + list(self.dirs):
                parts = p.split("/")
                for k in range(1, len(parts)):
                    idx.setdefault("/".join(parts[k:]), []).append(p)
            self._suffixes = idx
        return self._suffixes.get(suffix, [])


class Resolver:
    def __init__(self, repo: Path, ident_excludes: list[str], cache_size: int = 8) -> None:
        self.repo = repo
        self.excludes = ident_excludes
        self.cat = CatFile(repo)
        self._snapshots: OrderedDict[str, Snapshot] = OrderedDict()
        self._cache_size = cache_size
        self._blob_cache: dict[tuple[str, str], Any] = {}
        self._ident_cache: dict[tuple[str, frozenset[str]], set[str]] = {}
        self._exclude_globs = [x.split(")", 1)[1] if x.startswith(":(") else x
                               for x in ident_excludes]
        self._universe: frozenset[str] | set[str] = frozenset()
        self._token_cache: dict[str, frozenset[str]] = {}

    def close(self) -> None:
        self.cat.close()

    # ------------------------------------------------------------- snapshots
    def snapshot(self, commit: str) -> Snapshot:
        if commit in self._snapshots:
            self._snapshots.move_to_end(commit)
            return self._snapshots[commit]
        out = git(self.repo, "ls-tree", "-r", "-z", "--full-tree", commit)
        files = {}
        for entry in out.split(b"\0"):
            if not entry:
                continue
            meta, _, path = entry.partition(b"\t")
            mode, otype, sha = meta.split()
            if otype == b"blob":
                files[path.decode("utf-8", "replace")] = sha.decode()
        snap = Snapshot(files)
        self._snapshots[commit] = snap
        if len(self._snapshots) > self._cache_size:
            self._snapshots.popitem(last=False)
        return snap

    def _parsed_blob(self, sha: str, kind: str):
        key = (sha, kind)
        if key not in self._blob_cache:
            raw = self.cat.read(sha)
            text = raw.decode("utf-8", "replace") if raw is not None else None
            if text is None:
                val = None
            elif kind == "package":
                val = parse_package_scripts(text)
            elif kind == "make":
                val = parse_make_targets(text)
            else:
                val = parse_just_recipes(text)
            self._blob_cache[key] = val
        return self._blob_cache[key]

    # ------------------------------------------------------------- resolvers
    @staticmethod
    def candidates(value: str, ctx_dir: str) -> list[str]:
        """A reference may be relative to the repo root or to the context file's directory."""
        out = [value]
        if ctx_dir:
            out.insert(0, posixpath.normpath(posixpath.join(ctx_dir, value)))
        return out

    def resolve_path(self, commit: str, value: str, ctx_dir: str) -> tuple[bool, str, str | None]:
        """Exact match (context-dir- or root-relative), else suffix match anywhere.

        The third element lists the matched full path(s), ';'-separated.
        """
        snap = self.snapshot(commit)
        for cand in self.candidates(value, ctx_dir):
            kind = snap.exists(cand)
            if kind:
                return True, f"{kind} '{cand}' exists", cand
        matches = sorted(snap.suffix_matches(value))
        if matches:
            shown = ", ".join(f"'{m}'" for m in matches[:3])
            more = f" (+{len(matches) - 3} more)" if len(matches) > 3 else ""
            return True, f"suffix match: {shown}{more}", ";".join(matches[:50])
        return False, f"'{value}' not in tree (no exact or suffix match)", None

    def resolve_script(self, commit: str, value: str, extra: dict[str, Any],
                       ctx_dir: str) -> tuple[bool, str, str | None]:
        snap = self.snapshot(commit)
        kind = extra.get("kind")
        if kind == "package":
            if extra.get("workspace"):
                pkgs = [p for p in snap.files if posixpath.basename(p) == "package.json"
                        and "node_modules/" not in p]
            else:
                pkgs = [p for p in dict.fromkeys(self.candidates("package.json", ctx_dir))
                        if p in snap.files]
            if not pkgs:
                return False, "no package.json", None
            for p in pkgs:
                scripts = self._parsed_blob(snap.files[p], "package")
                if scripts and value in scripts:
                    return True, f"{p} defines script '{value}'", p
            return False, f"no script '{value}' in {', '.join(pkgs[:5])}", pkgs[0]
        names = MAKEFILES if kind == "make" else JUSTFILES
        base = extra.get("dir")
        dirs = [base] if base else list(dict.fromkeys([ctx_dir, ""]))
        found = []
        for d in dirs:
            for n in names:
                p = posixpath.join(d, n) if d else n
                if p in snap.files:
                    found.append(p)
                    names_ = self._parsed_blob(snap.files[p], kind)
                    ok = make_target_matches(value, names_) if kind == "make" else value in names_
                    if ok:
                        return True, f"{p} defines {'target' if kind == 'make' else 'recipe'} " \
                                     f"'{value}'", p
        if not found:
            return False, f"no {'Makefile' if kind == 'make' else 'justfile'}", None
        return False, f"'{value}' not defined in {', '.join(found)}", found[0]

    def lockfiles(self, commit: str, ctx_dir: str) -> set[str]:
        snap = self.snapshot(commit)
        all_locks = {lf for lfs in LOCKFILES.values() for lf in lfs}
        present = set()
        for d in dict.fromkeys([ctx_dir, ""]):
            for lf in all_locks:
                if (posixpath.join(d, lf) if d else lf) in snap.files:
                    present.add(lf)
        return present

    def resolve_tool(self, commit: str, value: str, ctx_dir: str) -> tuple[bool, str, None]:
        present = self.lockfiles(commit, ctx_dir)
        ok = tool_resolves(value, present)
        return ok, f"lockfiles present: {', '.join(sorted(present)) or 'none'}", None

    # Identifier lookup emulates `git grep -I -w -F <ident> <commit> -- . <excludes>`:
    # a blob contains `ident` if it appears bounded by non-word characters. Each blob is
    # tokenized once (by sha) and only tokens in the repo's ident universe are kept, so
    # later commits re-read only changed blobs. (`git grep -w -F -f` with hundreds of
    # patterns scans once per pattern and took minutes per commit.)
    def _excluded(self, path: str) -> bool:
        for pat in self._exclude_globs:
            if any(ch in pat for ch in "*?["):
                if fnmatch.fnmatchcase(path, pat):
                    return True
            elif path == pat or path.startswith(pat + "/"):
                return True
        return False

    def _blob_idents(self, sha: str) -> frozenset[str]:
        hit = self._token_cache.get(sha)
        if hit is not None:
            return hit
        raw = self.cat.read(sha)
        found: set[str] = set()
        if raw and b"\0" not in raw[:8000]:              # git's binary test (-I)
            uni = self._universe
            for chain in WORD_CHAIN.findall(raw.decode("utf-8", "replace")):
                if chain in uni:
                    found.add(chain)
                if "." in chain:
                    segs = chain.split(".")
                    n = len(segs)
                    for a in range(n):
                        for b in range(a + 1, min(n, a + MAX_DOTTED_SEGMENTS) + 1):
                            sub = ".".join(segs[a:b])
                            if sub in uni:
                                found.add(sub)
        frozen = frozenset(found)
        self._token_cache[sha] = frozen
        return frozen

    def _ensure_universe(self, idents: set[str]) -> None:
        if not idents <= self._universe:
            self._universe = self._universe | idents
            self._token_cache.clear()
            self._ident_cache.clear()

    def set_ident_universe(self, idents: set[str]) -> None:
        """All identifiers that will be queried for this repo (call once, up front)."""
        self._ensure_universe(set(idents))

    def _searchable(self, commit: str) -> list[tuple[str, str]]:
        snap = self.snapshot(commit)
        return [(p, sha) for p, sha in sorted(snap.files.items()) if not self._excluded(p)]

    def idents_present(self, commit: str, idents: set[str]) -> set[str]:
        key = (commit, frozenset(idents))
        if key in self._ident_cache:
            return self._ident_cache[key]
        found: set[str] = set()
        if idents:
            self._ensure_universe(idents)
            for _, sha in self._searchable(commit):
                found |= self._blob_idents(sha) & idents
                if len(found) == len(idents):
                    break
        self._ident_cache[key] = found
        return found

    def resolve_ident(self, commit: str, value: str, extra: dict[str, Any], present: set[str]
                      ) -> tuple[bool, str, None]:
        if value in present:
            return True, f"'{value}' occurs in non-doc files", None
        if extra.get("ident_kind") == "dotted":
            snap = self.snapshot(commit)
            as_path = value.replace(".", "/")
            for cand in (as_path, as_path + ".py"):
                if snap.exists(cand):
                    return True, f"module path '{cand}' exists", None
        return False, f"'{value}' not found in non-doc files", None

    def ident_files(self, commit: str, value: str, limit: int = 5) -> list[str]:
        self._ensure_universe({value})
        hits = []
        for path, sha in self._searchable(commit):
            if value in self._blob_idents(sha):
                hits.append(path)
                if len(hits) == limit:
                    break
        return hits
