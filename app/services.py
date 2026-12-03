# MeterService (idempotency + quota checks)
from uuid import UUID
from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Plan, Subscription, Tenant, UsageEvent
from app.pricing import calculate_event_cost_micro_cents, format_micro_cents_usd
from app.schemas import GenerateRequest, GenerateResponse,UsageRollupResponse


class MeterService:
    @staticmethod
    def record_generation(
        db: Session,
        tenant_id: UUID,
        idempotency_key: str,
        payload: GenerateRequest,
    ) -> GenerateResponse:
        # 1. Fast-path idempotency check before acquiring locks
        existing = db.execute(
            select(UsageEvent).where(
                UsageEvent.tenant_id == tenant_id,
                UsageEvent.idempotency_key == idempotency_key,
            )
        ).scalar_one_or_none()

        if existing:
            cached = dict(existing.response_payload)
            cached["replayed"] = True
            return GenerateResponse(**cached)

        # 2. Verify tenant exists and lock subscription row for serialized quota check
        tenant = db.get(Tenant, tenant_id)
        if not tenant:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Tenant '{tenant_id}' not found.",
            )

        subscription = db.execute(
            select(Subscription)
            .where(Subscription.tenant_id == tenant_id)
            .with_for_update()
        ).scalar_one_or_none()

        if not subscription:
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail="No active subscription found for tenant. Please subscribe to a plan.",
            )

        # 3. Payment state check -> 402 Payment Required
        if subscription.status != "active":
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail=f"Subscription status is '{subscription.status}'. Payment or plan upgrade required.",
            )

        plan = db.get(Plan, subscription.plan_id)

        # 4. Aggregate current billing period usage
        totals = db.execute(
            select(
                func.coalesce(func.sum(UsageEvent.api_calls), 0),
                func.coalesce(
                    func.sum(
                        UsageEvent.input_tokens
                        + UsageEvent.cached_input_tokens
                        + UsageEvent.output_tokens
                        + UsageEvent.reasoning_tokens
                    ),
                    0,
                ),
            ).where(
                UsageEvent.tenant_id == tenant_id,
                UsageEvent.created_at >= subscription.current_period_start,
                UsageEvent.created_at < subscription.current_period_end,
            )
        ).one()

        used_calls = int(totals[0])
        used_tokens = int(totals[1])
        requested_tokens = payload.total_tokens

        # 5. Boundary quota enforcement -> 429 Too Many Requests
        if used_calls + 1 > plan.monthly_call_limit:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                headers={"Retry-After": "3600"},
                detail=(
                    f"Monthly API call quota exceeded ({used_calls}/{plan.monthly_call_limit} calls used "
                    f"on '{plan.name}' plan). Upgrade to Pro or wait for next billing cycle."
                ),
            )

        if used_tokens + requested_tokens > plan.monthly_token_limit:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                headers={"Retry-After": "3600"},
                detail=(
                    f"Monthly AI token quota exceeded ({used_tokens} used + {requested_tokens} requested "
                    f"exceeds {plan.monthly_token_limit} limit on '{plan.name}' plan)."
                ),
            )

        # 6. Calculate integer micro-cents cost & persist usage event
        cost_micro_cents = calculate_event_cost_micro_cents(
            api_calls=1,
            input_tokens=payload.input_tokens,
            cached_input_tokens=payload.cached_input_tokens,
            output_tokens=payload.output_tokens,
            reasoning_tokens=payload.reasoning_tokens,
        )

        remaining_calls = plan.monthly_call_limit - (used_calls + 1)
        remaining_tokens = plan.monthly_token_limit - (used_tokens + requested_tokens)

        event = UsageEvent(
            tenant_id=tenant_id,
            idempotency_key=idempotency_key,
            endpoint="POST /generate",
            api_calls=1,
            input_tokens=payload.input_tokens,
            cached_input_tokens=payload.cached_input_tokens,
            output_tokens=payload.output_tokens,
            reasoning_tokens=payload.reasoning_tokens,
            cost_micro_cents=cost_micro_cents,
            response_payload={},  # Populated immediately below once event.id is assigned
        )
        db.add(event)
        db.flush()  # Generates event.id inside transaction

        response_obj = GenerateResponse(
            event_id=event.id,
            tenant_id=tenant_id,
            idempotency_key=idempotency_key,
            replayed=False,
            output=f"[Simulated AI Response] Processed prompt ({len(payload.prompt)} chars).",
            tokens_charged=requested_tokens,
            cost_micro_cents=cost_micro_cents,
            cost_usd=format_micro_cents_usd(cost_micro_cents),
            remaining_calls=remaining_calls,
            remaining_tokens=remaining_tokens,
        )
        event.response_payload = response_obj.model_dump(mode="json")

        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            # Concurrent race safety: return the already-committed row
            existing = db.execute(
                select(UsageEvent).where(
                    UsageEvent.tenant_id == tenant_id,
                    UsageEvent.idempotency_key == idempotency_key,
                )
            ).scalar_one()
            cached = dict(existing.response_payload)
            cached["replayed"] = True
            return GenerateResponse(**cached)

        return response_obj

    @staticmethod
    def get_usage_rollup(db: Session, tenant_id: UUID) -> UsageRollupResponse:
        tenant = db.get(Tenant, tenant_id)
        if not tenant:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Tenant '{tenant_id}' not found.",
            )

        subscription = db.execute(
            select(Subscription).where(Subscription.tenant_id == tenant_id)
        ).scalar_one_or_none()

        if not subscription:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No subscription found for tenant.",
            )

        plan = db.get(Plan, subscription.plan_id)

        row = db.execute(
            select(
                func.coalesce(func.sum(UsageEvent.api_calls), 0),
                func.coalesce(func.sum(UsageEvent.input_tokens), 0),
                func.coalesce(func.sum(UsageEvent.cached_input_tokens), 0),
                func.coalesce(func.sum(UsageEvent.output_tokens), 0),
                func.coalesce(func.sum(UsageEvent.reasoning_tokens), 0),
                func.coalesce(func.sum(UsageEvent.cost_micro_cents), 0),
            ).where(
                UsageEvent.tenant_id == tenant_id,
                UsageEvent.created_at >= subscription.current_period_start,
                UsageEvent.created_at < subscription.current_period_end,
            )
        ).one()

        used_calls = int(row[0])
        input_tokens = int(row[1])
        cached_input_tokens = int(row[2])
        output_tokens = int(row[3])
        reasoning_tokens = int(row[4])
        total_cost_micro_cents = int(row[5])

        used_tokens = (
            input_tokens
            + cached_input_tokens
            + output_tokens
            + reasoning_tokens
        )

        return UsageRollupResponse(
            tenant_id=tenant.id,
            tenant_name=tenant.name,
            plan_id=plan.id,
            plan_name=plan.name,
            subscription_status=subscription.status,
            period_start=subscription.current_period_start.isoformat(),
            period_end=subscription.current_period_end.isoformat(),
            used_calls=used_calls,
            call_limit=plan.monthly_call_limit,
            remaining_calls=max(0, plan.monthly_call_limit - used_calls),
            used_tokens=used_tokens,
            token_limit=plan.monthly_token_limit,
            remaining_tokens=max(0, plan.monthly_token_limit - used_tokens),
            breakdown={
                "input_tokens": input_tokens,
                "cached_input_tokens": cached_input_tokens,
                "output_tokens": output_tokens,
                "reasoning_tokens": reasoning_tokens,
            },
            total_cost_micro_cents=total_cost_micro_cents,
            total_cost_usd=format_micro_cents_usd(total_cost_micro_cents),
        )    
        