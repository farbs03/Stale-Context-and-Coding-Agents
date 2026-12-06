from phase2.tasks import module_of, parse_test_list, patch_files

DEPTH = {"django": 3, "tests": 2, "default": 2}

PATCH = """diff --git a/django/db/models/sql/query.py b/django/db/models/sql/query.py
index 1..2 100644
--- a/django/db/models/sql/query.py
+++ b/django/db/models/sql/query.py
@@ -1 +1 @@
-a
+b
diff --git a/django/utils/html.py b/django/utils/html.py
--- a/django/utils/html.py
+++ b/django/utils/html.py
diff --git a/django/db/models/sql/query.py b/django/db/models/sql/query.py
"""


def test_patch_files_dedupes_in_order():
    assert patch_files(PATCH) == ["django/db/models/sql/query.py", "django/utils/html.py"]
    assert patch_files("") == []


def test_module_of_depths():
    assert module_of("django/db/models/sql/query.py", DEPTH) == "django/db/models"
    assert module_of("django/utils/html.py", DEPTH) == "django/utils"
    assert module_of("tests/admin_views/tests.py", DEPTH) == "tests/admin_views"
    assert module_of("docs/ref/models.txt", DEPTH) == "docs/ref"
    assert module_of("setup.py", DEPTH) == "."


def test_parse_test_list_handles_json_string_and_list():
    assert parse_test_list('["a", "b"]') == ["a", "b"]
    assert parse_test_list(["a"]) == ["a"]
    assert parse_test_list("") == []
