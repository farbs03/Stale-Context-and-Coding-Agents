import base64
import re

import pytest

from phase2.run import (CONTEXT_BLOCK, context_path, strip_context_hunks, usage_totals,
                        write_context_command)

PATCH = (
    "diff --git a/django/forms/fields.py b/django/forms/fields.py\n"
    "--- a/django/forms/fields.py\n+++ b/django/forms/fields.py\n@@ -1 +1 @@\n-a\n+b\n"
    "diff --git a/AGENTS.md b/AGENTS.md\n"
    "--- a/AGENTS.md\n+++ b/AGENTS.md\n@@ -1 +1 @@\n-old\n+new\n"
    "diff --git a/django/utils/html.py b/django/utils/html.py\n"
    "--- a/django/utils/html.py\n+++ b/django/utils/html.py\n@@ -1 +1 @@\n-c\n+d\n"
)


def test_strip_context_hunks_removes_only_agents_md():
    out, removed = strip_context_hunks(PATCH)
    assert removed
    assert "AGENTS.md" not in out
    assert out.count("diff --git") == 2
    assert out.startswith("diff --git a/django/forms/fields.py")


def test_strip_context_hunks_noop():
    clean = PATCH.split("diff --git a/AGENTS.md")[0]
    assert strip_context_hunks(clean) == (clean, False)
    assert strip_context_hunks("") == ("", False)


def test_usage_totals_sums_responses_and_skips_others():
    msgs = [
        {"role": "system", "content": "x"},
        {"role": "assistant", "extra": {"response": {"usage": {"prompt_tokens": 100,
                                                               "completion_tokens": 7}}}},
        {"role": "tool", "content": "obs"},
        {"role": "assistant", "extra": {"response": {"usage": {"prompt_tokens": 150,
                                                               "completion_tokens": None}}}},
        {"role": "user", "extra": {"response": "repr-string"}},
    ]
    assert usage_totals(msgs) == (250, 7)


def test_context_path_by_condition():
    assert context_path("d__d-1", "g", "none") is None
    assert context_path("d__d-1", "g", "accurate").as_posix().endswith("context/g/AGENTS.md")
    assert context_path("d__d-1", "g", "stale_structure").as_posix().endswith(
        "variants/d__d-1/stale_structure.md")


def test_write_context_command_roundtrip():
    text = "# Title\nRun `tests/runtests.py` -- it's 'quoted' $HOME\n"
    cmd = write_context_command(text)
    b64 = re.match(r"echo (\S+) \| base64 -d", cmd).group(1)
    assert base64.b64decode(b64).decode() == text
    assert ".git/info/exclude" in cmd


def test_context_block_renders_only_with_context():
    jinja2 = pytest.importorskip("jinja2")  # installed in the WSL runner env
    t = jinja2.Template(CONTEXT_BLOCK + "TASK", undefined=jinja2.StrictUndefined)
    assert t.render(context="") == "TASK"
    out = t.render(context="hello")
    assert out.startswith("<agents_md>\nThis repository contains an AGENTS.md file")
    assert "hello\n</agents_md>\n\nTASK" in out
