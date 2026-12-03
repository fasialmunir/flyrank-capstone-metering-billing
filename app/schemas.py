# Pydantic request/response contracts
from uuid import UUID
from pydantic import BaseModel, Field


class GenerateRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=2000)
    input_tokens: int = Field(default=100, ge=0)
    cached_input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=250, ge=0)
    reasoning_tokens: int = Field(default=0, ge=0)

    @property
    def total_tokens(self) -> int:
        return (
            self.input_tokens
            + self.cached_input_tokens
            + self.output_tokens
            + self.reasoning_tokens
        )


class GenerateResponse(BaseModel):
    event_id: UUID
    tenant_id: UUID
    idempotency_key: str
    replayed: bool
    output: str
    tokens_charged: int
    cost_micro_cents: int
    cost_usd: str
    remaining_calls: int
    remaining_tokens: int

class CheckoutRequest(BaseModel):
    success_url: str = Field(default="http://localhost:8000/docs?checkout=success")
    cancel_url: str = Field(default="http://localhost:8000/docs?checkout=cancel")


class CheckoutResponse(BaseModel):
    checkout_url: str
    session_id: str    

    
class UsageRollupResponse(BaseModel):
    tenant_id: UUID
    tenant_name: str
    plan_id: str
    plan_name: str
    subscription_status: str
    period_start: str
    period_end: str
    used_calls: int
    call_limit: int
    remaining_calls: int
    used_tokens: int
    token_limit: int
    remaining_tokens: int
    breakdown: dict[str, int]
    total_cost_micro_cents: int
    total_cost_usd: str    