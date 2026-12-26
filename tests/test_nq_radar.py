"""Unit and integration tests for NQ Radar V6 core engines, formatting, and guardrails."""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from src.analysis.bias import compute_fundamental_bias
from src.analysis.guardrails import verify_ai_story_against_source
from src.analysis.interpreter import InterpretedStory, deterministic_fallback_story
from src.briefing.formatter import format_briefing_message
from src.calendar.economic import (
    EconomicEvent,
    build_scenario_note,
    format_et_and_ist,
    split_events_by_time,
)
from src.calendar.holidays import get_session_status
from src.market.collector import MarketSnapshot, QuoteSnapshot, check_nq_qqq_discrepancy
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
    snap.core["nq_futures"] = QuoteSnapshot("NQ=F", "NQ Futures", 21500.0, 21400.0, 0.47, "2026-06-15 06:55 ET", change_abs=100.0, available=True)
    snap.core["qqq"] = QuoteSnapshot("QQQ", "QQQ ETF", 520.0, 517.5, 0.48, "2026-06-15 06:55 ET", change_abs=2.5, available=True)
    snap.core["us10y"] = QuoteSnapshot("^TNX", "US 10Y Yield (%)", 4.15, 4.22, -1.66, "2026-06-15 06:55 ET", change_abs=-0.07, available=True)
    snap.core["vix"] = QuoteSnapshot("^VIX", "VIX", 14.5, 15.1, -3.97, "2026-06-15 06:55 ET", change_abs=-0.60, available=True)
    snap.core["dxy"] = QuoteSnapshot("DX-Y.NYB", "DXY", 103.2, 103.7, -0.48, "2026-06-15 06:55 ET", change_abs=-0.50, available=True)
    snap.core["gold"] = QuoteSnapshot("GC=F", "Gold", None, None, None, None, available=False, error="Test unavailable")
    snap.core["oil"] = QuoteSnapshot("CL=F", "WTI Oil", 71.2, 71.0, 0.28, "2026-06-15 06:55 ET", change_abs=0.20, available=True)
    snap.semis = QuoteSnapshot("SOXX", "Semis (SOXX)", 245.0, 242.0, 1.24, "2026-06-15 06:55 ET", change_abs=3.0, available=True)
    snap.tech_leaders = [
        QuoteSnapshot("NVDA", "NVDA", 140.0, 137.0, 2.19, "2026-06-15 06:55 ET", available=True),
        QuoteSnapshot("MSFT", "MSFT", 450.0, 449.0, 0.22, "2026-06-15 06:55 ET", available=True),
        QuoteSnapshot("GOOGL", "GOOGL", 180.0, 184.2, -2.28, "2026-06-15 06:55 ET", available=True),
    ]
    return snap


def test_cme_holiday_mlk_day_vs_christmas() -> None:
    mlk = get_session_status(date(2026, 1, 19))
    assert mlk.holiday_name == "Martin Luther King Jr. Day"
    assert mlk.cash_open is False
    assert mlk.futures_open is True
    assert mlk.should_run_reports is True
    assert mlk.after_open_mode == "futures_session_review"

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
    story = InterpretedStory(**{**story.__dict__, "nq_impact": "bullish"})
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
    assert "[Briefing trimmed" not in msg
    assert "FUTURES HOLIDAY REVIEW" in msg
    assert "no 9:30 AM cash opening bell occurred" in msg
    assert "N/A (unavailable)" in msg or "FINAL BIAS SUMMARY" in msg


def test_past_events_excluded_from_upcoming_catalysts() -> None:
    now_et = datetime(2026, 12, 23, 10, 30, tzinfo=ET_TZ)
    ev_past = EconomicEvent(
        title="Core PCE m/m",
        event_dt_et=datetime(2026, 12, 23, 8, 30, tzinfo=ET_TZ),
        importance="High",
        forecast="0.2%",
        previous="0.3%",
        actual="0.2%",
        source="Test",
        scenario_note=build_scenario_note("Core PCE"),
    )
    ev_future = EconomicEvent(
        title="Consumer Confidence",
        event_dt_et=datetime(2026, 12, 23, 14, 0, tzinfo=ET_TZ),
        importance="Medium",
        forecast="105.0",
        previous="104.0",
        source="Test",
        scenario_note=build_scenario_note("Consumer Confidence"),
    )
    upcoming, released = split_events_by_time([ev_past, ev_future], ref_et=now_et)
    assert [e.title for e in upcoming] == ["Consumer Confidence"]
    assert [e.title for e in released] == ["Core PCE m/m"]

    msg = format_briefing_message(
        report_type="after_open_reaction",
        now_et=now_et,
        session=get_session_status(date(2026, 12, 23)),
        market=_sample_market(),
        stories=[deterministic_fallback_story(_sample_article(), "test")],
        bias=compute_fundamental_bias(_sample_market(), []),
        events=upcoming,
        recent_events=released,
        ai_available=True,
    )
    assert "Next Catalyst: Consumer Confidence" in msg
    assert "Earlier Release: Core PCE m/m — 0.2%" in msg
    assert "Next Catalyst: Core PCE" not in msg


def test_nq_qqq_discrepancy_detection() -> None:
    nq = QuoteSnapshot("NQ=F", "NQ Futures", 26100.0, 26000.0, 0.38, "2026-12-23 10:15 ET", available=True)
    qqq_bad = QuoteSnapshot("QQQ", "QQQ ETF", 510.0, 518.0, -1.54, "2026-12-23 09:45 ET", available=True)
    warn = check_nq_qqq_discrepancy(nq, qqq_bad)
    assert warn is not None
    assert "diverge" in warn

    qqq_ok = QuoteSnapshot("QQQ", "QQQ ETF", 520.0, 518.0, 0.39, "2026-12-23 10:15 ET", available=True)
    assert check_nq_qqq_discrepancy(nq, qqq_ok) is None


