from typing import Annotated
from uuid import UUID
from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.billing import BillingService
from app.database import get_db
from app.schemas import (
    CheckoutRequest,
    CheckoutResponse,
    GenerateRequest,
    GenerateResponse,
    UsageRollupResponse,
)
from app.services import MeterService

app = FastAPI(
    title="Usage Metering & Billing Engine",
    description="Idempotent SaaS usage metering, quota enforcement, and Stripe subscription sync.",
    version="0.3.0",
)


@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.post("/generate", response_model=GenerateResponse)
def generate_completion(
    payload: GenerateRequest,
    x_tenant_id: Annotated[UUID | None, Header()] = None,
    idempotency_key: Annotated[str | None, Header(min_length=1, max_length=128)] = None,
    db: Session = Depends(get_db),
):
    if not x_tenant_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing required 'X-Tenant-ID' header.",
        )
    if not idempotency_key:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing required 'Idempotency-Key' header.",
        )

    return MeterService.record_generation(
        db=db,
        tenant_id=x_tenant_id,
        idempotency_key=idempotency_key,
        payload=payload,
    )


@app.post("/billing/checkout", response_model=CheckoutResponse)
def create_checkout(
    payload: CheckoutRequest,
    x_tenant_id: Annotated[UUID | None, Header()] = None,
    db: Session = Depends(get_db),
):
    if not x_tenant_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing required 'X-Tenant-ID' header.",
        )
    return BillingService.create_pro_checkout_session(
        db=db,
        tenant_id=x_tenant_id,
        success_url=payload.success_url,
        cancel_url=payload.cancel_url,
    )


@app.post("/webhooks/stripe")
async def stripe_webhook(
    request: Request,
    stripe_signature: Annotated[str | None, Header(alias="Stripe-Signature")] = None,
    db: Session = Depends(get_db),
):
    raw_body = await request.body()
    return BillingService.handle_webhook(
        db=db,
        raw_payload=raw_body,
        stripe_signature=stripe_signature,
    )


@app.get("/usage", response_model=UsageRollupResponse)
def get_tenant_usage(
    x_tenant_id: Annotated[UUID | None, Header()] = None,
    db: Session = Depends(get_db),
):
    if not x_tenant_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing required 'X-Tenant-ID' header.",
        )
    return MeterService.get_usage_rollup(db=db, tenant_id=x_tenant_id)    