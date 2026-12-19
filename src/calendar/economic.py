"""Economic calendar engine with ET/IST conversion and higher/lower/in-line scenarios."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import requests

logger = logging.getLogger(__name__)

ET_TZ = ZoneInfo("America/New_York")
IST_TZ = ZoneInfo("Asia/Kolkata")

# Official Federal Reserve FOMC meeting announcement dates (2:00 PM ET)
FOMC_DECISION_DATES_2026_2027 = [
    date(2026, 1, 28),
    date(2026, 3, 18),
    date(2026, 4, 29),
    date(2026, 6, 17),
    date(2026, 7, 29),
    date(2026, 9, 16),
    date(2026, 10, 28),
    date(2026, 12, 9),
    date(2027, 1, 27),
    date(2027, 3, 17),
]


@dataclass
class EconomicEvent:
    """Structured economic release or earnings event."""

    title: str
    event_dt_et: datetime
    importance: str  # "High" | "Medium"
    forecast: str | None
    previous: str | None
    source: str
    scenario_note: str

    @property
    def time_et_str(self) -> str:
        return self.event_dt_et.strftime("%Y-%m-%d %I:%M %p ET")

    @property
    def time_ist_str(self) -> str:
        ist_dt = self.event_dt_et.astimezone(IST_TZ)
        return ist_dt.strftime("%Y-%m-%d %I:%M %p IST")


def format_et_and_ist(dt_et: datetime) -> tuple[str, str]:
    """Return formatted ET and IST strings for a timezone-aware datetime."""
    et = dt_et.astimezone(ET_TZ)
    ist = dt_et.astimezone(IST_TZ)
    return et.strftime("%b %d %I:%M %p ET"), ist.strftime("%b %d %I:%M %p IST")


def build_scenario_note(title: str) -> str:
    """Explain higher/lower/in-line implications and why strong/weak data can flip for NQ."""
    lower_t = title.lower()
    if any(k in lower_t for k in ("cpi", "pce", "ppi", "inflation")):
        return (
            "Higher: Bearish NQ (hotter inflation delays Fed cuts, lifts yields). "
            "Lower: Bullish NQ (cooler inflation supports rate cuts). "
            "In-line: Neutral/watch core details. Note: Very weak data can hurt if it signals demand destruction."
        )
    if any(k in lower_t for k in ("fomc", "fed", "powell", "interest rate")):
        return (
            "Hawkish/Higher-for-longer: Bearish NQ (higher discount rate on tech). "
            "Dovish/Cut signal: Bullish NQ. "
            "In-line: Focus shifts to dot plot and Powell Q&A tone."
        )
    if any(k in lower_t for k in ("payroll", "nfp", "employment", "jobless", "unemployment", "jolts")):
        return (
            "Stronger jobs: Mixed/often Bearish NQ if yields spike on hawkish Fed fears; "
            "Goldilocks (moderate growth, cooling wages): Bullish NQ. "
            "Much weaker jobs: Bearish if recession fears dominate, or Bullish if yields drop."
        )
    if any(k in lower_t for k in ("gdp", "pmi", "ism", "retail sales", "consumer confidence")):
        return (
            "Stronger: Bullish NQ for earnings unless it overheats yields. "
            "Weaker: Bearish NQ on growth slowdown, though lower yields can cushion mega-cap tech. "
            "In-line: Low volatility impact."
        )
    return (
        "Higher than expected: Assess yield reaction vs growth support. "
        "Lower than expected: Watch whether Fed cut hopes offset growth concerns. "
        "In-line: Minimal repricing."
    )


def _fetch_forexfactory_week_json(timeout: int = 10) -> list[dict[str, Any]]:
    """Fetch public weekly economic calendar JSON (free, no API key)."""
    url = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
    try:
        resp = requests.get(
            url,
            timeout=timeout,
            headers={"User-Agent": "NQ-Radar-V5/1.0"},
        )
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, list):
                return data
    except Exception as exc:
        logger.debug("Public calendar feed unavailable: %s", exc)
    return []


def get_upcoming_economic_events(
    ref_et: datetime | None = None,
    days_ahead: int = 3,
    timeout: int = 10,
) -> tuple[list[EconomicEvent], list[str]]:
    """Return verified upcoming USD high/medium-impact events and any notes."""
    now_et = ref_et or datetime.now(ET_TZ)
    end_et = now_et + timedelta(days=days_ahead)
    events: list[EconomicEvent] = []
    notes: list[str] = []

    raw_items = _fetch_forexfactory_week_json(timeout=timeout)
    if raw_items:
        for item in raw_items:
            if item.get("country") != "USD":
                continue
            impact = str(item.get("impact", "")).strip()
            if impact not in ("High", "Medium"):
                continue
            date_str = item.get("date")
            if not date_str:
                continue
            try:
                dt = datetime.fromisoformat(date_str).astimezone(ET_TZ)
            except Exception:
                continue
            if not (now_et.date() <= dt.date() <= end_et.date()):
                continue
            title = str(item.get("title", "US Economic Release")).strip()
            forecast = str(item.get("forecast") or "").strip() or None
            previous = str(item.get("previous") or "").strip() or None
            events.append(
                EconomicEvent(
                    title=title,
                    event_dt_et=dt,
                    importance=impact,
                    forecast=forecast,
                    previous=previous,
                    source="Public Economic Calendar Feed",
                    scenario_note=build_scenario_note(title),
                )
            )
    else:
        notes.append("Live economic calendar feed temporarily unreachable; using official FOMC/scheduled baseline.")

    # Always ensure official FOMC decision dates in window are present
    existing_titles = {(e.event_dt_et.date(), "fomc" in e.title.lower()) for e in events}
    for fomc_d in FOMC_DECISION_DATES_2026_2027:
        if now_et.date() <= fomc_d <= end_et.date():
            if (fomc_d, True) not in existing_titles:
                dt_et = datetime(fomc_d.year, fomc_d.month, fomc_d.day, 14, 0, tzinfo=ET_TZ)
                events.append(
                    EconomicEvent(
                        title="FOMC Rate Decision & Statement",
                        event_dt_et=dt_et,
                        importance="High",
                        forecast=None,
                        previous=None,
                        source="Federal Reserve Official Schedule",
                        scenario_note=build_scenario_note("FOMC Rate Decision"),
                    )
                )

    # Weekly Initial Jobless Claims (Thursdays 8:30 AM ET) fallback if feed failed
    if not raw_items:
        cur = now_et.date()
        while cur <= end_et.date():
            if cur.weekday() == 3:  # Thursday
                dt_et = datetime(cur.year, cur.month, cur.day, 8, 30, tzinfo=ET_TZ)
                events.append(
                    EconomicEvent(
                        title="US Initial Jobless Claims",
                        event_dt_et=dt_et,
                        importance="Medium",
                        forecast=None,
                        previous=None,
                        source="US Dept of Labor Weekly Schedule",
                        scenario_note=build_scenario_note("Initial Jobless Claims"),
                    )
                )
            cur += timedelta(days=1)

    events.sort(key=lambda e: e.event_dt_et)
    return events, notes
