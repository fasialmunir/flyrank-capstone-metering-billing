# FastAPI app & POST /generate route
from typing import Annotated
from uuid import UUID
from fastapi import Depends, FastAPI, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import GenerateRequest, GenerateResponse
from app.services import MeterService

app = FastAPI(
    title="Usage Metering & Billing Engine",
    description="Idempotent SaaS usage metering, quota enforcement, and Stripe subscription sync.",
    version="0.2.0",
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