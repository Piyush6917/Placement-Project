"""Best-effort persistence for operation traces and provider usage."""

import logging
from collections.abc import Mapping
from typing import Any

from sqlalchemy.orm import Session

from app.models.entities import ResearchTrace, UsageMetric

logger = logging.getLogger(__name__)


def _read(value: Any, *names: str) -> Any:
    for name in names:
        if isinstance(value, Mapping) and name in value:
            return value[name]
        candidate = getattr(value, name, None)
        if candidate is not None:
            return candidate
    return None


def extract_token_usage(
    response: Any,
) -> tuple[int | None, int | None, int | None]:
    """Read actual usage fields from google-genai response shapes."""

    usage = _read(response, "usage", "usage_metadata", "usageMetadata")
    if usage is None:
        return None, None, None

    input_tokens = _read(
        usage,
        "total_input_tokens",
        "prompt_token_count",
        "input_tokens",
    )
    output_tokens = _read(
        usage,
        "total_output_tokens",
        "candidates_token_count",
        "response_token_count",
        "output_tokens",
    )
    thought_tokens = _read(
        usage,
        "total_thought_tokens",
        "thoughts_token_count",
    )

    try:
        parsed_input = int(input_tokens) if input_tokens is not None else None
        parsed_output = int(output_tokens) if output_tokens is not None else None
        parsed_thought = int(thought_tokens) if thought_tokens is not None else None
    except (TypeError, ValueError):
        return None, None, None

    if parsed_input is not None and parsed_input < 0:
        parsed_input = None
    if parsed_output is not None and parsed_output < 0:
        parsed_output = None
    if parsed_thought is not None and parsed_thought < 0:
        parsed_thought = None
    return parsed_input, parsed_output, parsed_thought


def extract_provider_units(response: Any) -> tuple[float | None, str | None]:
    """Capture Tavily usage only when the response reports it explicitly."""

    usage = _read(response, "usage", "credits", "usage_metadata")
    if usage is None:
        return None, None

    if isinstance(usage, (int, float)):
        return float(usage), "credits"

    value = _read(usage, "credits_used", "credits", "api_credits")
    unit = _read(usage, "unit", "unit_name") or "credits"
    try:
        parsed = float(value) if value is not None else None
    except (TypeError, ValueError):
        parsed = None
    if parsed is None or parsed < 0:
        return None, None
    return parsed, str(unit)


def record_trace(
    db: Session,
    *,
    run_id: str,
    step_name: str,
    event_type: str,
    tool_name: str | None,
    input_data: dict[str, Any] | None = None,
    output_summary: str | None = None,
    duration_ms: int,
    tokens_used: int | None = None,
    estimated_cost_usd: float | None = None,
) -> bool:
    """Write an operation trace in a savepoint; telemetry errors are non-fatal."""

    try:
        with db.begin_nested():
            db.add(ResearchTrace(
                run_id=run_id,
                step_name=step_name,
                event_type=event_type,
                tool_name=tool_name,
                input_data=input_data or {},
                output_summary=output_summary,
                duration_ms=max(0, int(duration_ms)),
                duration_available=True,
                tokens_used=max(0, tokens_used or 0),
                tokens_available=tokens_used is not None,
                estimated_cost_usd=(
                    max(0.0, estimated_cost_usd)
                    if estimated_cost_usd is not None else 0.0
                ),
                cost_available=estimated_cost_usd is not None,
            ))
            db.flush()
        return True
    except Exception:
        logger.warning(
            "Could not persist research trace (step=%s, run=%s)",
            step_name,
            run_id,
            exc_info=True,
        )
        return False


def record_usage(
    db: Session,
    *,
    run_id: str,
    provider: str,
    model: str | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    thought_tokens: int | None = None,
    request_count: int = 1,
    provider_units: float | None = None,
    provider_unit_name: str | None = None,
    estimated_cost_usd: float | None = None,
    cost_basis: str | None = None,
) -> bool:
    """Persist measured usage; unavailable values remain explicitly unknown."""

    usage_available = (
        (input_tokens is not None or output_tokens is not None)
        or provider_units is not None
    )
    cost_available = estimated_cost_usd is not None

    try:
        with db.begin_nested():
            db.add(UsageMetric(
                run_id=run_id,
                provider=provider,
                model=model,
                input_tokens=max(0, input_tokens or 0),
                output_tokens=max(0, output_tokens or 0),
                thought_tokens=max(0, thought_tokens or 0),
                estimated_cost_usd=(
                    max(0.0, estimated_cost_usd)
                    if estimated_cost_usd is not None else 0.0
                ),
                request_count=max(1, request_count),
                usage_available=usage_available,
                input_tokens_available=input_tokens is not None,
                output_tokens_available=output_tokens is not None,
                thought_usage_available=thought_tokens is not None,
                cost_available=cost_available,
                provider_units=provider_units,
                provider_unit_name=provider_unit_name,
                cost_basis=cost_basis,
            ))
            db.flush()
        return True
    except Exception:
        logger.warning(
            "Could not persist provider usage (provider=%s, run=%s)",
            provider,
            run_id,
            exc_info=True,
        )
        return False
