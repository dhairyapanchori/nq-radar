"""Single-message <=3500-char Telegram briefing formatter for all 3 daily reports."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from src.analysis.bias import FundamentalBiasReport
from src.analysis.interpreter import InterpretedStory
from src.calendar.economic import EconomicEvent, format_et_and_ist
from src.calendar.holidays import SessionStatus
from src.market.collector import MarketSnapshot, QuoteSnapshot

ET_TZ = ZoneInfo("America/New_York")
IST_TZ = ZoneInfo("Asia/Kolkata")


def _fmt_quote(q: QuoteSnapshot | None, show_time: bool = False) -> str:
    if q is None or not q.available or q.price is None:
        return "N/A (unavailable)"
    pct_str = f" ({q.change_pct:+.2f}%)" if q.change_pct is not None else ""
    t_str = f" [{q.quote_time_et}]" if (show_time and q.quote_time_et) else ""
    return f"{q.price}{pct_str}{t_str}"


def _trim_to_limit(text: str, max_chars: int = 3500) -> str:
    if len(text) <= max_chars:
        return text
    # Trim cleanly at the last newline before max_chars - 45
    cutoff = text.rfind("\n", 0, max_chars - 45)
    if cutoff < max_chars // 2:
        cutoff = max_chars - 45
    return text[:cutoff].rstrip() + "\n\n[Briefing trimmed to fit Telegram limit]"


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
    max_chars: int = 3500,
) -> str:
    """Build a single, human-friendly Telegram briefing within max_chars."""
    now_ist = now_et.astimezone(IST_TZ)

    titles = {
        "morning_briefing": "7:00 AM ET — BIG MORNING BRIEFING",
        "premarket_update": "9:00 AM ET — FINAL PRE-MARKET UPDATE",
        "after_open_reaction": (
            "10:30 AM ET — FUTURES HOLIDAY REVIEW"
            if session.after_open_mode == "futures_session_review"
            else "10:30 AM ET — AFTER-OPEN REACTION"
        ),
    }
    report_title = titles.get(report_type, report_type.upper())

    lines: list[str] = [
        f"🌎 NQ RADAR — {report_title}",
        f"🕒 {now_et.strftime('%a %b %d, %I:%M %p ET')} | {now_ist.strftime('%I:%M %p IST')}",
    ]

    if session.holiday_name:
        lines.append(f"📅 Holiday Schedule ({session.holiday_name}): {session.futures_modified_hours}")
    if not ai_available:
        lines.append("⚙️ Mode: Deterministic Python fallback (local AI offline)")

    # 1. OVERALL NQ FUNDAMENTAL BIAS
    lines.extend([
        "",
        "🎯 OVERALL NQ FUNDAMENTAL BIAS",
        f"Today's session: {bias.today_bias} (Confidence: {bias.today_confidence})",
        f"Next 1–3 sessions: {bias.short_term_bias} (Confidence: {bias.short_term_confidence})",
    ])

    # Delta note for 9:00 AM / 10:30 AM
    if report_type in ("premarket_update", "after_open_reaction") and previous_summary:
        prev_bias = previous_summary.get("today_bias")
        if prev_bias and prev_bias != bias.today_bias:
            lines.append(f"🔄 Bias shift since earlier report: {prev_bias} -> {bias.today_bias}")
        elif prev_bias:
            lines.append(f"🔄 Bias unchanged vs earlier report ({prev_bias}).")

    # 2. WHAT HAPPENED?
    lines.extend(["", "📰 WHAT HAPPENED?"])
    seen_prev_ids = set((previous_summary or {}).get("story_ids", []))
    # For later reports, prioritize fresh stories unless none are new
    if report_type in ("premarket_update", "after_open_reaction"):
        fresh_stories = [s for s in stories if s.article.article_id not in seen_prev_ids]
        display_stories = fresh_stories[:3] if fresh_stories else stories[:2]
        if not fresh_stories and stories:
            lines.append("No major new headlines since last update; key drivers remain:")
    else:
        display_stories = stories[:4]

    if not display_stories:
        lines.append("• Quiet news flow in verified primary/secondary feeds.")
    else:
        for st in display_stories:
            impact_tag = st.nq_impact.upper()
            access_tag = "" if st.article.full_text_accessible else " [RSS summary only]"
            simple_txt = st.simple_english if len(st.simple_english) <= 170 else st.simple_english[:167].rstrip() + "..."
            reason_txt = st.nq_direction_reason if len(st.nq_direction_reason) <= 160 else st.nq_direction_reason[:157].rstrip() + "..."
            watch_txt = st.what_to_watch_next if len(st.what_to_watch_next) <= 110 else st.what_to_watch_next[:107].rstrip() + "..."
            lines.append(f"• {st.headline_short} [{impact_tag}]{access_tag}")
            lines.append(f"  {simple_txt}")
            lines.append(f"  NQ impact: {reason_txt} Watch: {watch_txt}")

    # 3. WHAT IS MOVING THE MARKET?
    lines.extend(["", "📊 WHAT IS MOVING THE MARKET? (Delayed free quotes)"])
    nq = market.core.get("nq_futures")
    qqq = market.core.get("qqq")
    us10y = market.core.get("us10y")
    dxy = market.core.get("dxy")
    vix = market.core.get("vix")
    oil = market.core.get("oil")
    gold = market.core.get("gold")

    lines.append(f"• NQ Futures: {_fmt_quote(nq, show_time=True)} | QQQ: {_fmt_quote(qqq)}")
    lines.append(f"• US 10Y Yield: {_fmt_quote(us10y)} | DXY: {_fmt_quote(dxy)} | VIX: {_fmt_quote(vix)}")
    lines.append(f"• Gold: {_fmt_quote(gold)} | WTI Oil: {_fmt_quote(oil)}")
    if market.semis:
        lines.append(f"• Semis ({market.semis.symbol}): {_fmt_quote(market.semis)}")

    # Tech leaders summary (top movers)
    avail_tech = [q for q in market.tech_leaders if q.available and q.change_pct is not None]
    if avail_tech:
        sorted_tech = sorted(avail_tech, key=lambda x: x.change_pct or 0.0, reverse=True)
        leaders_str = ", ".join(f"{q.symbol} {q.change_pct:+.2f}%" for q in sorted_tech[:3])
        laggards_str = ", ".join(f"{q.symbol} {q.change_pct:+.2f}%" for q in sorted_tech[-2:])
        lines.append(f"• Tech Leaders: {leaders_str} | Laggards: {laggards_str}")

    if report_type == "morning_briefing":
        avail_global = [q for q in market.global_indices if q.available and q.change_pct is not None]
        if avail_global:
            glob_str = " | ".join(f"{q.label.split()[0]} {q.change_pct:+.2f}%" for q in avail_global[:4])
            lines.append(f"• Global: {glob_str}")

    if report_type == "after_open_reaction":
        if session.after_open_mode == "futures_session_review":
            lines.append("• Session note: US cash equities are closed today; no 9:30 AM cash opening bell occurred.")
        else:
            if market.first_hour_nq_change_pct is not None:
                fresh_tag = "" if market.first_hour_data_fresh else " (DELAYED FEED)"
                lines.append(f"• First-hour NQ move{fresh_tag}: {market.first_hour_nq_change_pct:+.2f}% — {market.first_hour_note}")
                if market.first_hour_data_fresh:
                    confirm = (
                        "confirms"
                        if (
                            (bias.today_bias == "Bullish" and market.first_hour_nq_change_pct > 0)
                            or (bias.today_bias == "Bearish" and market.first_hour_nq_change_pct < 0)
                        )
                        else "diverges from / tests"
                    )
                    lines.append(f"• Price action {confirm} morning fundamental bias ({bias.today_bias}).")
            else:
                lines.append(f"• First-hour check: {market.first_hour_note}")

    # 4. WHAT'S COMING NEXT?
    lines.extend(["", "📅 WHAT'S COMING NEXT?"])
    if not events:
        lines.append("• No major USD macro releases scheduled in the immediate window.")
    else:
        for ev in events[:3]:
            et_s, ist_s = format_et_and_ist(ev.event_dt_et)
            fc = ev.forecast if ev.forecast else "Not published"
            pv = ev.previous if ev.previous else "N/A"
            lines.append(f"• {ev.title} ({et_s} / {ist_s}) | Fcst: {fc} | Prev: {pv}")
            lines.append(f"  Scenarios: {ev.scenario_note}")

    # 5. BULLISH AND BEARISH FACTORS
    lines.extend(["", "⚖️ BULLISH AND BEARISH FACTORS"])
    lines.append(f"🟢 Bullish: {bias.strongest_bullish[0]}")
    lines.append(f"🔴 Bearish: {bias.strongest_bearish[0]}")

    # 6. FINAL TAKEAWAY
    lines.extend([
        "",
        "🎯 FINAL TAKEAWAY",
        f"Outlook: {bias.today_bias} today ({bias.today_confidence} conf.), {bias.short_term_bias} 1–3d. "
        f"Watch: {bias.what_could_change_bias} Opposing risk: {bias.opposing_evidence}",
    ])

    raw_msg = "\n".join(lines)
    return _trim_to_limit(raw_msg, max_chars=max_chars)
