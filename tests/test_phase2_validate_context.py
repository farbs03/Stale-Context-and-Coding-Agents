from phase2.validate_context import (definition_regex, fact_module, leakage, locate,
                                     modules_overlap, prose)
from phase2.validate_context import test_names as f2p_names

DEPTH = {"django": 3, "tests": 2, "default": 2}


def test_locate_backtick_tokens_with_optional_call_parens():
    lines = ["Use `handle()` and `self.stdout`.", "`handler` is different", "`handle` again"]
    assert locate(lines, "handle") == [1, 3]
    assert locate(lines, "self.stdout") == [1]
    assert locate(["a `F` and `Func`"], "F") == [1]


def test_locate_substring_mode():
    assert locate(["    python runtests.py basic", "x"], "python runtests.py basic", "substring") == [1]


def test_definition_regex_kinds():
    src = "class Foo(Base):\n    bar = 1\n    async def baz(self):\n        pass\ndef qux(): pass\n"
    assert definition_regex("Foo", "class").search(src)
    assert definition_regex("bar", "assign").search(src)
    assert definition_regex("baz", "def").search(src)
    assert definition_regex("qux", "any").search(src)
    assert not definition_regex("Fo", "class").search(src)
    assert not definition_regex("bar", "assign").search("if bar == 1:\n")


def test_fact_module_path_and_ident():
    assert fact_module({"type": "PATH", "value": "django/db/models/sql/", "checks": []}, DEPTH) \
        == "django/db/models"
    assert fact_module({"type": "PATH", "value": "django/http/response.py", "checks": []}, DEPTH) \
        == "django/http"
    ident = {"type": "IDENT", "value": "QuerySet",
             "checks": [{"defined_in": "django/db/models/query.py", "kind": "class"}]}
    assert fact_module(ident, DEPTH) == "django/db/models"


def test_modules_overlap():
    assert modules_overlap("django/db/models", "django/db/models")
    assert modules_overlap("django/contrib", "django/contrib/auth")
    assert not modules_overlap("django/db/model", "django/db/models")
    assert not modules_overlap("django/urls", "django/http")


def test_test_names_from_fail_to_pass():
    f2p = ["test_invalid_value (model_fields.test_decimalfield.DecimalFieldTests)",
           "Trailing zeros in the fractional part aren't truncated. (app.tests.Tests)"]
    assert f2p_names(f2p) == {"test_invalid_value", "DecimalFieldTests"}


def test_leakage_detects_each_kind():
    task = {"problem_statement": "QuerySet.none() on combined queries returns all results here",
            "patch": "+++ b/x.py\n+        return self._combinator_query('union')\n+x\n",
            "FAIL_TO_PASS": ["test_union_none (queries.test_qs_combinators.QuerySetSetOperationTests)"]}
    clean = "Use `QuerySet` for queries."
    assert leakage(clean, task) == []
    assert any("6-gram" in p for p in leakage("none on combined queries returns all results", task))
    assert any("gold added line" in p for p in leakage("x return self._combinator_query('union') y", task))
    assert any("test_union_none" in p for p in leakage("see test_union_none", task))


def test_prose_drops_code_spans():
    assert "django" not in prose("see `django/db/models/sql/query.py` for details")
