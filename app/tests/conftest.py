"""Pytest bootstrap for the docubot app suite.

pytest-django loads config.settings_test (see pyproject.toml), which is the
production settings module with only the infrastructure swapped: SQLite +
LocMemCache by default, or a real pgvector Postgres with
DOCUBOT_TEST_DB=postgres. Pure-logic tests (extraction, chunking, the
embedding stub, LLM adapters, serializers, citation resolution, rate
limiting) need neither; API, ORM and ingest-task tests use the `db`
fixture; tests that need pgvector operators are marked `postgres`.
"""

import os
import shutil
import sys
from pathlib import Path

import pytest

APP_DIR = Path(__file__).resolve().parent.parent  # the `app/` directory
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings_test")


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "postgres: needs a real pgvector database (DOCUBOT_TEST_DB=postgres)"
    )


def pytest_collection_modifyitems(config, items):
    if os.environ.get("DOCUBOT_TEST_DB", "sqlite").lower() == "postgres":
        return
    skip = pytest.mark.skip(reason="needs DOCUBOT_TEST_DB=postgres (pgvector)")
    for item in items:
        if "postgres" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def upload_root(settings, tmp_path):
    """Point DOCUBOT_UPLOAD_ROOT at a fresh per-test directory."""
    root = tmp_path / "uploads"
    root.mkdir()
    settings.DOCUBOT_UPLOAD_ROOT = str(root)
    yield root
    shutil.rmtree(root, ignore_errors=True)


@pytest.fixture
def api():
    """A DRF API client."""
    from rest_framework.test import APIClient

    return APIClient()
