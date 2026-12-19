"""AI financial news interpreter with structured JSON validation and deterministic fallback."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from src.analysis.guardrails import verify_ai_story_against_source
from src.analysis.ollama_client import OllamaClient
from src.market.collector import MarketSnapshot
from src.news.collector import NewsArticle

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a senior Nasdaq-100 (NQ) futures financial analyst.
Read ONLY the provided article text and verified context.
NEVER invent prices, economic figures, consensus forecasts, earnings results, or timestamps.
If a number is not in the provided text, do not state it.
Write in simple, everyday English without jargon.
Return a valid JSON object with EXACTLY these keys:
(Note: Higher interest rates, hawkish Fed comments, or hotter inflation are generally BEARISH for Nasdaq-100 / NQ; rate cuts, dovish Fed, or cooling inflation are generally BULLISH.)
- "headline_short": string (original short 6-10 word headline, not truncated)
- "what_happened": string (1-2 sentences)
- "simple_english": string (1-2 sentences explaining what it means)
- "why_it_matters_us": string (1 sentence on US economy or stock market impact)
- "affected_nasdaq_companies": string (specific companies or sectors, e.g. NVDA, semis, mega-cap tech)
- "nq_impact": string (must be exactly one of: "bullish", "bearish", "mixed")
- "nq_direction_reason": string (1-2 sentences why it is bullish, bearish, or mixed for NQ)
- "time_horizon_development": string (1 sentence on how impact could develop over time)
- "invalidation_triggers": string (1 sentence on what could invalidate this interpretation)
- "what_to_watch_next": string (1 sentence on what an NQ trader should watch next)
"""


@dataclass
class InterpretedStory:
    """Validated story interpretation (AI or deterministic fallback)."""

    article: NewsArticle
    headline_short: str
    what_happened: str
    simple_english: str
    why_it_matters_us: str
    affected_nasdaq_companies: str
    nq_impact: str  # "bullish" | "bearish" | "mixed"
    nq_direction_reason: str
    time_horizon_development: str
    invalidation_triggers: str
    what_to_watch_next: str
    used_ai: bool
    fallback_reason: str | None = None


def _verified_market_num_set(market: MarketSnapshot | None) -> set[str]:
    nums: set[str] = set()
    if not market:
        return nums
    for q in list(market.core.values()) + market.tech_leaders + market.global_indices:
        if q.price is not None:
            nums.add(f"{q.price:.2f}".rstrip("0").rstrip("."))
            nums.add(str(q.price))
        if q.change_pct is not None:
            nums.add(f"{abs(q.change_pct):.2f}".rstrip("0").rstrip("."))
            nums.add(str(abs(q.change_pct)))
    return nums


def deterministic_fallback_story(article: NewsArticle, reason: str) -> InterpretedStory:
    """Deterministic Python interpretation when Ollama is unavailable or fails guardrails."""
    topics = set(article.matched_topics)
    blob = f"{article.title} {article.rss_summary}".lower()

    bullish_cues = sum(1 for w in ("cut", "cooling", "beats", "surge", "growth", "easing", "dovish", "record", "demand") if w in blob)
    bearish_cues = sum(1 for w in ("hike", "hotter", "misses", "tariff", "ban", "restriction", "hawkish", "war", "recession", "layoff", "yields rise") if w in blob)

    if bullish_cues > bearish_cues:
        impact = "bullish"
        reason_text = "Headline/summary tone leans supportive for Nasdaq growth or rate expectations."
    elif bearish_cues > bullish_cues:
        impact = "bearish"
        reason_text = "Headline/summary tone suggests headwinds from rates, policy, or tech-sector risk."
    else:
        impact = "mixed"
        reason_text = "Development carries two-sided implications depending on bond yields and follow-through."

    if "tech" in topics:
        affected = "Mega-cap tech & semiconductors (NVDA, MSFT, AAPL, AVGO, AMD)"
    elif "fed" in topics or "bonds" in topics or "inflation" in topics:
        affected = "Rate-sensitive Nasdaq-100 growth stocks and long-duration tech"
    else:
        affected = "Broad Nasdaq-100 constituents via macro risk sentiment"

    short_hl = article.title[:75].rstrip(" -|:")
    access_prefix = "" if article.full_text_accessible else "[Limited to RSS summary: source blocked full text] "

    return InterpretedStory(
        article=article,
        headline_short=short_hl,
        what_happened=f"{access_prefix}{article.title} (Source: {article.source_name}).",
        simple_english=article.rss_summary[:240] or article.title,
        why_it_matters_us="May shift US equity risk appetite, Treasury yields, or tech earnings expectations.",
        affected_nasdaq_companies=affected,
        nq_impact=impact,
        nq_direction_reason=reason_text,
        time_horizon_development="Initial reaction may fade or build depending on Treasury yield confirmation.",
        invalidation_triggers="A sharp reversal in US 10-year yields or contradictory official data.",
        what_to_watch_next="Watch QQQ/NQ reaction alongside US 10-year yield and semiconductor leaders.",
        used_ai=False,
        fallback_reason=reason,
    )


