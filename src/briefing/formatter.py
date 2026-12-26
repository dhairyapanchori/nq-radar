"""Compact, single-message Telegram briefing formatter (NQ Radar V6).

Restores the crisp December 11 style across all three daily reports:
- 7:00 AM ET: THE BIG MORNING BRIEFING (~250-350 words)
- 9:00 AM ET: FINAL PRE-MARKET UPDATE (~160-220 words)
- 10:30 AM ET: AFTER-OPEN MARKET REACTION (~170-230 words)

No mid-sentence ellipsis truncation and no generic trimming notice.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from src.analysis.bias import FundamentalBiasReport
from src.analysis.interpreter import InterpretedStory
from src.calendar.economic import EconomicEvent, format_short_time_et_ist
from src.calendar.holidays import SessionStatus
from src.market.collector import MarketSnapshot, QuoteSnapshot, sanitize_market_for_cutoff
from src.news.collector import is_article_specific_url

ET_TZ = ZoneInfo("America/New_York")
IST_TZ = ZoneInfo("Asia/Kolkata")

BIAS_EMOJI = {
    "Bullish": "🟢",
    "Bearish": "🔴",
    "Neutral / Mixed": "🟡",
}

IMPACT_BADGE = {
    "bullish": "🟢 BULLISH",
    "bearish": "🔴 BEARISH",
    "mixed": "🟡 MIXED",
}


def _bias_tag(label: str) -> str:
    emoji = BIAS_EMOJI.get(label, "🟡")
    return f"{emoji} {label.upper()}"


def _short_source_link(story: InterpretedStory) -> str:
    url = (story.article.url or "").strip()
    if is_article_specific_url(url):
        host = urlparse(url).netloc.replace("www.", "")
        return f"{host} ({url})" if host else url
    return f"{story.article.source_name} (direct article URL unavailable)"


def _fmt_yield_bps(q: QuoteSnapshot | None) -> str:
    """Format Treasury yield movement clearly in basis points (1 bp = 0.01%)."""
    if q is None or not q.available or q.price is None:
        return "N/A (unavailable)"
    if q.change_abs is not None:
        bps = round(q.change_abs * 100)
        rel = f", {q.change_pct:+.2f}% rel." if q.change_pct is not None else ""
        return f"{q.price:,.2f}% ({bps:+d} bps{rel})"
    if q.change_pct is not None:
        return f"{q.price:,.2f}% ({q.change_pct:+.2f}% rel.)"
    return f"{q.price:,.2f}%"


def _fmt_price(q: QuoteSnapshot | None, decimals: int = 2, suffix: str = "") -> str:
    if q is None or not q.available or q.price is None:
        return "N/A (unavailable)"
    return f"{q.price:,.{decimals}f}{suffix}"


def _fmt_quote_pct(q: QuoteSnapshot | None, decimals: int = 2, show_time: bool = False) -> str:
    if q is None or not q.available or q.price is None:
        return "N/A (unavailable)"
    pct = f" ({q.change_pct:+.2f}%)" if q.change_pct is not None else ""
    t_str = f" [{q.quote_time_et}]" if (show_time and q.quote_time_et) else ""
    return f"{q.price:,.{decimals}f}{pct}{t_str}"


def _fmt_quote_pts(q: QuoteSnapshot | None, suffix: str = "", unit: str = "") -> str:
    if q is None or not q.available or q.price is None:
        return "N/A (unavailable)"
    if q.change_abs is not None:
        unit_s = f" {unit}" if unit else ""
        return f"{q.price:,.2f}{suffix} ({q.change_abs:+.2f}{unit_s})"
    if q.change_pct is not None:
        return f"{q.price:,.2f}{suffix} ({q.change_pct:+.2f}%)"
    return f"{q.price:,.2f}{suffix}"


def _complete_sentence(text: str, max_len: int = 180) -> str:
    """Keep text as clean, complete sentence(s) — never cut a word or sentence in half."""
    clean = " ".join((text or "").split())
    if not clean:
        return ""
    if len(clean) <= max_len:
        return clean if clean.endswith((".", "!", "?")) else f"{clean}."
    # Prefer sentence boundary inside max_len
    best = -1
    for sep in (". ", "! ", "? "):
        pos = clean.rfind(sep, 0, max_len)
        if pos > best:
            best = pos
    if best >= 25:
        return clean[: best + 1]
    return clean if clean.endswith((".", "!", "?")) else f"{clean}."


def _compact_sections(sections: list[tuple[str, list[str]]], max_chars: int = 3500) -> str:
    """
    Assemble sections and drop lowest-priority trailing lines inside middle sections
    only if needed to stay under max_chars. Never cuts a sentence or appends a trim notice.
    """
    def render(secs: list[tuple[str, list[str]]]) -> str:
        blocks: list[str] = []
        for _tag, lines in secs:
            if lines:
                blocks.append("\n".join(lines))
        return "\n\n".join(blocks)

    text = render(sections)
    if len(text) <= max_chars:
        return text

    # Drop optional lines from lowest-priority sections first (never drop header or final bias)
    removable_order = ["calendar", "stories", "cross_asset"]
    mutable = [(tag, list(lines)) for tag, lines in sections]
    for target_tag in removable_order:
        for i, (tag, lines) in enumerate(mutable):
            if tag != target_tag:
                continue
            while len(lines) > 2 and len(render(mutable)) > max_chars:
                lines.pop()
            mutable[i] = (tag, lines)
            if len(render(mutable)) <= max_chars:
                return render(mutable)

    return render(mutable)


def _format_header(report_title: str, now_et: datetime, subtitle: str = "", holiday_note: str | None = None, ai_available: bool = True) -> list[str]:
    now_ist = now_et.astimezone(IST_TZ)
    time_line = f"{now_et.strftime('%a, %b %d, %Y')} | {now_et.strftime('%I:%M %p ET').lstrip('0')} ({now_ist.strftime('%I:%M %p IST').lstrip('0')})"
    if subtitle:
        time_line = f"{time_line} — {subtitle}"
    lines = [
        f"🌎 NQ RADAR — {report_title}",
        time_line,
    ]
    if holiday_note:
        lines.append(f"📅 {holiday_note}")
    if not ai_available:
        lines.append("⚙️ Mode: Deterministic Python fallback (local AI offline)")
    return lines


def _format_final_bias(bias: FundamentalBiasReport) -> list[str]:
    bull = _complete_sentence(bias.strongest_bullish[0], 150)
    bear = _complete_sentence(bias.strongest_bearish[0], 150)
    chg = _complete_sentence(bias.what_could_change_bias, 140)
    return [
        "🏁 FINAL BIAS SUMMARY",
        f"• TODAY'S FUNDAMENTAL BIAS: {_bias_tag(bias.today_bias)} ({bias.today_confidence} Confidence).",
        f"• SHORT-TERM FUNDAMENTAL BIAS (Next 1–3 Days): {_bias_tag(bias.short_term_bias)} ({bias.short_term_confidence} Confidence).",
        f"• STRONGEST BULLISH FACTOR: {bull}",
        f"• STRONGEST BEARISH FACTOR: {bear}",
        f"• WHAT COULD CHANGE THE BIAS: {chg}",
    ]


def _format_story_bullet(st: InterpretedStory, include_link: bool = True) -> str:
    badge = IMPACT_BADGE.get(st.nq_impact.lower(), "🟡 MIXED")
    fact = _complete_sentence(st.what_happened or st.simple_english, 150)
    nq_read = _complete_sentence(st.nq_direction_reason, 120)
    access_tag = "" if st.article.full_text_accessible else " [RSS summary only]"
    line = f"• {st.headline_short} ({badge}){access_tag}: {fact} NQ relevance: {nq_read}"
    if include_link and st.article.url:
        line += f"\n  Source: {_short_source_link(st)}"
    return line


def _format_tech_movers(market: MarketSnapshot, max_each: int = 3) -> list[str]:
    avail = [q for q in market.tech_leaders if q.available and q.change_pct is not None]
    if not avail:
        return ["• Tech Leaders/Laggards: N/A (unavailable)."]
    ranked = sorted(avail, key=lambda q: q.change_pct or 0.0, reverse=True)
    leaders = [q for q in ranked if (q.change_pct or 0.0) >= 0][:max_each]
    laggards = [q for q in reversed(ranked) if (q.change_pct or 0.0) < 0][:max_each]
    lines: list[str] = []
    if laggards:
        lag_str = ", ".join(f"{q.symbol} ({q.change_pct:+.2f}%)" for q in laggards)
        lines.append(f"• Laggards: {lag_str}.")
    if leaders:
        lead_str = ", ".join(f"{q.symbol} ({q.change_pct:+.2f}%)" for q in leaders)
        lines.append(f"• Resilient / Leaders: {lead_str}.")
    if not lines:
        lines.append("• Tech Leaders: Flat across tracked Nasdaq-100 names.")
    return lines


def _format_calendar_lines(
    heading: str,
    upcoming: list[EconomicEvent],
    recent_released: list[EconomicEvent] | None = None,
    include_scenarios: bool = True,
    max_events: int = 3,
) -> list[str]:
    lines = [heading]
    if recent_released:
        for ev in recent_released[:2]:
            act = ev.actual if ev.actual else "actual unavailable"
            fc = f", fcst {ev.forecast}" if ev.forecast else ""
            lines.append(f"• Already released: {ev.title} — {act}{fc}.")
    if not upcoming:
        lines.append("• No high/medium-impact USD releases remaining in this window.")
        return lines
    for ev in upcoming[:max_events]:
        t_str = format_short_time_et_ist(ev.event_dt_et)
        fc = ev.forecast if ev.forecast else "N/A"
        pv = ev.previous if ev.previous else "N/A"
        line = f"• {ev.title} — {t_str} (Fcst: {fc}, Prev: {pv})."
        if include_scenarios:
            line += f" {ev.scenario_note}"
        lines.append(line)
    return lines


def format_briefing_message(
    report_type: str,
    now_et: datetime,
    session: SessionStatus,
    market: MarketSnapshot,
    stories: list[InterpretedStory],
    bias: FundamentalBiasReport,
    events: list[EconomicEvent],
    ai_available: bool,
    previous_summary: dict[str, Any] | None = None,
    recent_events: list[EconomicEvent] | None = None,
    max_chars: int = 3500,
) -> str:
    """Build one compact, complete Telegram briefing matching the December 11 style."""
    # Always enforce strict timezone-aware filtering for market data, stories, and events
    now_ref = now_et.astimezone(ET_TZ) if now_et.tzinfo else now_et.replace(tzinfo=ET_TZ)
    market = sanitize_market_for_cutoff(market, now_ref)
    stories = [
        st for st in stories
        if st.article.published_utc.astimezone(ET_TZ) <= now_ref
    ]
    upcoming_events = [
        ev for ev in events
        if (ev.event_dt_et.astimezone(ET_TZ) if ev.event_dt_et.tzinfo else ev.event_dt_et.replace(tzinfo=ET_TZ)) > now_ref
    ]
    released_today = list(recent_events or [])
    for ev in events:
        ev_dt = ev.event_dt_et.astimezone(ET_TZ) if ev.event_dt_et.tzinfo else ev.event_dt_et.replace(tzinfo=ET_TZ)
        if ev_dt.date() == now_ref.date() and ev_dt <= now_ref and ev not in released_today:
            released_today.append(ev)

    holiday_note = (
        f"Holiday ({session.holiday_name}): {session.futures_modified_hours}"
        if session.holiday_name
        else None
    )

    nq = market.core.get("nq_futures")
    qqq = market.core.get("qqq")
    us10y = market.core.get("us10y")
    dxy = market.core.get("dxy")
    vix = market.core.get("vix")
    gold = market.core.get("gold")
    oil = market.core.get("oil")

    seen_prev_ids = set((previous_summary or {}).get("story_ids", []))
    fresh_stories = [s for s in stories if s.article.article_id not in seen_prev_ids]

    if report_type == "after_open_reaction":
        title = (
            "FUTURES HOLIDAY REVIEW"
            if session.after_open_mode == "futures_session_review"
            else "AFTER-OPEN MARKET REACTION"
        )
        subtitle = (
            "Holiday Futures Review"
            if session.after_open_mode == "futures_session_review"
            else "First Hour Review"
        )
        sec1 = ["📊 1. INITIAL BIAS VS ACTUAL FIRST-HOUR BEHAVIOUR"]
        if session.after_open_mode == "futures_session_review":
            sec1.append("• Holiday Session: US cash equities are closed today; no 9:30 AM cash opening bell occurred.")
            sec1.append(f"• Latest NQ Futures: {_fmt_quote_pct(nq, show_time=True)} (delayed free feed).")
        elif market.first_hour_nq_change_pct is not None and market.first_hour_nq_points is not None:
            pts = f"{market.first_hour_nq_points:+.1f} pts"
            open_s = f"{market.first_hour_open_price:,.2f}" if market.first_hour_open_price is not None else "N/A"
            last_s = f"{market.first_hour_latest_price:,.2f}" if market.first_hour_latest_price is not None else "N/A"
            day_pct_s = f" ({nq.change_pct:+.2f}% on the day)" if (nq and nq.change_pct is not None) else ""
            if market.first_hour_latest_time_et:
                through_s = f" (data available through {market.first_hour_latest_time_et}; not a full 60-min read)" if not market.first_hour_latest_time_et.startswith("10:30") else ""
                range_s = f"09:30 ET open ({open_s}) to {market.first_hour_latest_time_et} ({last_s})"
            else:
                through_s = "" if market.first_hour_data_fresh else " [delayed feed]"
                range_s = f"09:30 ET open ({open_s}) to {last_s}"
            sec1.append(
                f"• First-Hour Movement{through_s}: NQ moved {pts} ({market.first_hour_nq_change_pct:+.2f}%) from {range_s}{day_pct_s}."
            )
            morning_bias = (previous_summary or {}).get("today_bias", bias.today_bias)
            align = (
                "aligns with"
                if (
                    (morning_bias == "Bullish" and market.first_hour_nq_points > 0)
                    or (morning_bias == "Bearish" and market.first_hour_nq_points < 0)
                    or (morning_bias == "Neutral / Mixed" and abs(market.first_hour_nq_change_pct) < 0.5)
                )
                else "diverges from"
            )
            sec1.append(f"• Confirmation: First-hour price action {align} the morning's {_bias_tag(morning_bias)} fundamental bias.")
        else:
            sec1.append(f"• First-Hour Movement: {market.first_hour_note}")
            sec1.append(f"• Latest NQ Snapshot: {_fmt_quote_pct(nq, show_time=True)} (delayed free feed).")
        if market.discrepancy_warning:
            sec1.append(f"• {market.discrepancy_warning}")

        sec2 = ["🏆 2. SECTOR & TECH LEADERS / LAGGARDS"] + _format_tech_movers(market, max_each=3)
        if market.semis and market.semis.available:
            sec2.append(f"• Semis ({market.semis.symbol}): {_fmt_quote_pct(market.semis)}.")

        sec3 = [
            "🌍 3. YIELDS, DOLLAR & VIX BEHAVIOUR",
            f"• 10-Year Bond Yield: {_fmt_yield_bps(us10y)}.",
            f"• Market Fear Index (VIX): {_fmt_quote_pts(vix)}.",
            f"• US Dollar Index (DXY): {_fmt_quote_pct(dxy)}.",
        ]

        sec4 = ["🎯 4. OUTLOOK & UPCOMING CATALYSTS FOR TODAY"]
        sec4.append(
            f"• Session Outlook: Watch whether price action stays aligned with {_bias_tag(bias.today_bias)} fundamentals and 10Y yields."
        )
        if released_today:
            ev = released_today[-1]
            act = ev.actual if ev.actual else "actual unavailable"
            sec4.append(f"• Earlier Release: {ev.title} — {act}.")
        if upcoming_events:
            ev = upcoming_events[0]
            sec4.append(f"• Next Catalyst: {ev.title} at {format_short_time_et_ist(ev.event_dt_et)}.")
        else:
            sec4.append("• Upcoming Catalysts: No major USD releases left on today's schedule.")

        sections = [
            ("header", _format_header(title, now_ref, subtitle=subtitle, holiday_note=holiday_note, ai_available=ai_available)),
            ("sec1", sec1),
            ("sec2", sec2),
            ("cross_asset", sec3),
            ("calendar", sec4),
            ("final", _format_final_bias(bias)),
        ]
        return _compact_sections(sections, max_chars=max_chars)

    if report_type == "premarket_update":
        sec1 = ["📊 1. WHAT CHANGED SINCE THE MORNING REPORT"]
        prev_bias = (previous_summary or {}).get("today_bias")
        if prev_bias and prev_bias != bias.today_bias:
            sec1.append(f"• Bias update: {prev_bias} → {bias.today_bias} ({bias.today_confidence} confidence).")
        elif prev_bias:
            sec1.append(f"• Bias unchanged vs morning report ({_bias_tag(bias.today_bias)}).")
        if fresh_stories:
            for st in fresh_stories[:2]:
                sec1.append(_format_story_bullet(st, include_link=True))
        else:
            sec1.append("• No major new Nasdaq-relevant headlines since the morning briefing.")

        sec2 = [
            "📈 2. PRE-MARKET MARKET CONDITIONS",
            f"• NQ Futures: {_fmt_quote_pct(nq, show_time=True)} | QQQ: {_fmt_quote_pct(qqq)}.",
            f"• 10Y Yield: {_fmt_yield_bps(us10y)} | VIX: {_fmt_quote_pts(vix)} | DXY: {_fmt_quote_pct(dxy)}.",
        ]
        if market.semis and market.semis.available:
            sec2.append(f"• Semis ({market.semis.symbol}): {_fmt_quote_pct(market.semis)}.")
        sec2.extend(_format_tech_movers(market, max_each=2))
        if market.discrepancy_warning:
            sec2.append(f"• {market.discrepancy_warning}")

        sec3 = _format_calendar_lines(
            "📅 3. UPCOMING MARKET CATALYSTS",
            upcoming_events,
            recent_released=released_today,
            include_scenarios=False,
            max_events=2,
        )

        sec4 = [
            "🎯 4. OPENING BELL OUTLOOK",
            f"• Bullish driver: {_complete_sentence(bias.strongest_bullish[0], 130)}",
            f"• Bearish driver: {_complete_sentence(bias.strongest_bearish[0], 130)}",
            "• Watch at 9:30 AM ET: Initial NQ response vs Treasury yields and mega-cap tech leaders.",
        ]

        sections = [
            ("header", _format_header("FINAL PRE-MARKET UPDATE", now_ref, subtitle="30 Min to Open", holiday_note=holiday_note, ai_available=ai_available)),
            ("stories", sec1),
            ("cross_asset", sec2),
            ("calendar", sec3),
            ("sec4", sec4),
            ("final", _format_final_bias(bias)),
        ]
        return _compact_sections(sections, max_chars=max_chars)

    # Default: 7:00 AM ET — THE BIG MORNING BRIEFING
    sec1 = [
        "📊 1. OVERALL MARKET MOOD",
        f"• Today's Bias: {_bias_tag(bias.today_bias)} ({bias.today_confidence} Confidence) | Next 1–3 Sessions: {_bias_tag(bias.short_term_bias)} ({bias.short_term_confidence} Confidence).",
        f"• Key Drivers: {_complete_sentence(bias.strongest_bullish[0], 120)} Counterweight: {_complete_sentence(bias.strongest_bearish[0], 120)}",
    ]

    sec2 = ["🌙 2. OVERNIGHT & PREVIOUS SESSION DEVELOPMENTS"]
    if not stories:
        sec2.append("• Quiet news flow across verified primary and secondary feeds.")
    else:
        for st in stories[:3]:
            sec2.append(_format_story_bullet(st, include_link=True))

    sec3 = ["🌍 3. GLOBAL MARKETS & CROSS-ASSET CONDITIONS"]
    avail_global = [q for q in market.global_indices if q.available and q.change_pct is not None]
    if avail_global:
        glob_str = " | ".join(f"{q.label.split()[0]} {q.change_pct:+.2f}%" for q in avail_global[:4])
        sec3.append(f"• Global: {glob_str}.")
    sec3.append(f"• NQ Futures: {_fmt_quote_pct(nq, show_time=True)} | QQQ: {_fmt_quote_pct(qqq)}.")
    sec3.append(f"• 10Y Yield: {_fmt_yield_bps(us10y)} | DXY: {_fmt_quote_pct(dxy)} | VIX: {_fmt_quote_pts(vix)}.")
    sec3.append(f"• Gold: {_fmt_quote_pct(gold)} | WTI Oil: {_fmt_quote_pct(oil)} | Semis: {_fmt_quote_pct(market.semis)}.")
    sec3.extend(_format_tech_movers(market, max_each=2))
    if market.discrepancy_warning:
        sec3.append(f"• {market.discrepancy_warning}")

    sec4 = _format_calendar_lines(
        "📅 4. TODAY'S ECONOMIC CALENDAR",
        upcoming_events,
        recent_released=released_today,
        include_scenarios=True,
        max_events=3,
    )

    sections = [
        ("header", _format_header("THE BIG MORNING BRIEFING", now_ref, subtitle="Pre-Market Macro Brief", holiday_note=holiday_note, ai_available=ai_available)),
        ("sec1", sec1),
        ("stories", sec2),
        ("cross_asset", sec3),
        ("calendar", sec4),
        ("final", _format_final_bias(bias)),
    ]
    return _compact_sections(sections, max_chars=max_chars)
