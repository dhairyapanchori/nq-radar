"""Multi-factor fundamental bias engine for NQ (Today's session + Next 1-3 sessions)."""

from __future__ import annotations

from dataclasses import dataclass

from src.analysis.interpreter import InterpretedStory
from src.market.collector import MarketSnapshot


@dataclass
class FundamentalBiasReport:
    """Dual-horizon fundamental bias assessment."""

    today_bias: str  # "Bullish" | "Bearish" | "Neutral / Mixed"
    today_confidence: str  # "Low" | "Medium" | "High"
    short_term_bias: str  # "Bullish" | "Bearish" | "Neutral / Mixed"
    short_term_confidence: str  # "Low" | "Medium" | "High"
    strongest_bullish: list[str]
    strongest_bearish: list[str]
    what_could_change_bias: str
    opposing_evidence: str
    note_price_vs_fundamental: str = (
        "Fundamental bias reflects macro, rate, and earnings drivers — not intraday price-action timing."
    )


def _score_to_label(score: float) -> str:
    if score >= 1.5:
        return "Bullish"
    if score <= -1.5:
        return "Bearish"
    return "Neutral / Mixed"


def _confidence_label(abs_score: float, data_points: int) -> str:
    if data_points < 2:
        return "Low"
    if abs_score >= 3.5 and data_points >= 4:
        return "High"
    if abs_score >= 1.8:
        return "Medium"
    return "Low"


def compute_fundamental_bias(
    market: MarketSnapshot,
    stories: list[InterpretedStory],
) -> FundamentalBiasReport:
    """
    Evaluate fundamental bias using yields, VIX, DXY, semis/mega-caps, global sentiment,
    and weighted primary/macro story interpretations (not simple headline counting).
    """
    today_score = 0.0
    short_term_score = 0.0
    data_points = 0
    bullish_factors: list[str] = []
    bearish_factors: list[str] = []

    # 1. US 10-Year Yield (^TNX) — critical discount-rate driver for NQ (report in basis points)
    us10y = market.core.get("us10y")
    if us10y and us10y.available and us10y.change_pct is not None:
        data_points += 1
        bps = round(us10y.change_abs * 100) if us10y.change_abs is not None else None
        move_str = f"{bps:+d} bps" if bps is not None else f"{us10y.change_pct:+.2f}% rel."
        is_easing = (bps is not None and bps <= -4) or (bps is None and us10y.change_pct <= -1.0)
        is_climbing = (bps is not None and bps >= 4) or (bps is None and us10y.change_pct >= 1.0)
        if is_easing:
            today_score += 1.4
            short_term_score += 1.2
            bullish_factors.append(f"US 10Y yield easing ({move_str} to {us10y.price:.2f}%), relieving tech valuation pressure.")
        elif is_climbing:
            today_score -= 1.4
            short_term_score -= 1.2
            bearish_factors.append(f"US 10Y yield climbing ({move_str} to {us10y.price:.2f}%), tightening financial conditions for growth stocks.")

    # 2. VIX Volatility
    vix = market.core.get("vix")
    if vix and vix.available and vix.price is not None:
        data_points += 1
        if vix.price >= 22.0 or (vix.change_pct is not None and vix.change_pct >= 6.0):
            today_score -= 1.0
            bearish_factors.append(f"Elevated/rising VIX ({vix.price}), signaling hedging demand and risk aversion.")
        elif vix.price <= 15.5 and (vix.change_pct is None or vix.change_pct <= 0):
            today_score += 0.8
            bullish_factors.append(f"Calm volatility regime (VIX at {vix.price}), supportive of risk-on positioning.")

    # 3. DXY Dollar Index
    dxy = market.core.get("dxy")
    if dxy and dxy.available and dxy.change_pct is not None:
        data_points += 1
        if dxy.change_pct >= 0.4:
            today_score -= 0.7
            bearish_factors.append(f"Stronger US Dollar (DXY {dxy.change_pct:+.2f}%), a headwind for multinational tech earnings.")
        elif dxy.change_pct <= -0.4:
            today_score += 0.7
            bullish_factors.append(f"Softer US Dollar (DXY {dxy.change_pct:+.2f}%), supportive for global tech liquidity.")

    # 4. Semiconductor & Mega-Cap Leadership
    if market.semis and market.semis.available and market.semis.change_pct is not None:
        data_points += 1
        if market.semis.change_pct >= 0.8:
            today_score += 1.2
            short_term_score += 1.0
            bullish_factors.append(f"Semiconductor strength ({market.semis.symbol} {market.semis.change_pct:+.2f}%) leading Nasdaq breadth.")
        elif market.semis.change_pct <= -0.8:
            today_score -= 1.2
            short_term_score -= 1.0
            bearish_factors.append(f"Semiconductor weakness ({market.semis.symbol} {market.semis.change_pct:+.2f}%) dragging NQ leadership.")

    # 5. Weighted macro & tech story analysis (primary sources & macro/fed carry higher weight)
    for st in stories:
        weight = 1.1 if st.article.is_primary_source else 0.75
        if st.article.category in ("fed", "macro", "bonds"):
            weight += 0.4
        if st.nq_impact == "bullish":
            today_score += weight * 0.7
            short_term_score += weight * 0.9
            bullish_factors.append(f"{st.headline_short}: {st.nq_direction_reason}")
        elif st.nq_impact == "bearish":
            today_score -= weight * 0.7
            short_term_score -= weight * 0.9
            bearish_factors.append(f"{st.headline_short}: {st.nq_direction_reason}")

    if not bullish_factors:
        bullish_factors.append("No strong fundamental bullish catalyst identified in current verified feeds.")
    if not bearish_factors:
        bearish_factors.append("No dominant fundamental bearish catalyst identified in current verified feeds.")

    today_bias = _score_to_label(today_score)
    short_bias = _score_to_label(short_term_score)

    return FundamentalBiasReport(
        today_bias=today_bias,
        today_confidence=_confidence_label(abs(today_score), data_points + len(stories)),
        short_term_bias=short_bias,
        short_term_confidence=_confidence_label(abs(short_term_score), data_points + len(stories)),
        strongest_bullish=bullish_factors[:3],
        strongest_bearish=bearish_factors[:3],
        what_could_change_bias=(
            "A sharp move in US 10-year yields, unexpected Fed commentary, or a reversal in semiconductor leaders."
        ),
        opposing_evidence=(
            bearish_factors[0] if today_bias == "Bullish" else bullish_factors[0]
        ),
    )
