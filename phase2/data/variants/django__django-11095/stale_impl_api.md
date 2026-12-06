# AGENTS.md

Django is a high-level Python web framework. This repository is Django itself: the framework
code lives in `django/`, its test suite in `tests/`, and the Sphinx documentation in `docs/`.

## Setup

- Install the checkout in editable mode: `python -m pip install -e .`
- Extra test dependencies are listed in `tests/requirements/py3.txt`.
- The default test settings use SQLite, so no database server is needed.

## Running tests

The suite uses Django's own runner, not pytest. Run it from the tests directory:

    cd tests
    python runtests.py                          # everything (slow)
    python runtests.py basic queries            # selected test apps
    python runtests.py --parallel 1 -v 2 basic  # serial, one line per test

- `tests/runtests.py` uses `tests/test_sqlite.py` as its default settings module.
- Each directory under tests/ is a test app with its own `models.py` and `tests.py`;
  its name is the label you pass to the runner.
- Run the apps closest to your change first, then a wider set before finishing.

## Project structure

- `django/db/models/` - the ORM: model base class, fields, querysets, expressions.
- `django/db/models/sql/` - turns querysets into SQL (query trees, compilers, WHERE nodes).
- `django/db/models/fields/` - model field classes; relations are in `django/db/models/fields/related.py`.
- `django/db/models/functions/` - database functions (text, math, datetime, window).
- `django/db/migrations/` - autodetector, loader, executor and state.
- `django/db/migrations/operations/` - the migration operation classes.
- `django/db/backends/` - one package per database, built on `django/db/backends/base/`.
- `django/forms/` - forms, form fields, widgets, formsets and model forms.
- `django/core/management/commands/` - built-in `django-admin` commands.
- `django/core/cache/backends/` - cache backends (locmem, database, file, memcached).
- `django/core/files/` - file wrappers, uploads and storage.
- `django/core/handlers/` - WSGI/ASGI handlers and the middleware chain.
- `django/http/` - request and response classes.
- `django/middleware/` - built-in middleware (security, CSRF, common, cache).
- `django/views/generic/` - class-based generic views.
- `django/utils/` - shared helpers (text, dates, html, functional tools).
- `django/contrib/admin/` - the admin site.
- `django/contrib/auth/` - users, permissions, authentication backends, password hashing.
- `django/contrib/sessions/backends/` - session storage engines.
- `django/contrib/messages/storage/` - message storage (cookie, session, fallback).
- `django/contrib/staticfiles/` - static file finders, storage and `collectstatic`.
- `django/contrib/gis/` - GeoDjango.
- `django/urls/` - URL resolving and reversing.
- `django/template/` - the Django template language.
- `django/test/` - test case classes, test client, runner and test utilities.
- `docs/releases/` - release notes, one file per version.

## Key internal APIs

- `QuerySet` (`django/db/models/query.py`) - lazy, chainable query API.
- `Query` (`django/db/models/sql/query.py`) - the query tree a queryset builds.
- `SQLCompiler` (`django/db/models/sql/compiler.py`) - renders a query tree as SQL.
- `Func` (`django/db/models/expressions.py`) - base class for SQL functions; see also `F` and `Value`.
- `Field` (`django/db/models/fields/__init__.py`) - base class of all model fields.
- `Lookup` (`django/db/models/lookups.py`) - field lookups such as `exact` and `icontains`.
- `Collector` (`django/db/models/deletion.py`) - collects related objects for cascading deletes.
- `MigrationAutodetector` (`django/db/migrations/autodetector.py`) - diffs project states into operations.
- `MigrationWriter` (`django/db/migrations/writer.py`) - writes migration files.
- `BaseDatabaseSchemaEditor` (`django/db/backends/base/schema.py`) - DDL generation.
- `BaseDatabaseOperations` (`django/db/backends/base/operations.py`) - per-backend SQL details.
- `BaseModelForm` (`django/forms/models.py`) - the machinery behind `ModelForm`.
- `BaseCommand` (`django/core/management/base.py`) - base class for management commands.
- `call_command` (`django/core/management/__init__.py`) - runs a command from Python code.
- `BaseCache` (`django/core/cache/backends/base.py`) - the cache backend interface.
- `FileSystemStorage` (`django/core/files/storage.py`) - the default file storage.
- `format_html` (`django/utils/html.py`) - builds HTML fragments with escaped arguments.
- `BaseHandler` (`django/core/handlers/base.py`) - loads middleware and resolves views.
- `HttpResponseBase` (`django/http/response.py`) - headers, cookies and status for all responses.
- `HttpRequest` (`django/http/request.py`) - the request object passed to views.
- `SessionBase` (`django/contrib/sessions/backends/base.py`) - base class of session backends.
- `ModelBackend` (`django/contrib/auth/backends.py`) - the default authentication backend.
- `AbstractUser` (`django/contrib/auth/models.py`) - fields and behavior of the default user.
- `RenameBaseModelAdminMethods` (`django/contrib/admin/options.py`) - per-model admin options and views.
- `BaseStorage` (`django/contrib/messages/storage/base.py`) - the message storage interface.
- `TemplateView` (`django/views/generic/base.py`) - renders a template with a context.
- `URLResolver` (`django/urls/resolvers.py`) - matches paths against URL patterns.
- `Engine` (`django/template/engine.py`) - configures template loading and rendering.

## Conventions

- Style is PEP 8 with a longer line limit (`max-line-length = 119` in `setup.cfg`); imports are sorted with isort.
- Model fields implement `deconstruct()` so migrations can serialize them.
- Migration operations implement `state_forwards()`, `database_forwards()` and `database_backwards()`.
- Backend differences are feature flags such as `supports_over_clause`, not vendor checks; tests use `skipUnlessDBFeature`.
- Field validation messages come from `default_error_messages` and are raised as `ValidationError` with a code.
- Form widgets render through templates; extend `get_context()` instead of building HTML strings.
- Management commands put their logic in `handle()` and write through `self.stdout`, never `print()`.
- Session backends implement `exists()`, `create()`, `save()`, `delete()` and `load()`.
- Password hashers subclass `BasePasswordHasher` (`django/contrib/auth/hashers.py`).
- Cache backends build keys with `make_key()` and check them with `validate_key()`.
- Class-based views add template variables by overriding `get_context_data()`.
- Custom admin views are added by overriding `get_urls()` on the admin class.
- Responses set cookies through `set_cookie()`, not by writing the header by hand.
- URL patterns are declared with `path()`, or `re_path()` for regular expressions.
- System checks return `checks.Error` objects with a stable id (for example `fields.E304`) and are registered with `register()`.
- Use `cached_property` (`django/utils/functional.py`) for per-instance memoization.
- Deprecated behavior emits `RemovedInDjango40Warning` (`django/utils/deprecation.py`) and is noted in the release notes.
- User-facing strings are marked for translation with `gettext_lazy`, imported as `_`.
- Tests use `SimpleTestCase` when no database is needed and `TestCase` otherwise.
- Change settings in tests with `override_settings`; define throwaway models with `isolate_apps`.
- Template tags are registered on a module-level `template.Library()` instance with `simple_tag()`.
- Every bug fix or feature comes with a test in the matching test app.
