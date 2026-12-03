from datetime import datetime, timedelta, timezone
from uuid import UUID
import stripe
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.models import ProcessedWebhook, Subscription, Tenant

stripe.api_key = settings.stripe_secret_key


def _unix_to_utc(ts: int | None, fallback_days: int = 0) -> datetime:
    if ts is not None:
        return datetime.fromtimestamp(ts, tz=timezone.utc)
    return datetime.now(timezone.utc) + timedelta(days=fallback_days)


class BillingService:
    @staticmethod
    def create_pro_checkout_session(
        db: Session,
        tenant_id: UUID,
        success_url: str,
        cancel_url: str,
    ) -> dict:
        tenant = db.get(Tenant, tenant_id)
        if not tenant:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Tenant '{tenant_id}' not found.",
            )

        session_params = {
            "mode": "subscription",
            "line_items": [{"price": settings.stripe_pro_price_id, "quantity": 1}],
            "success_url": success_url,
            "cancel_url": cancel_url,
            "client_reference_id": str(tenant.id),
            "metadata": {"tenant_id": str(tenant.id), "target_plan": "pro"},
            "subscription_data": {
                "metadata": {"tenant_id": str(tenant.id), "target_plan": "pro"}
            },
        }
        if tenant.stripe_customer_id:
            session_params["customer"] = tenant.stripe_customer_id

        try:
            session = stripe.checkout.Session.create(**session_params)
        except stripe.StripeError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Stripe Checkout error: {exc.user_message or str(exc)}",
            ) from exc

        return {"checkout_url": session.url, "session_id": session.id}

    @staticmethod
    def handle_webhook(db: Session, raw_payload: bytes, stripe_signature: str | None) -> dict:
        if not stripe_signature:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Missing Stripe-Signature header.",
            )

        # 1. Verify cryptographic signature against raw payload bytes
        try:
            event = stripe.Webhook.construct_event(
                payload=raw_payload,
                sig_header=stripe_signature,
                secret=settings.stripe_webhook_secret,
            )
        except (ValueError, stripe.SignatureVerificationError) as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid Stripe webhook signature or malformed payload.",
            ) from exc

        event_id = event["id"]
        event_type = event["type"]

        # 2. Deduplicate event ID so replayed webhooks never apply twice
        already_processed = db.get(ProcessedWebhook, event_id)
        if already_processed:
            return {"status": "ignored_duplicate", "event_id": event_id}

        db.add(ProcessedWebhook(stripe_event_id=event_id, event_type=event_type))
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            return {"status": "ignored_duplicate", "event_id": event_id}

        # 3. Apply verified subscription state updates
        data_obj = event["data"]["object"]

        if event_type == "checkout.session.completed":
            BillingService._on_checkout_completed(db, data_obj)
        elif event_type == "customer.subscription.updated":
            BillingService._on_subscription_updated(db, data_obj)
        elif event_type == "customer.subscription.deleted":
            BillingService._on_subscription_deleted(db, data_obj)

        db.commit()
        return {"status": "processed", "event_id": event_id, "event_type": event_type}

    @staticmethod
    def _resolve_tenant(db: Session, obj: dict) -> Tenant | None:
        metadata = obj.get("metadata") or {}
        tenant_id_str = obj.get("client_reference_id") or metadata.get("tenant_id")
        if tenant_id_str:
            try:
                tenant = db.get(Tenant, UUID(tenant_id_str))
                if tenant:
                    return tenant
            except ValueError:
                pass

        customer_id = obj.get("customer")
        if customer_id:
            return db.execute(
                select(Tenant).where(Tenant.stripe_customer_id == customer_id)
            ).scalar_one_or_none()
        return None

    @staticmethod
    def _on_checkout_completed(db: Session, session_obj: dict) -> None:
        tenant = BillingService._resolve_tenant(db, session_obj)
        if not tenant:
            return

        customer_id = session_obj.get("customer")
        stripe_sub_id = session_obj.get("subscription")

        if customer_id and not tenant.stripe_customer_id:
            tenant.stripe_customer_id = customer_id

        sub = db.execute(
            select(Subscription).where(Subscription.tenant_id == tenant.id).with_for_update()
        ).scalar_one_or_none()

        now = datetime.now(timezone.utc)
        if sub:
            sub.plan_id = "pro"
            sub.status = "active"
            if stripe_sub_id:
                sub.stripe_subscription_id = stripe_sub_id
            sub.current_period_start = now
            sub.current_period_end = now + timedelta(days=30)

    @staticmethod
    def _on_subscription_updated(db: Session, sub_obj: dict) -> None:
        stripe_sub_id = sub_obj.get("id")
        sub = None
        if stripe_sub_id:
            sub = db.execute(
                select(Subscription)
                .where(Subscription.stripe_subscription_id == stripe_sub_id)
                .with_for_update()
            ).scalar_one_or_none()

        if not sub:
            tenant = BillingService._resolve_tenant(db, sub_obj)
            if tenant:
                sub = db.execute(
                    select(Subscription)
                    .where(Subscription.tenant_id == tenant.id)
                    .with_for_update()
                ).scalar_one_or_none()

        if not sub:
            return

        stripe_status = sub_obj.get("status", "active")
        if stripe_status in ("active", "trialing"):
            sub.status = "active"
            sub.plan_id = "pro"
        elif stripe_status in ("past_due", "unpaid", "incomplete"):
            sub.status = "past_due"
        elif stripe_status == "canceled":
            sub.status = "canceled"
            sub.plan_id = "free"

        if sub_obj.get("current_period_start"):
            sub.current_period_start = _unix_to_utc(sub_obj["current_period_start"])
        if sub_obj.get("current_period_end"):
            sub.current_period_end = _unix_to_utc(sub_obj["current_period_end"])

    @staticmethod
    def _on_subscription_deleted(db: Session, sub_obj: dict) -> None:
        stripe_sub_id = sub_obj.get("id")
        sub = None
        if stripe_sub_id:
            sub = db.execute(
                select(Subscription)
                .where(Subscription.stripe_subscription_id == stripe_sub_id)
                .with_for_update()
            ).scalar_one_or_none()

        if not sub:
            tenant = BillingService._resolve_tenant(db, sub_obj)
            if tenant:
                sub = db.execute(
                    select(Subscription)
                    .where(Subscription.tenant_id == tenant.id)
                    .with_for_update()
                ).scalar_one_or_none()

        if sub:
            sub.plan_id = "free"
            sub.status = "active"
            sub.stripe_subscription_id = None