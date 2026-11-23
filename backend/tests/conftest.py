"""Shared pytest setup. pytest loads conftest.py automatically before any test file."""

import pytest

from app.main import init_db


@pytest.fixture(scope="session", autouse=True)
def database_ready():
    """Create the vector extension and all tables once, before the first test,
    so tests never depend on which file happens to run first."""
    init_db()
