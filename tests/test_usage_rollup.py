from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models import Subscription, Tenant
from scripts.seed import seed

client = TestClient(app)


def setup_module():
    seed()


def test_ai_token_pricing_rules_and_usage_rollup():
    tenant_id = uuid4()
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        db.add(Tenant(id=tenant_id, name="Math Verification Corp", api_key_hash=f"hash_{tenant_id}"))
        db.flush()
        db.add(
            Subscription(
                tenant_id=tenant_id,
                plan_id="pro",
                status="active",
                current_period_start=now - timedelta(hours=1),
                current_period_end=now + timedelta(days=30),
            )
        )
        db.commit()

    # Exact pinned math check:
    # 1 API call             = 1 * 100,000 = 100,000 micro-cents
    # 1,000 input tokens     = 1,000 * 100 = 100,000 micro-cents
    # 2,000 cached input     = 2,000 * 25  =  50,000 micro-cents (75% cheaper than standard input)
    # 500 output tokens      = 500 * 400   = 200,000 micro-cents
    # 300 reasoning tokens   = 300 * 400   = 120,000 micro-cents (billed at output rate)
    # Expected total         =               570,000 micro-cents ($0.00570000)
    res = client.post(
        "/generate",
        headers={
            "X-Tenant-ID": str(tenant_id),
            "Idempotency-Key": f"math-check-{uuid4()}",
        },
        json={
            "prompt": "Verify token category billing",
            "input_tokens": 1000,
            "cached_input_tokens": 2000,
            "output_tokens": 500,
            "reasoning_tokens": 300,
        },
    )
    assert res.status_code == 200
    gen_data = res.json()
    assert gen_data["cost_micro_cents"] == 570_000
    assert gen_data["cost_usd"] == "$0.00570000"
    assert gen_data["tokens_charged"] == 3800

    # Verify GET /usage rollup matches exact event math and Pro limits
    usage_res = client.get("/usage", headers={"X-Tenant-ID": str(tenant_id)})
    assert usage_res.status_code == 200
    usage = usage_res.json()
    assert usage["plan_id"] == "pro"
    assert usage["used_calls"] == 1
    assert usage["call_limit"] == 50_000
    assert usage["remaining_calls"] == 49_999
    assert usage["used_tokens"] == 3800
    assert usage["token_limit"] == 5_000_000
    assert usage["total_cost_micro_cents"] == 570_000
    assert usage["total_cost_usd"] == "$0.00570000"
    assert usage["breakdown"] == {
        "input_tokens": 1000,
        "cached_input_tokens": 2000,
        "output_tokens": 500,
        "reasoning_tokens": 300,
    }