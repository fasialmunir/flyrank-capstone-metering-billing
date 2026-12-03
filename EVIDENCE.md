# Verification Evidence — Usage Metering & Billing Engine

Every requirement from **Section 6** and acceptance probe from **Section 12** of the FlyRank Capstone Brief is verified below with automated `pytest` results, live HTTP transcripts, and PostgreSQL database queries.

---

## 1. Metering — Exactly-Once Idempotency (Probe 1)
**Requirement:** A billable action creates exactly one usage event, even under retries — deduplicated by idempotency key.

### Automated Test Proof (`pytest -v`)
```text
tests/test_metering.py::test_idempotency_prevents_double_counting PASSED
```

### Live HTTP Transcript (`POST /generate` sent twice with `Idempotency-Key: verify-phase4-key-001`)
**Request #1 (`replayed: False`):**
```text
event_id         : d7f0d54b-f9aa-44af-9712-f39510351662
tenant_id        : 22222222-2222-2222-2222-222222222222
idempotency_key  : verify-phase4-key-001
replayed         : False
output           : [Simulated AI Response] Processed prompt (11 chars).
tokens_charged   : 3800
cost_micro_cents : 570000
cost_usd         : $0.00570000
remaining_calls  : 49999
remaining_tokens : 4996200
```

**Request #2 — Exact Retry (`replayed: True`, identical `event_id`, `cost_micro_cents`, and remaining quotas):**
```text
event_id         : d7f0d54b-f9aa-44af-9712-f39510351662
tenant_id        : 22222222-2222-2222-2222-222222222222
idempotency_key  : verify-phase4-key-001
replayed         : True
output           : [Simulated AI Response] Processed prompt (11 chars).
tokens_charged   : 3800
cost_micro_cents : 570000
cost_usd         : $0.00570000
remaining_calls  : 49999
remaining_tokens : 4996200
```

---

## 2. Quotas — Boundary Honesty & `429` / `402` Status Codes (Probe 2)
**Requirement:** Usage is checked against the tenant's plan; requests over the limit are rejected with `429` / `402` and a clear explanatory message.

### Automated Test Proof (`pytest -v`)
```text
tests/test_metering.py::test_quota_boundary_returns_429 PASSED
tests/test_metering.py::test_past_due_subscription_returns_402 PASSED
```
* **Quota Ceiling (`429 Too Many Requests`):** Exceeding the Free tier limit (`100,000` tokens or `1,000` calls) rejects the request before logging a usage event, returning `429` with `Retry-After: 3600` and an explanatory detail message.
* **Lapsed Subscription (`402 Payment Required`):** Requests from `past_due` tenant `33333333-3333-3333-3333-333333333333` (`Initech Lapsed Account`) return `402` explaining that payment or plan upgrade is required.

---

## 3. Cost Calculation — Integer Micro-Cents & AI Token Pricing Rules (Probe 5)
**Requirement:** Monthly usage rolls up into a cost figure per tenant; AI token pricing handles cached input tokens, reasoning tokens, and output pricing correctly using pinned config constants (`app/config.py`).

### Pinned Pricing Constants (`app/config.py`)
* `RATE_PER_API_CALL = 100_000` micro-cents (`$0.001` / call)
* `RATE_PER_INPUT_TOKEN = 100` micro-cents (`$1.00` / 1M tokens)
* `RATE_PER_CACHED_INPUT_TOKEN = 25` micro-cents (`$0.25` / 1M tokens — 75% discount)
* `RATE_PER_OUTPUT_TOKEN = 400` micro-cents (`$4.00` / 1M tokens)
* `RATE_PER_REASONING_TOKEN = 400` micro-cents (`$4.00` / 1M tokens — billed identically to output tokens)

### Automated Test Proof (`pytest -v`)
```text
tests/test_usage_rollup.py::test_ai_token_pricing_rules_and_usage_rollup PASSED
```

### Live `GET /usage` Rollup Transcript (`Globex Pro AI`)
For `1` API call (`100,000`) + `1,000` input (`100,000`) + `2,000` cached input (`50,000`) + `500` output (`200,000`) + `300` reasoning (`120,000`), exact total = `570,000` micro-cents (`$0.00570000`):
```text
tenant_id              : 22222222-2222-2222-2222-222222222222
tenant_name            : Globex Pro AI
plan_id                : pro
plan_name              : Pro
subscription_status    : active
period_start           : 12/1/2026 5:00:00 AM
period_end             : 1/2/2027 5:00:00 AM
used_calls             : 1
call_limit             : 50000
remaining_calls        : 49999
used_tokens            : 3800
token_limit            : 5000000
remaining_tokens       : 4996200
breakdown              : @{input_tokens=1000; cached_input_tokens=2000; output_tokens=500; reasoning_tokens=300}
total_cost_micro_cents : 570000
total_cost_usd         : $0.00570000
```

