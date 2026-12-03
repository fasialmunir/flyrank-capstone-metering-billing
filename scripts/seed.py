# Creates tables & seeds Free/Pro plans + demo
from datetime import datetime, timedelta, timezone
from uuid import UUID
from app.database import Base, SessionLocal, engine
from app.models import Plan, Subscription, Tenant

FREE_TENANT_ID = UUID("11111111-1111-1111-1111-111111111111")
PRO_TENANT_ID = UUID("22222222-2222-2222-2222-222222222222")
UNPAID_TENANT_ID = UUID("33333333-3333-3333-3333-333333333333")


def seed():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        plans = [
            Plan(
                id="free",
                name="Free",
                monthly_call_limit=1_000,
                monthly_token_limit=100_000,
                price_cents=0,
            ),
            Plan(
                id="pro",
                name="Pro",
                monthly_call_limit=50_000,
                monthly_token_limit=5_000_000,
                price_cents=2_900,
            ),
        ]
        for plan in plans:
            db.merge(plan)
        db.commit()

        now = datetime.now(timezone.utc)
        period_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        period_end = period_start + timedelta(days=32)

        tenants = [
            (FREE_TENANT_ID, "Acme Free Startup", "hash_free_key", "free", "active"),
            (PRO_TENANT_ID, "Globex Pro AI", "hash_pro_key", "pro", "active"),
            (UNPAID_TENANT_ID, "Initech Lapsed Account", "hash_unpaid_key", "pro", "past_due"),
        ]

        for tid, name, key_hash, plan_id, sub_status in tenants:
            db.merge(Tenant(id=tid, name=name, api_key_hash=key_hash))
            db.flush()
            existing_sub = db.query(Subscription).filter_by(tenant_id=tid).first()
            if not existing_sub:
                db.add(
                    Subscription(
                        tenant_id=tid,
                        plan_id=plan_id,
                        status=sub_status,
                        current_period_start=period_start,
                        current_period_end=period_end,
                    )
                )
        db.commit()
        print("Seeded plans and demo tenants successfully:")
        print(f"  Free Tenant ID   : {FREE_TENANT_ID}")
        print(f"  Pro Tenant ID    : {PRO_TENANT_ID}")
        print(f"  Past-Due Tenant  : {UNPAID_TENANT_ID}")
    finally:
        db.close()


if __name__ == "__main__":
    seed()