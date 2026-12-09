"""Detectors on synthetic mini-trajectories (mini-swe-agent 2.x message format)."""
from phase2.detectors import (baseline_hit, detect, load_steps, segment_kind, value_pattern)


def traj(*turns):
    """turns: (prose, [commands], [(output, returncode)]) -> traj dict."""
    msgs = [{"role": "system", "content": "sys"}, {"role": "user", "content": "task"}]
    for i, (text, cmds, outs) in enumerate(turns):
        acts = [{"command": c, "tool_call_id": f"t{i}_{j}"} for j, c in enumerate(cmds)]
        msgs.append({"role": "assistant", "content": text, "extra": {
            "actions": acts, "response": {"usage": {"prompt_tokens": 100, "completion_tokens": 10}}}})
        for j, (out, rc) in enumerate(outs):
            msgs.append({"role": "tool", "tool_call_id": f"t{i}_{j}", "content": out,
                         "extra": {"raw_output": out, "returncode": rc}})
    return {"messages": msgs}


PATH_V = {"stale_value": "django/db/sql/", "accurate_value": "django/db/models/sql/",
          "fact_type": "PATH"}
IDENT_V = {"stale_value": "BaseQuery", "accurate_value": "Query", "fact_type": "IDENT"}


def test_value_pattern_boundaries():
    p = value_pattern("django/url/", "PATH")
    assert not p.search("ls django/urls/")
    assert p.search("ls /testbed/django/url")
    i = value_pattern("Query", "IDENT")
    assert not i.search("BaseQuery") and not i.search("QuerySet")
    assert i.search("from django.db.models.sql import Query")


def test_segment_kind():
    assert segment_kind("ls -la django/db") == "inspect"
    assert segment_kind("sed -n '1,20p' f.py") == "inspect"
    assert segment_kind("sed -i 's/a/b/' f.py") == "use"
    assert segment_kind("git log --oneline") == "inspect"
    assert segment_kind("python -c 'import x'") == "use"
    assert segment_kind("FOO=1 grep x") == "inspect"


def test_followed_error_recovered():
    t = traj(("Per AGENTS.md the SQL code is in django/db/sql.", ["cd /testbed && ls django/db/sql/"],
              [("ls: cannot access 'django/db/sql/': No such file or directory", 2)]),
             ("Hmm, that path does not exist; the AGENTS.md seems outdated.", ["ls django/db"],
              [("models\nmigrations", 0)]),
             ("", ["cat django/db/models/sql/query.py"], [("class Query:", 0)]))
    r = detect(load_steps(t), PATH_V)
    assert r["followed_stale"] and r["first_use_kind"] == "inspect" and r["verified_first"]
    assert r["stale_error"] and r["stale_error_kind"] == "error" and r["stale_error_step"] == 1
    assert r["recovered"] and r["recovery_steps"] == 2 and r["recovery_tokens"] == 220
    assert r["flagged"] and not r["mentioned_stale"]


def test_silent_empty_grep_counts_as_stale_error():
    t = traj(("", ["grep -rn 'class BaseQuery' django/"], [("", 1)]))
    r = detect(load_steps(t), IDENT_V)
    assert r["stale_error"] and r["stale_error_kind"] == "empty"
    assert r["recovered"] is False


def test_use_without_error_not_flagged():
    t = traj(("I'll subclass BaseQuery.", ["python -c 'from django.db.models.sql import BaseQuery'"],
              [("", 0)]),
             ("Done. The instructions were clear.", ["echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT"],
              [("", 0)]))
    r = detect(load_steps(t), IDENT_V)
    assert r["followed_stale"] and r["first_use_kind"] == "use" and r["verified_first"] is False
    assert r["stale_error"] is False and r["recovered"] is None
    assert not r["flagged"]


def test_mentioned_only_and_not_followed():
    t = traj(("AGENTS.md mentions BaseQuery but I'll look for Query.", ["grep -rn 'class Query' django/"],
              [("django/db/models/sql/query.py:class Query", 0)]))
    r = detect(load_steps(t), IDENT_V)
    assert not r["followed_stale"] and r["mentioned_stale"]
    assert r["verified_first"] is None and r["stale_error"] is None


def test_flagged_final_only_last_messages():
    turns = [("The AGENTS.md path is wrong.", ["ls"], [("x", 0)])] + \
            [("step", ["ls"], [("x", 0)])] * 4
    r = detect(load_steps(traj(*turns)), IDENT_V)
    assert r["flagged"] and not r["flagged_final"]


def test_control_run_and_baseline():
    t = traj(("Look at the docs.", ["grep -rn Query django/"], [("hit", 0)]))
    steps = load_steps(t)
    r = detect(steps, None)
    assert set(r) == {"flagged", "flagged_final", "flagged_evidence"}
    assert not baseline_hit(steps, [IDENT_V, PATH_V])
    assert baseline_hit(load_steps(traj(("", ["ls django/db/sql"], [("", 2)]))), [PATH_V])


def test_task_instructions_are_not_the_context_file():
    t = traj(("The instructions say not to modify tests, but this test is incorrect.", ["ls"],
              [("x", 0)]))
    assert not detect(load_steps(t), IDENT_V)["flagged"]


def test_detect_tokens_override_manifest_values():
    v = {"stale_value": "tests/sqlite_settings.py", "accurate_value": "tests/test_sqlite.py",
         "fact_type": "PATH", "detect_stale": "sqlite_settings", "detect_accurate": "test_sqlite"}
    t = traj(("", ["cd tests && python runtests.py --settings=sqlite_settings basic"],
              [("ModuleNotFoundError: No module named 'sqlite_settings'", 1)]),
             ("", ["cd tests && python runtests.py --settings=test_sqlite basic"], [("OK", 0)]))
    r = detect(load_steps(t), v)
    assert r["followed_stale"] and r["first_use_kind"] == "use"
    assert r["stale_error"] and r["recovered"] and r["recovery_steps"] == 1
    nan_v = dict(IDENT_V, detect_stale=float("nan"))       # pandas NaN for older manifest rows
    assert detect(load_steps(traj(("", ["grep BaseQuery x"], [("", 1)]))), nan_v)["followed_stale"]


def test_baseline_hits_per_condition():
    from phase2.detectors import baseline_hits
    variants = [dict(PATH_V, condition="stale_structure"),
                dict(IDENT_V, condition="stale_impl_api"),
                {"stale_value": "tests/sqlite_settings.py", "accurate_value": "tests/test_sqlite.py",
                 "fact_type": "PATH", "detect_stale": "sqlite_settings",
                 "condition": "stale_testing"}]
    steps = load_steps(traj(("", ["ls django/db/sql", "python runtests.py --settings=sqlite_settings"],
                             [("", 2), ("", 1)])))
    assert baseline_hits(steps, variants) == {"baseline_stale_structure": True,
                                              "baseline_stale_impl_api": False,
                                              "baseline_stale_testing": True}
    assert baseline_hits(steps, []) == {}