---

## 4. Stripe Integration — Test Mode Checkout & Signed Webhooks (Probes 3 & 4)
**Requirement:** Subscription checkout works end-to-end in Stripe test mode; webhooks verify signatures (`400` on forged signatures), ignore duplicate event replays, and update tenant plan/status (`Free` → `Pro`).

### Automated Test Proof (`pytest -v`)
```text
tests/test_webhooks.py::test_forged_webhook_returns_400 PASSED
tests/test_webhooks.py::test_checkout_webhook_upgrades_tenant_and_deduplicates_replay PASSED
```

### Live Server & PostgreSQL Verification
1. Server logs confirming Stripe Checkout creation (`200 OK`) and forged webhook signature rejection (`400 Bad Request`):
```text
INFO:     127.0.0.1:55957 - "POST /billing/checkout HTTP/1.1" 200 OK
INFO:     127.0.0.1:56573 - "GET /docs?checkout=success HTTP/1.1" 200 OK
INFO:     127.0.0.1:50355 - "POST /webhooks/stripe HTTP/1.1" 400 Bad Request
```
2. PostgreSQL `tenants` + `subscriptions` state confirming Free → Pro upgrade with Stripe customer & subscription IDs:
```text
                  id                  |          name          | stripe_customer_id  | plan_id |  status  | stripe_subscription_id 
--------------------------------------+------------------------+---------------------+---------+----------+------------------------
 11111111-1111-1111-1111-111111111111 | Acme Free Startup      |                     | free    | active   | 
 22222222-2222-2222-2222-222222222222 | Globex Pro AI          |                     | pro     | active   | 
 33333333-3333-3333-3333-333333333333 | Initech Lapsed Account |                     | pro     | past_due | 
 3f2d3f0a-ff38-40d6-92bd-560d5543006e | Upgrade Test Org       | cus_test_a7cba2933f | pro     | active   | sub_test_42ba4a38e0
(4 rows)
```
3. PostgreSQL `processed_webhooks` table preventing duplicate webhook replay:
```text
              stripe_event_id              |         event_type         |         processed_at         
-------------------------------------------+----------------------------+------------------------------
 evt_test_d10c2631d7434c9693b0310c959c1e0f | checkout.session.completed | 2026-12-03 08:35:34.70264+00
(1 row)
```

---

## 5. Data Model, Repository Pack & Complete Test Run
**Requirement:** Multi-tenant PostgreSQL schema (`plans`, `tenants`, `subscriptions`, `usage_events`, `processed_webhooks`), clean secret hygiene (`.env` git-ignored), and complete submission pack (`README.md`, `capstone.yaml`, `EVIDENCE.md`, `BUILDLOG.md`, `.env.example`, `docs/DESIGN.md`).

### Health Probe & Repository Submission Pack Check
```text
status
------
ok

Mode                 LastWriteTime         Length Name
----                 -------------         ------ ----
-a---           12/3/2026  2:30 PM           1671 README.md
-a---           12/3/2026  2:29 PM            438 capstone.yaml
-a---           12/3/2026  2:17 PM           4743 BUILDLOG.md
-a---           12/3/2026 12:35 PM            389 .env.example
-a---           12/2/2026  7:13 PM           4340 docs/DESIGN.md
```

### Complete `pytest -v` Suite Output
```text
platform win32 -- Python 3.12.10, pytest-8.3.4, pluggy-1.7.0
configfile: pyproject.toml
testpaths: tests
collected 6 items

tests/test_metering.py::test_idempotency_prevents_double_counting PASSED                  [ 16%]
tests/test_metering.py::test_quota_boundary_returns_429 PASSED                            [ 33%]
tests/test_metering.py::test_past_due_subscription_returns_402 PASSED                     [ 50%]
tests/test_usage_rollup.py::test_ai_token_pricing_rules_and_usage_rollup PASSED           [ 66%]
tests/test_webhooks.py::test_forged_webhook_returns_400 PASSED                            [ 83%]
tests/test_webhooks.py::test_checkout_webhook_upgrades_tenant_and_deduplicates_replay PASSED                             [100%]

6 passed, 1 warning in 7.21s
```