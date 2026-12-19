"""Hallucination guardrails: verify AI numerical claims against source text and market data."""

from __future__ import annotations

import re
from typing import Any

# Common benign numbers that are structural/contextual rather than invented market figures
ALLOWED_CONTEXT_NUMBERS = {
    "1", "2", "3", "4", "5", "6", "7", "8", "9", "10",
    "12", "15", "20", "24", "30", "50", "100", "200", "500",
    "2024", "2025", "2026", "2027",
}

NUMBER_PATTERN = re.compile(r"(?<![A-Za-z0-9])(\$?\d+(?:,\d{3})*(?:\.\d+)?%?)")


def _extract_numeric_tokens(text: str) -> set[str]:
    tokens: set[str] = set()
    for match in NUMBER_PATTERN.findall(text or ""):
        cleaned = match.lstrip("$").rstrip("%").replace(",", "")
        if cleaned:
            tokens.add(cleaned)
    return tokens


def verify_ai_story_against_source(
    ai_output: dict[str, Any],
    source_text: str,
    verified_market_numbers: set[str] | None = None,
) -> tuple[bool, list[str]]:
    """
    Check that numerical claims in AI output appear in source_text or verified_market_numbers.
    Returns (is_valid, list_of_unsupported_numbers).
    """
    required_keys = {
        "headline_short",
        "what_happened",
        "simple_english",
        "why_it_matters_us",
        "affected_nasdaq_companies",
        "nq_impact",
        "nq_direction_reason",
        "time_horizon_development",
        "invalidation_triggers",
        "what_to_watch_next",
    }
    if not required_keys.issubset(ai_output.keys()):
        missing = sorted(required_keys - set(ai_output.keys()))
        return False, [f"Missing keys: {', '.join(missing)}"]

    if str(ai_output.get("nq_impact", "")).lower() not in ("bullish", "bearish", "mixed"):
        return False, ["Invalid nq_impact value"]

    source_nums = _extract_numeric_tokens(source_text)
    allowed = source_nums | ALLOWED_CONTEXT_NUMBERS | (verified_market_numbers or set())

    ai_text_blob = " ".join(str(ai_output.get(k, "")) for k in required_keys if k != "nq_impact")
    ai_nums = _extract_numeric_tokens(ai_text_blob)

    unsupported = sorted(n for n in ai_nums if n not in allowed)
    if unsupported:
        return False, unsupported
    return True, []
