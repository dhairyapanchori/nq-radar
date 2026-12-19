"""Unit and integration tests for NQ Radar V5 core engines and guardrails."""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from src.analysis.bias import compute_fundamental_bias
from src.analysis.guardrails import verify_ai_story_against_source
from src.analysis.interpreter import InterpretedStory, deterministic_fallback_story
from src.briefing.formatter import format_briefing_message
from src.calendar.economic import build_scenario_note, format_et_and_ist
from src.calendar.holidays import get_session_status
from src.market.collector import MarketSnapshot, QuoteSnapshot
from src.news.collector import NewsArticle
from src.utils.state import RadarStateStore

ET_TZ = ZoneInfo("America/New_York")


def _sample_article(title: str = "Fed holds rates steady as CPI cools to 2.4%", full_ok: bool = True) -> NewsArticle:
    return NewsArticle(
        article_id="abc123def456",
        title=title,
        url="https://www.federalreserve.gov/newsevents/pressreleases/monetary20260128a.htm",
        source_name="Federal Reserve Press Releases",
        category="fed",
        is_primary_source=True,
        published_utc=datetime.now(timezone.utc),
        rss_summary="Federal Reserve held rates steady while CPI cooled to 2.4%.",
        full_text="The Federal Reserve kept the policy rate unchanged. Headline CPI cooled to 2.4% year over year." if full_ok else "",
        full_text_accessible=full_ok,
        access_note="Full article text retrieved." if full_ok else "Blocked",
        relevance_score=8.5,
        matched_topics=["fed", "inflation"],
    )


def _sample_market() -> MarketSnapshot:
    snap = MarketSnapshot(collected_at_et="2026-06-15 07:00:00 ET")
    snap.core["nq_futures"] = QuoteSnapshot("NQ=F", "NQ Futures", 21500.0, 21400.0, 0.47, "2026-06-15 06:55 ET", available=True)
    snap.core["qqq"] = QuoteSnapshot("QQQ", "QQQ ETF", 520.0, 517.5, 0.48, "2026-06-15 06:55 ET", available=True)
    snap.core["us10y"] = QuoteSnapshot("^TNX", "US 10Y Yield (%)", 4.15, 4.22, -1.66, "2026-06-15 06:55 ET", available=True)
    snap.core["vix"] = QuoteSnapshot("^VIX", "VIX", 14.5, 15.1, -3.97, "2026-06-15 06:55 ET", available=True)
    snap.core["dxy"] = QuoteSnapshot("DX-Y.NYB", "DXY", 103.2, 103.7, -0.48, "2026-06-15 06:55 ET", available=True)
    snap.core["gold"] = QuoteSnapshot("GC=F", "Gold", None, None, None, None, available=False, error="Test unavailable")
    snap.core["oil"] = QuoteSnapshot("CL=F", "WTI Oil", 71.2, 71.0, 0.28, "2026-06-15 06:55 ET", available=True)
    snap.semis = QuoteSnapshot("SOXX", "Semis (SOXX)", 245.0, 242.0, 1.24, "2026-06-15 06:55 ET", available=True)
    snap.tech_leaders = [
        QuoteSnapshot("NVDA", "NVDA", 140.0, 137.0, 2.19, "2026-06-15 06:55 ET", available=True),
        QuoteSnapshot("MSFT", "MSFT", 450.0, 449.0, 0.22, "2026-06-15 06:55 ET", available=True),
    ]
    return snap


def test_cme_holiday_mlk_day_vs_christmas() -> None:
    # MLK Day 2026 (Jan 19): Cash closed, CME Globex NQ futures OPEN
    mlk = get_session_status(date(2026, 1, 19))
    assert mlk.holiday_name == "Martin Luther King Jr. Day"
    assert mlk.cash_open is False
    assert mlk.futures_open is True
    assert mlk.should_run_reports is True
    assert mlk.after_open_mode == "futures_session_review"

    # Christmas Day 2026 (Dec 25): Full CME closure
    xmas = get_session_status(date(2026, 12, 25))
    assert xmas.holiday_name == "Christmas Day"
    assert xmas.cash_open is False
    assert xmas.futures_open is False
    assert xmas.should_run_reports is False
    assert xmas.after_open_mode == "closed"