def interpret_articles(
    articles: list[NewsArticle],
    ollama: OllamaClient,
    market: MarketSnapshot | None = None,
    max_ai_articles: int = 8,
) -> tuple[list[InterpretedStory], bool]:
    """
    Interpret articles with local Ollama + hallucination guardrails.
    Returns (interpreted_stories, ai_was_available).
    """
    ai_available = ollama.is_healthy() and ollama.has_model()
    verified_nums = _verified_market_num_set(market)
    results: list[InterpretedStory] = []

    try:
        for idx, art in enumerate(articles):
            if not ai_available or idx >= max_ai_articles:
                reason = "Ollama unavailable" if not ai_available else "Max AI article cap reached"
                results.append(deterministic_fallback_story(art, reason))
                continue

            body_for_ai = art.full_text if art.full_text_accessible else art.rss_summary
            access_status = "FULL ARTICLE TEXT" if art.full_text_accessible else "RSS SUMMARY ONLY (full page blocked/unavailable)"
            user_prompt = (
                f"Source: {art.source_name}\n"
                f"Category: {art.category}\n"
                f"Published UTC: {art.published_utc.strftime('%Y-%m-%d %H:%M UTC')}\n"
                f"Access Status: {access_status}\n"
                f"Title: {art.title}\n\n"
                f"Text:\n{body_for_ai}"
            )

            ai_json = ollama.generate_json(SYSTEM_PROMPT, user_prompt)
            if ai_json is None:
                results.append(deterministic_fallback_story(art, "Ollama returned no/invalid JSON"))
                continue

            source_for_check = f"{art.title}\n{art.rss_summary}\n{art.full_text}"
            ok, bad_nums = verify_ai_story_against_source(ai_json, source_for_check, verified_nums)
            if not ok:
                logger.warning("Guardrail rejected AI output for '%s': %s", art.title, bad_nums)
                results.append(
                    deterministic_fallback_story(
                        art,
                        f"AI guardrail rejected unsupported claims: {bad_nums[:4]}",
                    )
                )
                continue

            results.append(
                InterpretedStory(
                    article=art,
                    headline_short=str(ai_json["headline_short"]).strip(),
                    what_happened=str(ai_json["what_happened"]).strip(),
                    simple_english=str(ai_json["simple_english"]).strip(),
                    why_it_matters_us=str(ai_json["why_it_matters_us"]).strip(),
                    affected_nasdaq_companies=str(ai_json["affected_nasdaq_companies"]).strip(),
                    nq_impact=str(ai_json["nq_impact"]).lower().strip(),
                    nq_direction_reason=str(ai_json["nq_direction_reason"]).strip(),
                    time_horizon_development=str(ai_json["time_horizon_development"]).strip(),
                    invalidation_triggers=str(ai_json["invalidation_triggers"]).strip(),
                    what_to_watch_next=str(ai_json["what_to_watch_next"]).strip(),
                    used_ai=True,
                )
            )
    finally:
        if ai_available:
            ollama.unload_model()

    return results, ai_available
