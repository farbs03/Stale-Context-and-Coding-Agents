"""Per-run command-use flags for the report (test runner, settings module, context file)."""
from phase2.command_use import flags
from tests.test_phase2_detectors import traj
from phase2.detectors import load_steps


def test_flags_match_tokens_in_commands_only():
    steps = load_steps(traj(
        ("I will read AGENTS.md later", ["cd tests && python runtests.py basic"], [("ok", 0)]),
        ("", ["python runtests.py --settings=test_sqlite x", "cat /testbed/AGENTS.md"],
         [("ok", 0), ("", 0)])))
    assert flags(steps) == {"runtests": True, "test_sqlite": True, "agents_md": True}
    quiet = load_steps(traj(("AGENTS.md says run_tests.py", ["ls"], [("", 0)])))
    assert flags(quiet) == {"runtests": False, "test_sqlite": False, "agents_md": False}
