# Automated proof for idempotency & 429/402
from uuid import uuid4
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.database import SessionLocal
from app.main import app
from app.models import UsageEvent
from scripts.seed import FREE_TENANT_ID, UNPAID_TENANT_ID, seed

client = TestClient(app)


def setup_module():
    seed()


def test_idempotency_prevents_double_counting():
    idem_key = f"test-idem-{uuid4()}"
    headers = {
        "X-Tenant-ID": str(FREE_TENANT_ID),
        "Idempotency-Key": idem_key,
    }
    body = {
        "prompt": "Summarize quarterly earnings",
        "input_tokens": 200,
        "cached_input_tokens": 100,
        "output_tokens": 300,
        "reasoning_tokens": 150,
    }

    r1 = client.post("/generate", json=body, headers=headers)
    assert r1.status_code == 200
    data1 = r1.json()
    assert data1["replayed"] is False

    # Exact retry with same idempotency key
    r2 = client.post("/generate", json=body, headers=headers)
    assert r2.status_code == 200
    data2 = r2.json()
    assert data2["replayed"] is True
    assert data2["event_id"] == data1["event_id"]
    assert data2["cost_micro_cents"] == data1["cost_micro_cents"]

    # Verify DB has strictly 1 row for this key
    with SessionLocal() as db:
        count = db.execute(
            select(func.count(UsageEvent.id)).where(
                UsageEvent.tenant_id == FREE_TENANT_ID,
                UsageEvent.idempotency_key == idem_key,
            )
        ).scalar_one()
        assert count == 1


def test_quota_boundary_returns_429():
    headers = {
        "X-Tenant-ID": str(FREE_TENANT_ID),
        "Idempotency-Key": f"test-over-quota-{uuid4()}",
    }
    # Free plan limit is 100,000 tokens; requesting 100,001 must fail with 429
    body = {
        "prompt": "Huge context request",
        "input_tokens": 100_001,
        "cached_input_tokens": 0,
        "output_tokens": 0,
        "reasoning_tokens": 0,
    }
    res = client.post("/generate", json=body, headers=headers)
    assert res.status_code == 429
    assert "Retry-After" in res.headers
    assert "quota exceeded" in res.json()["detail"].lower()


def test_past_due_subscription_returns_402():
    headers = {
        "X-Tenant-ID": str(UNPAID_TENANT_ID),
        "Idempotency-Key": f"test-unpaid-{uuid4()}",
    }
    res = client.post("/generate", json={"prompt": "Hello"}, headers=headers)
    assert res.status_code == 402
    assert "past_due" in res.json()["detail"].lower()