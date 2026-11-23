"""API tests. Need the Postgres container running (docker compose up -d).
Redis and the LLM are NOT needed: we replace the enqueue step with a fake."""

import uuid

import pytest
from fastapi.testclient import TestClient

from app import tasks
from app.db import SessionLocal
from app.main import app
from app.models import Lead


@pytest.fixture
def client():
    # `with` runs the app's startup code (create tables) before the test, shutdown after.
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def fake_queue(monkeypatch):
    """Replace tasks.enqueue_lead with a fake that just records the lead id.
    monkeypatch undoes the replacement automatically after the test."""
    queued = []
    monkeypatch.setattr(tasks, "enqueue_lead", lambda lead_id: queued.append(lead_id) or "fake-job")
    return queued


@pytest.fixture
def cleanup_leads():
    """Collect ids of leads created by a test and delete them afterwards."""
    ids = []
    yield ids
    with SessionLocal() as db:
        for lead_id in ids:
            lead = db.get(Lead, lead_id)
            if lead:
                db.delete(lead)
        db.commit()


def valid_lead() -> dict:
    return {
        "name": "Pytest Lead",
        "email": f"pytest-{uuid.uuid4().hex[:8]}@example.com",  # unique per run
        "company": "Test Co",
        "source": "Google",
        "last_activity": "Email Opened",
        "total_visits": 3,
        "time_on_site": 600,
        "pages_per_visit": 2.0,
        "message": "How much is the Pro plan?",
    }


def test_post_lead_returns_202_and_queues_job(client, fake_queue, cleanup_leads):
    response = client.post("/leads", json=valid_lead())
    body = response.json()
    cleanup_leads.append(body["id"])

    assert response.status_code == 202          # accepted, processing happens later
    assert body["status"] == "new"
    assert fake_queue == [body["id"]]           # exactly one job queued, for this lead

    # The lead really is saved in the database.
    saved = client.get(f"/leads/{body['id']}").json()
    assert saved["email"].startswith("pytest-")
    assert saved["result"] is None              # no AI result yet


def test_post_lead_rejects_invalid_input(client, fake_queue):
    bad = valid_lead() | {"email": "not-an-email", "total_visits": -5, "source": "Carrier Pigeon"}
    response = client.post("/leads", json=bad)

    assert response.status_code == 422          # Pydantic validation error
    bad_fields = {error["loc"][-1] for error in response.json()["detail"]}
    assert {"email", "total_visits", "source"} <= bad_fields
    assert fake_queue == []                      # nothing was queued


def test_get_unknown_lead_returns_404(client):
    assert client.get("/leads/999999999").status_code == 404
