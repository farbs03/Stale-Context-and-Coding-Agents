"""Stage 5 deduplication, allocation, and stratified sampling."""

from collections import Counter

from phase1.sample import allocate, dedupe, draw_sample


def cand(i, repo, t="PATH", value=None, cause="c1", ts=0, path="CLAUDE.md"):
    return {"candidate_id": f"id{i:03d}", "repo": repo, "ref_type": t,
            "ref_value": value or f"v{i}", "cause_commit": cause, "version_commit": f"vc{i}",
            "version_timestamp": ts, "context_path": path, "line_no": 1}


def test_dedupe_same_repo_ref_cause():
    cs = [cand(1, "a/b", value="src/x", ts=5, path="CLAUDE.md"),
          cand(2, "a/b", value="src/x", ts=3, path="AGENTS.md"),
          cand(3, "a/b", value="src/x", cause="c2"),
          cand(4, "c/d", value="src/x")]
    out = dedupe(cs)
    assert len(out) == 3
    merged = [c for c in out if c["n_merged_duplicates"] == 1][0]
    assert merged["context_path"] == "AGENTS.md" and merged["also_in_paths"] == "CLAUDE.md"


def test_allocate_floor_and_proportional():
    a = allocate({"PATH": 900, "IDENT": 80, "SCRIPT": 15, "TOOL": 5}, 100, 10)
    assert sum(a.values()) == 100
    assert a["TOOL"] == 5 and a["SCRIPT"] == 10 and a["IDENT"] >= 10
    assert a["PATH"] > a["IDENT"]
    assert allocate({"PATH": 30, "TOOL": 2}, 100, 10) == {"PATH": 30, "TOOL": 2}


def test_draw_sample_cap_seed_and_weights():
    cs = [cand(i, f"r{i % 20}/x", t="PATH" if i % 10 else "SCRIPT") for i in range(400)]
    s1 = draw_sample(cs, 50, 3, 10, 42)
    s2 = draw_sample(cs, 50, 3, 10, 42)
    assert [c["candidate_id"] for c in s1] == [c["candidate_id"] for c in s2]
    assert len(s1) == 50
    assert max(Counter(c["repo"] for c in s1).values()) <= 3
    for c in s1:
        assert abs(c["sampling_weight"] - c["stratum_population"] / c["stratum_sample"]) < 1e-3
