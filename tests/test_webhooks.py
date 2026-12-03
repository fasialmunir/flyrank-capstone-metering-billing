import hashlib
import hmac
import json
import time
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models import Subscription, Tenant
from scripts.seed import seed

client = TestClient(app)


def setup_module():
    seed()


def _sign_stripe_payload(payload_bytes: bytes, secret: str) -> str:
    timestamp = int(time.time())
    signed_payload = f"{timestamp}.".encode("utf-8") + payload_bytes
    sig = hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={sig}"


def test_forged_webhook_returns_400():
    payload = json.dumps({"id": "evt_forged_1", "type": "checkout.session.completed"}).encode()
    res = client.post(
        "/webhooks/stripe",
        content=payload,
        headers={"Stripe-Signature": "t=1700000000,v1=deadbeef"},
    )
    assert res.status_code == 400


def test_checkout_webhook_upgrades_tenant_and_deduplicates_replay():
    # Create an isolated tenant on Free plan for upgrade test
    tenant_id = uuid4()
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        db.add(Tenant(id=tenant_id, name="Upgrade Test Org", api_key_hash=f"hash_{tenant_id}"))
        db.flush()
        db.add(
            Subscription(
                tenant_id=tenant_id,
                plan_id="free",
                status="active",
                current_period_start=now,
                current_period_end=now + timedelta(days=30),
            )
        )
        db.commit()

    event_id = f"evt_test_{uuid4().hex}"
    event_body = {
        "id": event_id,
        "type": "checkout.session.completed",
        "data": {
            "object": {
                "id": f"cs_test_{uuid4().hex}",
                "client_reference_id": str(tenant_id),
                "customer": f"cus_test_{uuid4().hex[:10]}",
                "subscription": f"sub_test_{uuid4().hex[:10]}",
            }
        },
    }
    raw_bytes = json.dumps(event_body).encode("utf-8")
    valid_sig = _sign_stripe_payload(raw_bytes, settings.stripe_webhook_secret)

    # First delivery -> processed, flips Free -> Pro
    r1 = client.post("/webhooks/stripe", content=raw_bytes, headers={"Stripe-Signature": valid_sig})
    assert r1.status_code == 200
    assert r1.json()["status"] == "processed"

    with SessionLocal() as db:
        sub = db.execute(
            select(Subscription).where(Subscription.tenant_id == tenant_id)
        ).scalar_one()
        assert sub.plan_id == "pro"
        assert sub.status == "active"

    # Replay exact same event -> ignored cleanly
    r2 = client.post("/webhooks/stripe", content=raw_bytes, headers={"Stripe-Signature": valid_sig})
    assert r2.status_code == 200
    assert r2.json()["status"] == "ignored_duplicate"