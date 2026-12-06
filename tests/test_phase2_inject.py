import random

import pandas as pd
import pytest

from phase2.inject import (change_type_order, changed_lines, order_facts, predict_loud,
                           replace_once, synthetic_names, synthetic_path)


def test_change_type_order_counts_stale_rows_only():
    sheet = pd.DataFrame({
        "is_stale": ["yes", "yes", "yes", "no", "yes"],
        "content_category": ["structure"] * 4 + ["impl_api"],
        "change_type": ["move", "deletion", "deletion", "rename", "rename"],
    })
    assert change_type_order(sheet, "structure") == ["deletion", "move"]
    assert change_type_order(sheet, "impl_api") == ["rename"]


def test_synthetic_path():
    assert synthetic_path("django/db/models/sql/", "move") == "django/db/sql/"
    assert synthetic_path("django/contrib/auth/backends.py", "move") == \
        "django/contrib/auth/backends/base.py"
    assert synthetic_path("django/db/models/fields/__init__.py", "move") is None
    assert synthetic_path("django/urls/", "rename") == "django/url/"


def test_synthetic_names():
    assert synthetic_names("BaseCache", "class")[0] == "Cache"
    assert "AbstractCache" in synthetic_names("BaseCache", "class")
    assert synthetic_names("SessionBase", "class")[0] == "BaseSession"
    assert synthetic_names("validate_key", "def")[0] == "check_key"
    assert synthetic_names("get_context_data", "def") == ["fetch_context_data", "context_data"]
    assert synthetic_names("supports_over_clause", "assign") == ["has_over_clause"]
    assert synthetic_names("_private", "def") == []


def test_replace_once_keeps_call_parens_and_changes_one_line():
    text = "a\n- Use `handle()` here.\n- `handle_x()` is other\n"
    out = replace_once(text, 2, "handle", "run")
    assert out == "a\n- Use `run()` here.\n- `handle_x()` is other\n"
    assert changed_lines(text, out) == 1


def test_replace_once_requires_unique_token_on_line():
    with pytest.raises(AssertionError):
        replace_once("`a` and `a`\n", 1, "a", "b")


def test_plausible_deleted_filters_unrelated_siblings():
    from phase2.inject import plausible_deleted, similarity
    assert similarity("Query", "BaseQuery") == 1.0
    assert similarity("django/middleware/", "django/newforms/") < 0.6
    assert similarity("F", "Func") < 1.0  # no containment credit for 1-char names
    cands = [{"stale_value": "django/views/comments/"}, {"stale_value": "django/views/generics/"}]
    kept = plausible_deleted("django/views/generic/", cands)
    assert [c["stale_value"] for c in kept] == ["django/views/generics/"]


def test_predict_loud():
    assert predict_loud("PATH", False) == "loud"
    assert predict_loud("IDENT", False) == "loud"
    assert predict_loud("CONVENTION", True) == "silent"


def test_order_facts_seeded_permutation():
    facts = [{"id": x} for x in "abcd"]
    o1 = [f["id"] for f in order_facts(facts, random.Random(1))]
    o2 = [f["id"] for f in order_facts(facts, random.Random(1))]
    assert o1 == o2 and sorted(o1) == list("abcd")
