"""Stage 4 resolvers and drift detection on a throwaway git repository."""

import json
import subprocess
from dataclasses import asdict

import pytest

import phase1.drift as drift
from phase1.config import phase1_config
from phase1.extract import ExtractConfig, extract_references
from phase1.history import process_repo as history_for_repo
from phase1.resolve import (make_target_matches, parse_just_recipes, parse_make_targets,
                            parse_package_scripts, tool_resolves)


# ---------------------------------------------------------------- parsers
def test_parse_package_scripts():
    assert parse_package_scripts('{"scripts": {"build": "tsc", "test:unit": "jest"}}') == \
        {"build", "test:unit"}
    assert parse_package_scripts('{"name": "x"}') == set()
    assert parse_package_scripts("{not json") is None


def test_parse_make_targets():
    text = (".PHONY: build test\nVAR := 1\nbuild: deps\n\tgo build\n"
            "test lint:\n\tgo test\n$(BIN): x\n%.o: %.c\nrun-%:\n\techo\n")
    t = parse_make_targets(text)
    assert {"build", "test", "lint", "%.o", "run-%"} <= t
    assert "VAR" not in t and ".PHONY" not in t
    assert make_target_matches("run-api", t) and not make_target_matches("deploy", t)


def test_parse_just_recipes():
    text = ("set dotenv-load := true\nexport FOO := '1'\n\ndefault:\n  just --list\n"
            "build target='x':\n  cargo build\n@fmt:\n  cargo fmt\nalias b := build\n")
    assert parse_just_recipes(text) == {"default", "build", "fmt", "b"}


def test_tool_resolves():
    assert tool_resolves("pnpm", {"pnpm-lock.yaml"})
    assert tool_resolves("pnpm", set())                       # no lockfile at all: no conflict
    assert not tool_resolves("npm", {"yarn.lock"})            # conflicting manager present
    assert tool_resolves("npm", {"yarn.lock", "package-lock.json"})
    assert not tool_resolves("pip", {"uv.lock"})
    assert tool_resolves("poetry", {"package-lock.json"})     # different ecosystem


# ------------------------------------------------------------ integration
@pytest.fixture()
def repo(tmp_path, monkeypatch):
    root = tmp_path / "repos"
    path = root / "o__r"
    path.mkdir(parents=True)

    def run(*args):
        subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True)

    run("init", "-q", "-b", "main")
    run("config", "user.email", "t@example.com")
    run("config", "user.name", "t")

    def commit(files, msg, rm=(), mv=None):
        for name in rm:
            run("rm", "-q", name)
        if mv:
            run("mv", *mv)
        for name, text in files.items():
            p = path / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
            run("add", name)
        run("commit", "-q", "-m", msg)

    claude_v1 = ("# Guide\n\nCode lives in `src/core.py`.\n"
                 "Build with `npm run build`.\n"
                 "Use `parseConfig` for settings.\n"
                 "Docs in `docs/` folder.\n"
                 "```\nnpm install\n```\n")
    commit({"CLAUDE.md": claude_v1, "src/core.py": "def parseConfig():\n    pass\n",
            "package.json": '{"scripts": {"build": "tsc"}}',
            "package-lock.json": "{}", "docs/a.md": "x"}, "initial")
    commit({}, "move core", mv=("src/core.py", "src/engine.py"))
    commit({"package.json": '{"scripts": {"compile": "tsc"}}'}, "rename build script")
    commit({"src/engine.py": "def load_settings():\n    pass\n"}, "drop parseConfig")
    commit({"yarn.lock": "#"}, "switch to yarn", rm=["package-lock.json"])
    commit({"CLAUDE.md": claude_v1.replace("src/core.py", "src/engine.py")},
           "docs: fix outdated path in CLAUDE.md")
    # Same path re-created and deleted after v0's live range: must not be v0's cause.
    commit({"src/core.py": "x = 1\n"}, "re-add core")
    commit({}, "late delete core", rm=["src/core.py"])
    monkeypatch.setattr(drift, "DATA_REPOS", root)
    return path


def test_drift_end_to_end(repo):
    cfg = phase1_config()
    versions, _ = history_for_repo(repo, "o/r", ["CLAUDE.md"])
    ec = ExtractConfig.from_config(cfg)
    refs = []
    for v in versions:
        rs, _ = extract_references(v["content"], ec)
        refs += [{"repo": "o/r", "path": v["path"], "version_idx": v["version_idx"],
                  "commit": v["commit"], **asdict(r)} for r in rs]
    out = drift.process_repo("o/r", versions, refs, cfg)
    cands = {(c["ref_type"], c["ref_value"]): c for c in out["candidates"]
             if c["version_idx"] == 0}

    path_c = cands[("PATH", "src/core.py")]
    assert path_c["cause_message"] == "move core"
    assert path_c["renamed_to"] == "src/engine.py"
    assert path_c["fix_message"] == "docs: fix outdated path in CLAUDE.md"
    assert path_c["fix_kind"] == "reference_removed"
    assert path_c["correction_message_flag"] is True
    assert path_c["still_stale_at_head"] is False and path_c["stale_duration_days"] >= 0

    script_c = cands[("SCRIPT", "build")]
    assert script_c["cause_message"] == "rename build script"
    assert script_c["still_stale_at_head"] is True and script_c["right_censored"] is True

    ident_c = cands[("IDENT", "parseConfig")]
    assert ident_c["cause_message"] == "drop parseConfig"

    tool_c = cands[("TOOL", "npm")]
    assert tool_c["cause_message"] == "switch to yarn"

    # docs/ still exists at the end of v0's life: not a candidate.
    assert ("PATH", "docs") not in cands
    assert out["counts"][("PATH", "OK")] >= 1
    json.dumps(out["candidates"])  # serialisable
    for c in out["candidates"]:   # every cause lies in (S, E] on the first-parent chain
        anc = lambda a, b: subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor",
                                           a, b]).returncode == 0
        assert anc(c["cause_commit"], c["live_end_commit"])
        assert anc(c["version_commit"], c["cause_commit"])
        assert c["cause_commit"] != c["version_commit"]


