# Pinned pricing constants & settings
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://billing_user:billing_pass@localhost:5433/metering_db"
    stripe_secret_key: str = "sk_test_placeholder"
    stripe_webhook_secret: str = "whsec_placeholder"
    stripe_pro_price_id: str = "price_placeholder"
    app_env: str = "development"
    app_port: int = 8000

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()

# Pinned Pricing Constants (Integer micro-cents: $1.00 = 100,000,000 micro-cents)
MICRO_CENTS_PER_USD = 100_000_000
RATE_PER_API_CALL = 100_000          # $0.001 per API call
RATE_PER_INPUT_TOKEN = 100           # $1.00 per 1M tokens
RATE_PER_CACHED_INPUT_TOKEN = 25     # $0.25 per 1M tokens (75% cheaper)
RATE_PER_OUTPUT_TOKEN = 400          # $4.00 per 1M tokens
RATE_PER_REASONING_TOKEN = 400       # $4.00 per 1M tokens (billed as output)