def test_guardrail_rejects_invented_numbers() -> None:
    source = "The Federal Reserve kept rates steady. CPI cooled to 2.4%."
    good_ai = {
        "headline_short": "Fed holds steady as CPI cools",
        "what_happened": "The Federal Reserve kept rates steady with CPI at 2.4%.",
        "simple_english": "Inflation cooled to 2.4%, easing pressure on the Fed.",
        "why_it_matters_us": "Lower inflation supports US equities.",
        "affected_nasdaq_companies": "Mega-cap tech and semiconductors",
        "nq_impact": "bullish",
        "nq_direction_reason": "Cooling inflation at 2.4% reduces rate-hike fears.",
        "time_horizon_development": "Supportive if yields continue easing.",
        "invalidation_triggers": "A rebound in core inflation or hawkish Fed speech.",
        "what_to_watch_next": "Watch US 10-year yields and QQQ.",
    }
    ok, bad = verify_ai_story_against_source(good_ai, source)
    assert ok is True
    assert bad == []

    hallucinated_ai = dict(good_ai)
    hallucinated_ai["what_happened"] = "The Fed cut rates by 75 bps and NQ jumped to 29,450."
    ok2, bad2 = verify_ai_story_against_source(hallucinated_ai, source)
    assert ok2 is False
    assert "75" in bad2 or "29450" in bad2


def test_duplicate_report_protection(tmp_path: Path) -> None:
    store = RadarStateStore(state_path=tmp_path / "state.json")
    assert store.was_report_sent("2026-06-15", "morning_briefing") is False
    store.mark_report_sent("2026-06-15", "morning_briefing", message_id=999)
    assert store.was_report_sent("2026-06-15", "morning_briefing") is True
    assert store.was_report_sent("2026-06-15", "premarket_update") is False


def test_fundamental_bias_bullish_conditions() -> None:
    market = _sample_market()
    story = deterministic_fallback_story(_sample_article(), "test")
    story = InterpretedStory(
        **{**story.__dict__, "nq_impact": "bullish"}
    )
    bias = compute_fundamental_bias(market, [story])
    assert bias.today_bias == "Bullish"
    assert bias.today_confidence in ("Medium", "High")
    assert len(bias.strongest_bullish) >= 1
    assert len(bias.strongest_bearish) >= 1


def test_briefing_formatter_single_message_and_holiday_mode() -> None:
    market = _sample_market()
    story = deterministic_fallback_story(_sample_article(full_ok=False), "test")
    bias = compute_fundamental_bias(market, [story])
    mlk_session = get_session_status(date(2026, 1, 19))
    now_et = datetime(2026, 1, 19, 10, 30, tzinfo=ET_TZ)

    msg = format_briefing_message(
        report_type="after_open_reaction",
        now_et=now_et,
        session=mlk_session,
        market=market,
        stories=[story],
        bias=bias,
        events=[],
        ai_available=False,
        max_chars=3500,
    )
    assert len(msg) <= 3500
    assert "FUTURES HOLIDAY REVIEW" in msg
    assert "no 9:30 AM cash opening bell occurred" in msg
    assert "N/A (unavailable)" in msg  # Gold was unavailable, never 0


def test_et_and_ist_conversion_and_scenarios() -> None:
    dt_et = datetime(2026, 6, 15, 8, 30, tzinfo=ET_TZ)
    et_s, ist_s = format_et_and_ist(dt_et)
    assert "ET" in et_s
    assert "IST" in ist_s
    note = build_scenario_note("US Core CPI m/m")
    assert "Higher:" in note and "Lower:" in note
