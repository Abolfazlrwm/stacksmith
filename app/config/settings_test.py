"""Test settings: production settings with test-only infrastructure swaps.

Everything that ships (middleware, DRF config, security headers, apps) is
inherited unchanged from config.settings. Only the infrastructure differs:

* Database: an in-memory SQLite database by default, so the API, the ORM
  queries and the ingest task are exercised on every machine without a
  running Postgres. Migrations are disabled for SQLite because two of them
  are Postgres-only (CREATE EXTENSION vector, the HNSW index); tables are
  created straight from the models instead. Set DOCUBOT_TEST_DB=postgres
  to run against a real pgvector database with the real migrations (the
  `integration` CI job does this); tests that need pgvector operators are
  marked `@pytest.mark.postgres` and skip on SQLite.
* Cache: a per-process LocMemCache instead of Redis.

pytest-django imports this module before any conftest runs, so the
environment defaults the production settings fail closed on are set here.
"""

import os

os.environ.setdefault("DJANGO_ALLOW_INSECURE_SECRET_KEY", "true")
# Never let a test reach a real provider over the network.
os.environ.setdefault("DOCUBOT_EMBED_PROVIDER", "stub")
os.environ.setdefault("DOCUBOT_LLM_PROVIDER", "stub")
# Django's test client sends Host: testserver; production ALLOWED_HOSTS is
# a closed list (ADR-0037).
_hosts = os.environ.get("DJANGO_ALLOWED_HOSTS", "")
if "testserver" not in _hosts.split(","):
    os.environ["DJANGO_ALLOWED_HOSTS"] = (
        f"{_hosts},testserver" if _hosts else "testserver"
    )

from . import settings as _production  # noqa: E402

# Inherit every setting explicitly (Django settings are the UPPERCASE names)
# instead of `import *`, so the module namespace stays well-defined.
globals().update(
    {name: value for name, value in vars(_production).items() if name.isupper()}
)
BASE_DIR = _production.BASE_DIR
INSTALLED_APPS = _production.INSTALLED_APPS

TEST_DB = os.environ.get("DOCUBOT_TEST_DB", "sqlite").lower()

if TEST_DB != "postgres":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": ":memory:",
        }
    }
    # Build tables from the models; the Postgres-only RunSQL migrations
    # are exercised by the integration job instead.
    MIGRATION_MODULES = {
        app.rsplit(".", 1)[-1]: None for app in INSTALLED_APPS if "." not in app
    }

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "docubot-tests",
    }
}

# Uploads go to a per-run temp directory, never to /data.
DOCUBOT_UPLOAD_ROOT = os.environ.get(
    "DOCUBOT_TEST_UPLOAD_ROOT", str(BASE_DIR / ".test-uploads")
)

# Run Celery tasks inline when a test explicitly triggers them; the
# post_save signal enqueues via transaction.on_commit, which pytest-django
# only fires inside django_capture_on_commit_callbacks(execute=True).
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
