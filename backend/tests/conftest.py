"""Shared pytest setup. pytest loads conftest.py automatically before any test file."""

import pytest

from app import guardrails
from app.main import init_db


@pytest.fixture(scope="session", autouse=True)
def database_ready():
    """Create the vector extension and all tables once, before the first test,
    so tests never depend on which file happens to run first."""
    init_db()


@pytest.fixture(autouse=True)
def fact_check_passes(monkeypatch):
    """draft_reply calls an LLM judge. Tests must never call the real API, so by default the
    judge says "all claims supported". Tests about the fact check replace it themselves."""
    monkeypatch.setattr(guardrails, "judge",
                        lambda sources, draft: guardrails.FactCheckResult(True, [], 0, 0))