def test_all_three_compact_v6_formats() -> None:
    market = _sample_market()
    market.first_hour_nq_points = 44.8
    market.first_hour_nq_change_pct = 0.21
    market.first_hour_open_price = 21455.2
    market.first_hour_latest_price = 21500.0
    market.first_hour_data_fresh = True
    stories = [deterministic_fallback_story(_sample_article(), "test")]
    bias = compute_fundamental_bias(market, stories)
    session = get_session_status(date(2026, 12, 21))
    now_et = datetime(2026, 12, 21, 10, 30, tzinfo=ET_TZ)

    m1 = format_briefing_message("morning_briefing", now_et.replace(hour=7, minute=0), session, market, stories, bias, [], True)
    m2 = format_briefing_message("premarket_update", now_et.replace(hour=9, minute=0), session, market, stories, bias, [], True)
    m3 = format_briefing_message("after_open_reaction", now_et, session, market, stories, bias, [], True)

    for m in (m1, m2, m3):
        assert len(m) <= 3500
        assert "[Briefing trimmed" not in m
        assert "🏁 FINAL BIAS SUMMARY" in m
    assert "THE BIG MORNING BRIEFING" in m1
    assert "FINAL PRE-MARKET UPDATE" in m2
    assert "AFTER-OPEN MARKET REACTION" in m3
    assert "+44.8 pts" in m3


def test_et_and_ist_conversion_and_scenarios() -> None:
    dt_et = datetime(2026, 6, 15, 8, 30, tzinfo=ET_TZ)
    et_s, ist_s = format_et_and_ist(dt_et)
    assert "ET" in et_s
    assert "IST" in ist_s
    note = build_scenario_note("US Core CPI m/m")
    assert "Higher:" in note and "Lower:" in note


def test_7am_report_excludes_future_1015am_market_data() -> None:
    market = MarketSnapshot(collected_at_et="2026-12-28 10:15:00 ET")
    market.core["nq_futures"] = QuoteSnapshot(
        "NQ=F", "NQ Futures", 26086.0, 26015.0, 0.27, "2026-12-28 10:15 ET", change_abs=71.0, available=True
    )
    market.core["us10y"] = QuoteSnapshot(
        "^TNX", "US 10Y Yield (%)", 4.52, 4.58, -1.31, "2026-12-28 10:15 ET", change_abs=-0.06, available=True
    )
    now_7am = datetime(2026, 12, 28, 7, 0, tzinfo=ET_TZ)
    session = get_session_status(now_7am.date())
    bias = compute_fundamental_bias(MarketSnapshot(collected_at_et="2026-12-28 07:00:00 ET"), [])
    msg = format_briefing_message("morning_briefing", now_7am, session, market, [], bias, [], True)
    assert "26,086.00" not in msg
    assert "10:15 ET" not in msg
    assert "N/A (unavailable)" in msg


def test_9am_report_excludes_post_9am_articles() -> None:
    art_late = NewsArticle(
        article_id="late1",
        title="Breaking 9:45 AM headline",
        url="https://www.cnbc.com/2026/12/28/late-headline.html",
        source_name="CNBC Top News",
        category="tech",
        is_primary_source=False,
        published_utc=datetime(2026, 12, 28, 9, 45, tzinfo=ET_TZ).astimezone(timezone.utc),
        rss_summary="Late article published after 9 AM ET.",
        full_text="Late article body.",
        full_text_accessible=True,
        access_note="ok",
        relevance_score=8.0,
        matched_topics=["tech"],
    )
    story_late = deterministic_fallback_story(art_late, "test")
    now_9am = datetime(2026, 12, 28, 9, 0, tzinfo=ET_TZ)
    session = get_session_status(now_9am.date())
    bias = compute_fundamental_bias(_sample_market(), [])
    msg = format_briefing_message("premarket_update", now_9am, session, _sample_market(), [story_late], bias, [], True)
    assert "Breaking 9:45 AM headline" not in msg


def test_1030am_partial_first_hour_disclosure() -> None:
    market = _sample_market()
    market.first_hour_nq_points = 44.8
    market.first_hour_nq_change_pct = 0.21
    market.first_hour_open_price = 21455.2
    market.first_hour_latest_price = 21500.0
    market.first_hour_latest_time_et = "10:15 AM ET"
    market.first_hour_data_fresh = True
    now_1030 = datetime(2026, 6, 15, 10, 30, tzinfo=ET_TZ)
    session = get_session_status(now_1030.date())
    bias = compute_fundamental_bias(market, [])
    msg = format_briefing_message("after_open_reaction", now_1030, session, market, [], bias, [], True)
    assert "data available through 10:15 AM ET" in msg
    assert "not a full 60-min read" in msg
    assert "4.15% (-7 bps" in msg


def test_article_specific_url_and_yield_bps_formatting() -> None:
    from src.news.collector import is_article_specific_url

    assert is_article_specific_url("https://www.cnbc.com/bonds") is False
    assert is_article_specific_url("https://www.cnbc.com/tech/") is False
    assert is_article_specific_url("https://news.google.com/rss/articles/xyz") is False
    assert is_article_specific_url("https://www.federalreserve.gov/newsevents/pressreleases/monetary20260128a.htm") is True

    market = MarketSnapshot(collected_at_et="2026-12-28 07:00:00 ET")
    market.core["us10y"] = QuoteSnapshot(
        "^TNX", "US 10Y Yield (%)", 4.52, 4.58, -1.31, "2026-12-28 06:55 ET", change_abs=-0.06, available=True
    )
    bias = compute_fundamental_bias(market, [])
    assert "-6 bps" in bias.strongest_bullish[0]
