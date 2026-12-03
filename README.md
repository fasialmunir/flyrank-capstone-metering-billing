# Usage Metering & Billing Engine

An idempotent, multi-tenant SaaS usage metering, quota enforcement, and Stripe subscription synchronization service built with **Python**, **FastAPI**, and **PostgreSQL**.

## Architecture Overview

```text
+-------------------+       +--------------------------------------------------+
| Client / Evaluator| ----> | FastAPI HTTP Layer (app/main.py)                 |
+-------------------+       | - Validates X-Tenant-ID & Idempotency-Key headers|
                            | - Verifies raw Stripe-Signature HMAC bytes       |
                            +------------------------+-------------------------+
                                                     |
                            +------------------------v-------------------------+
                            | Domain & Billing Services                        |
                            | - MeterService: row-locked quota checks & replay |
                            | - Pricing: integer micro-cents AI token math     |
                            | - BillingService: Checkout & webhook state sync  |
                            +------------------------+-------------------------+
                                                     |
                            +------------------------v-------------------------+
                            | PostgreSQL 16 (Docker, Port 5433)                |
                            | - UNIQUE(tenant_id, idempotency_key)             |
                            | - processed_webhooks event deduplication         |
                            +--------------------------------------------------+