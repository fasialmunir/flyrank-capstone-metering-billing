# Build Log

## Phase 1: Architecture & Design
- **Decision:** Selected Python + FastAPI + PostgreSQL (Docker) for strict type validation (Pydantic) and transactional database guarantees (`UNIQUE` constraints for idempotency).
- **Money Representation:** Chose integer micro-cents (`1 USD = 1,000,000 micro-cents`) rather than floats or standard cents so sub-cent per-token pricing (e.g., $0.15 per 1M cached tokens) stays 100% exact without floating-point rounding drift.
- **AI Assistance Note:** Drafted initial schema and API contract structure with AI assistance; manually verified composite uniqueness constraints (`tenant_id`, `idempotency_key`) so tenant A's keys never collide with tenant B's keys.