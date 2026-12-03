# Pure integer micro-cents math
from app.config import (
    MICRO_CENTS_PER_USD,
    RATE_PER_API_CALL,
    RATE_PER_CACHED_INPUT_TOKEN,
    RATE_PER_INPUT_TOKEN,
    RATE_PER_OUTPUT_TOKEN,
    RATE_PER_REASONING_TOKEN,
)


def calculate_event_cost_micro_cents(
    api_calls: int,
    input_tokens: int,
    cached_input_tokens: int,
    output_tokens: int,
    reasoning_tokens: int,
) -> int:
    return (
        (api_calls * RATE_PER_API_CALL)
        + (input_tokens * RATE_PER_INPUT_TOKEN)
        + (cached_input_tokens * RATE_PER_CACHED_INPUT_TOKEN)
        + (output_tokens * RATE_PER_OUTPUT_TOKEN)
        + (reasoning_tokens * RATE_PER_REASONING_TOKEN)
    )


def format_micro_cents_usd(micro_cents: int) -> str:
    dollars = micro_cents // MICRO_CENTS_PER_USD
    remainder = micro_cents % MICRO_CENTS_PER_USD
    return f"${dollars}.{remainder:08d}"