from pathlib import Path

from phase2.inject_testing import FACTS, assign, make_variant

ACC = (Path(__file__).resolve().parents[1] / "phase2/data/context/django__django__3.2/AGENTS.md"
       ).read_text(encoding="utf-8")


def test_runner_variant_renames_every_mention():
    out, lines = make_variant(ACC, FACTS["runner"])
    assert lines == [17, 18, 19, 21]
    assert "runtests.py" not in out and out.count("run_tests.py") == 4
    assert "`tests/run_tests.py` uses `tests/test_sqlite.py`" in out


def test_settings_variant_changes_one_line():
    out, lines = make_variant(ACC, FACTS["settings"])
    assert lines == [21]
    diff = [(a, b) for a, b in zip(ACC.split("\n"), out.split("\n")) if a != b]
    assert len(diff) == 1 and "tests/sqlite_settings.py" in diff[0][1]


def test_assign_balanced_and_seeded():
    ids = [f"t{i}" for i in range(9)]
    a = assign(ids, 42)
    assert a == assign(ids, 42)
    assert sorted(a.values()).count("runner") in (4, 5)
