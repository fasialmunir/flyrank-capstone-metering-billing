# Usage Metering & Billing Engine — System Design Document

## 1. Problem Statement
Multi-tenant SaaS and AI platforms must track customer consumption, enforce plan limits in real time, calculate accurate monetary charges across varied AI token categories, and synchronize subscription tiers with Stripe. Naive implementations risk double-charging on network retries, allowing quota overruns under concurrency, losing precision via floating-point arithmetic, or accepting spoofed/replayed payment webhooks.

This service provides an **idempotent, transactional metering and billing backend** with strict tenant isolation, integer-based cost math, and signature-verified Stripe synchronization.

---

## 2. Explicit Non-Goal
* **No Real-Time Proration or Overage Billing in Core:** Plan upgrades take effect immediately upon verified Stripe webhook receipt, and requests beyond hard plan quotas are rejected (`429` / `402`) rather than billed as pay-as-you-go overages. *(Note: Real LLM inference is also out of scope; token counts are simulated inputs to the metering engine.)*

---

## 3. Plans, Quotas & Pinned Pricing Constants
All monetary values are stored and calculated as **integer micro-cents** (`$1.00 = 100 cents = 100,000,000 micro-cents`) to eliminate floating-point rounding errors on fractional token rates.

| Plan Tier | Monthly API Call Quota | Monthly AI Token Quota | Base Monthly Price |
| :--- | :--- | :--- | :--- |
| **Free** | `1,000` calls | `100,000` tokens | `$0.00` (`0` cents) |
| **Pro** | `50,000` calls | `5,000,000` tokens | `$29.00` (`2,900` cents) |

### Pinned Usage Pricing Rates (Config Constants)
* **API Calls:** `$0.001` per call (`100,000` micro-cents / call)
* **Standard Input Tokens:** `$1.00` per 1M tokens (`100` micro-cents / token)
* **Cached Input Tokens:** `$0.25` per 1M tokens (`25` micro-cents / token — 75% discount)
* **Output Tokens:** `$4.00` per 1M tokens (`400` micro-cents / token)
* **Reasoning Tokens:** `$4.00` per 1M tokens (`400` micro-cents / token — billed identically to output tokens)

> **Rollup Formula:**
> `total_micro_cents = (api_calls * 100_000) + (input_tokens * 100) + (cached_input_tokens * 25) + ((output_tokens + reasoning_tokens) * 400)`

---

## 4. Database Schema (PostgreSQL)

```sql
CREATE TABLE plans (
    id VARCHAR(32) PRIMARY KEY,               -- 'free', 'pro'
    name VARCHAR(64) NOT NULL,
    monthly_call_limit BIGINT NOT NULL,
    monthly_token_limit BIGINT NOT NULL,
    price_cents INTEGER NOT NULL
);

CREATE TABLE tenants (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(120) NOT NULL,
    api_key_hash VARCHAR(128) UNIQUE NOT NULL,
    stripe_customer_id VARCHAR(64) UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE subscriptions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID UNIQUE NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    plan_id VARCHAR(32) NOT NULL REFERENCES plans(id),
    stripe_subscription_id VARCHAR(64) UNIQUE,
    status VARCHAR(32) NOT NULL,              -- 'active', 'past_due', 'canceled'
    current_period_start TIMESTAMPTZ NOT NULL,
    current_period_end TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE usage_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    idempotency_key VARCHAR(128) NOT NULL,
    endpoint VARCHAR(64) NOT NULL,
    api_calls INTEGER NOT NULL DEFAULT 1,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    cached_input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    reasoning_tokens INTEGER NOT NULL DEFAULT 0,
    cost_micro_cents BIGINT NOT NULL,
    response_payload JSONB NOT NULL,          -- Cached response for exact retry replay
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_tenant_idempotency UNIQUE (tenant_id, idempotency_key)
);

CREATE INDEX idx_usage_tenant_period ON usage_events (tenant_id, created_at);

CREATE TABLE processed_webhooks (
    stripe_event_id VARCHAR(128) PRIMARY KEY, -- Prevents duplicate Stripe event replay
    event_type VARCHAR(64) NOT NULL,
    processed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);