"""Documented public list-price estimates; unknown prices return None.

Rates below are standard paid-tier public rates verified on 2026-12-08:
- Gemini API pricing: https://ai.google.dev/gemini-api/docs/pricing
- Tavily PAYG pricing: https://www.tavily.com/pricing

These are estimates, not invoices. Free tiers, negotiated plans, taxes, and
provider-side billing adjustments are not represented.
"""

from datetime import date

PRICING_CHECKED_AT = date(2026, 12, 8)
_GEMINI_USD_PER_MILLION_TOKENS = {
    "gemini-3.5-flash-lite": {"input": 0.30, "output": 2.50},
}
_TAVILY_USD_PER_CREDIT = 0.008


def estimate_gemini_cost(
    model: str | None,
    input_tokens: int | None,
    output_tokens: int | None,
    thought_tokens: int | None,
) -> tuple[float | None, str | None]:
    rates = _GEMINI_USD_PER_MILLION_TOKENS.get(model or "")
    if (
        rates is None
        or input_tokens is None
        or output_tokens is None
        or thought_tokens is None
    ):
        return None, None

    cost = (
        input_tokens * rates["input"]
        + (output_tokens + thought_tokens) * rates["output"]
    ) / 1_000_000
    basis = (
        f"Standard paid tier, checked {PRICING_CHECKED_AT.isoformat()}: "
        "Gemini 3.5 Flash-Lite $0.30/M input and $2.50/M output, "
        "including reported thought tokens."
    )
    return cost, basis


def estimate_tavily_cost(
    provider_units: float | None,
    unit_name: str | None,
) -> tuple[float | None, str | None]:
    if provider_units is None or unit_name != "credits":
        return None, None
    cost = provider_units * _TAVILY_USD_PER_CREDIT
    basis = (
        f"Tavily PAYG $0.008/credit, checked {PRICING_CHECKED_AT.isoformat()}; "
        "uses provider-reported credits."
    )
    return cost, basis