def test_suffix_resolution(tmp_path):
    from phase1.resolve import Resolver
    subprocess.run(["git", "-C", str(tmp_path), "init", "-q", "-b", "main"], check=True)
    (tmp_path / "web" / "src" / "components").mkdir(parents=True)
    (tmp_path / "web" / "src" / "components" / "Button.tsx").write_text("x", encoding="utf-8")
    for args in (["add", "."], ["-c", "user.email=t@e.com", "-c", "user.name=t",
                                "commit", "-q", "-m", "c"]):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True)
    res = Resolver(tmp_path, [])
    try:
        ok, ev, hit = res.resolve_path("HEAD", "components/Button.tsx", "")
        assert ok and hit == "web/src/components/Button.tsx" and "suffix" in ev
        ok, _, hit = res.resolve_path("HEAD", "src/components", "")
        assert ok and hit == "web/src/components"
        assert not res.resolve_path("HEAD", "ponents/Button.tsx", "")[0]   # whole segments only
        assert res.resolve_path("HEAD", "src/components/Button.tsx", "web")[2] == \
            "web/src/components/Button.tsx"                                # ctx-relative exact
    finally:
        res.close()


def test_idents_present_matches_git_grep(tmp_path):
    """Token-index lookup must agree with `git grep -I -w -F` run one ident at a time."""
    from phase1.resolve import Resolver
    files = {
        "src/app.py": "import app.core.settings as s\nx = obj.parseConfig().value\nfoo_bar=1\n",
        "src/util.ts": "export const MAX_RETRIES = 3; // useAuthSession-like\nlet fooBarBaz;\n",
        "README.md": "onlyInMarkdown appears here\n",
        "docs/guide.txt": "onlyInDocs\n",
        "pkg/docs/x.py": "nestedDocsIdent = 1\n",
        "bin/blob.dat": "binaryIdent\0\0\0",
        "yarn.lock": "lockIdent\n",
    }
    for name, text in files.items():
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text.encode())
    for args in (["init", "-q", "-b", "main"], ["add", "."],
                 ["-c", "user.email=t@e.com", "-c", "user.name=t", "commit", "-q", "-m", "c"]):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True)
    excludes = phase1_config()["drift"]["ident_grep_excludes"]
    idents = {"app.core.settings", "core.settings", "app.core", "parseConfig", "value",
              "foo_bar", "MAX_RETRIES", "useAuthSession", "fooBar", "onlyInMarkdown",
              "onlyInDocs", "nestedDocsIdent", "binaryIdent", "lockIdent", "missingThing",
              "obj.parseConfig", "settings.missing"}
    expected = {i for i in idents if subprocess.run(
        ["git", "-C", str(tmp_path), "grep", "-q", "-I", "-w", "-F", "-e", i, "HEAD", "--", ".",
         *excludes]).returncode == 0}
    res = Resolver(tmp_path, excludes)
    try:
        res.set_ident_universe(idents)
        assert res.idents_present("HEAD", idents) == expected
        assert "useAuthSession" in expected and "fooBar" not in expected   # sanity
        assert res.ident_files("HEAD", "parseConfig") == ["src/app.py"]
    finally:
        res.close()


def test_non_ascii_rename_destination(tmp_path):
    """name-status output must not quote non-ASCII paths (core.quotePath)."""
    root = tmp_path / "o__u"
    root.mkdir()
    def run(*args):
        subprocess.run(["git", "-C", str(root), "-c", "user.email=t@e.com", "-c", "user.name=t",
                        *args], check=True, capture_output=True)
    run("init", "-q", "-b", "main")
    (root / "skills").mkdir()
    (root / "skills" / "多图.json").write_text("{}", encoding="utf-8")
    run("add", "."); run("commit", "-q", "-m", "a")
    run("mv", "skills/多图.json", "skills/剧本.json"); run("commit", "-q", "-m", "rename")
    s = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD~1"], capture_output=True,
                       text=True).stdout.strip()
    cause = drift.cause_for_path(root, s, "HEAD", "skills/多图.json")
    assert cause["message"] == "rename" and cause["renamed_to"] == "skills/剧本.json"
