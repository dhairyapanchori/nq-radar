"""AI financial news interpreter with structured JSON validation and deterministic fallback."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from src.analysis.guardrails import verify_ai_story_against_source
from src.analysis.ollama_client import OllamaClient
from src.market.collector import MarketSnapshot
from src.news.collector import NewsArticle

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a concise, factual Nasdaq-100 (NQ) futures market analyst.
Read ONLY the provided article text and verified context.
STRICT RULES:
- NEVER invent prices, economic figures, consensus forecasts, earnings results, or timestamps.
- If a number is not in the provided text, do not state it.
- Do NOT force "bullish" or "bearish" when the Nasdaq-100 impact is unclear; use "mixed".
- Clearly distinguish confirmed facts from possible implications; avoid speculation.
- Avoid unsupported phrases like "institutional investors are rotating", "de-grossing", or "buyers are controlling the market".
- Higher interest rates, hawkish Fed, or hotter inflation are generally BEARISH for NQ; rate cuts, dovish Fed, or cooling inflation are generally BULLISH.
- Write short, complete sentences in simple everyday English. Do not ramble.

Return a valid JSON object with EXACTLY these keys:
- "headline_short": string (original 5-9 word headline, not truncated)
- "what_happened": string (1 concise sentence stating confirmed facts only)
- "simple_english": string (1-2 concise sentences explaining the development)
- "why_it_matters_us": string (1 short sentence on US economy/market impact)
- "affected_nasdaq_companies": string (relevant Nasdaq companies or sectors, or "Broad NQ")
- "nq_impact": string (must be exactly one of: "bullish", "bearish", "mixed")
- "nq_direction_reason": string (1 concise sentence explaining the direct NQ transmission mechanism)
- "time_horizon_development": string (1 short sentence on follow-through risk)
- "invalidation_triggers": string (1 short sentence on what invalidates this read)
- "what_to_watch_next": string (1 short sentence on what to monitor next)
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


def _first_sentence(text: str, max_len: int = 160) -> str:
    clean = " ".join((text or "").split())
    if not clean:
        return ""
    for sep in (". ", "! ", "? "):
        idx = clean.find(sep)
        if 25 <= idx <= max_len:
            return clean[: idx + 1]
    if len(clean) <= max_len:
        return clean if clean.endswith((".", "!", "?")) else f"{clean}."
    # Trim cleanly at word boundary (no mid-sentence ellipsis)
    cut = clean.rfind(" ", 0, max_len)
    return clean[: cut if cut > 20 else max_len].rstrip(",;:") + "."


def deterministic_fallback_story(article: NewsArticle, reason: str) -> InterpretedStory:
    """Compact deterministic interpretation when Ollama is unavailable or fails guardrails."""
    topics = set(article.matched_topics)
    blob = f"{article.title} {article.rss_summary}".lower()

    bullish_cues = sum(
        1 for w in ("rate cut", "cooling", "beats estimates", "dovish", "easing", "lower yields")
        if w in blob
    )
    bearish_cues = sum(
        1 for w in ("rate hike", "hotter inflation", "misses", "tariff", "export ban", "restriction", "hawkish", "yields rise")
        if w in blob
    )

    if bullish_cues > bearish_cues:
        impact = "bullish"
        reason_text = "Summary points to easing rate or earnings support for Nasdaq-100 stocks."
    elif bearish_cues > bullish_cues:
        impact = "bearish"
        reason_text = "Summary flags potential rate, policy, or trade headwinds for Nasdaq-100 stocks."
    else:
        impact = "mixed"
        reason_text = "Direct Nasdaq impact is mixed until confirmed by yields and follow-through."

    if "tech" in topics:
        affected = "Mega-cap tech & semis"
    elif "fed" in topics or "bonds" in topics or "inflation" in topics:
        affected = "Rate-sensitive Nasdaq-100 growth stocks"
    else:
        affected = "Broad Nasdaq-100"

    short_hl = _first_sentence(article.title, 72).rstrip(".")
    summary_clean = _first_sentence(article.rss_summary or article.title, 155)

    return InterpretedStory(
        article=article,
        headline_short=short_hl,
        what_happened=summary_clean,
        simple_english=summary_clean,
        why_it_matters_us="May affect US equity sentiment or rate expectations.",
        affected_nasdaq_companies=affected,
        nq_impact=impact,
        nq_direction_reason=reason_text,
        time_horizon_development="Follow-through depends on yields and official updates.",
        invalidation_triggers="A reversal in Treasury yields or contradicting official data.",
        what_to_watch_next="Watch QQQ/NQ alongside the US 10Y yield.",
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
            access_status = (
                "FULL ARTICLE TEXT"
                if art.full_text_accessible
                else "RSS SUMMARY ONLY (full page blocked/unavailable)"
            )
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
