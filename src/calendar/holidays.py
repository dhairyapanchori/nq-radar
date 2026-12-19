"""Separate Nasdaq/NYSE cash-equity and CME Globex NQ futures holiday calendars."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta


@dataclass(frozen=True)
class SessionStatus:
    """Trading session status for a given US Eastern date."""

    trading_date: date
    is_weekend: bool
    holiday_name: str | None
    cash_open: bool
    cash_early_close: str | None
    futures_open: bool
    futures_modified_hours: str | None
    should_run_reports: bool
    after_open_mode: str  # "cash_first_hour" | "futures_session_review" | "closed"


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """Return the nth occurrence (1-based) of weekday (0=Mon..6=Sun) in month."""
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + (n - 1) * 7)


def _last_weekday(year: int, month: int, weekday: int) -> date:
    """Return the last occurrence of weekday (0=Mon..6=Sun) in month."""
    if month == 12:
        nxt = date(year + 1, 1, 1)
    else:
        nxt = date(year, month + 1, 1)
    last = nxt - timedelta(days=1)
    offset = (last.weekday() - weekday) % 7
    return last - timedelta(days=offset)


def _observed(d: date) -> date:
    """US market observed holiday rule (Sat -> Fri, Sun -> Mon)."""
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


def _good_friday(year: int) -> date:
    """Compute Good Friday using Anonymous Gregorian Easter algorithm."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    easter = date(year, month, day)
    return easter - timedelta(days=2)


def get_us_market_holidays(year: int) -> dict[date, str]:
    """Return US cash-equity full-day holidays for a given year."""
    holidays: dict[date, str] = {
        _observed(date(year, 1, 1)): "New Year's Day",
        _nth_weekday(year, 1, 0, 3): "Martin Luther King Jr. Day",
        _nth_weekday(year, 2, 0, 3): "Presidents' Day",
        _good_friday(year): "Good Friday",
        _last_weekday(year, 5, 0): "Memorial Day",
        _observed(date(year, 6, 19)): "Juneteenth National Independence Day",
        _observed(date(year, 7, 4)): "Independence Day",
        _nth_weekday(year, 9, 0, 1): "Labor Day",
        _nth_weekday(year, 11, 3, 4): "Thanksgiving Day",
        _observed(date(year, 12, 25)): "Christmas Day",
    }
    return holidays


def get_cash_early_closes(year: int) -> dict[date, tuple[str, str]]:
    """Return Nasdaq/NYSE 1:00 PM ET early-close dates."""
    early: dict[date, tuple[str, str]] = {}
    july3 = date(year, 7, 3)
    if july3.weekday() < 5 and _observed(date(year, 7, 4)) == date(year, 7, 4):
        early[july3] = ("Day before Independence Day", "1:00 PM ET")
    thanksgiving = _nth_weekday(year, 11, 3, 4)
    early[thanksgiving + timedelta(days=1)] = ("Day after Thanksgiving", "1:00 PM ET")
    xmas_eve = date(year, 12, 24)
    if xmas_eve.weekday() < 5 and _observed(date(year, 12, 25)) == date(year, 12, 25):
        early[xmas_eve] = ("Christmas Eve", "1:00 PM ET")
    return early


# CME Globex Equity Index (NQ/MNQ) holiday schedule:
# Full closures: New Year's Day, Good Friday, Christmas Day.
# Modified sessions (cash closed, Globex open with 1:00 PM ET halt):
# MLK Day, Presidents' Day, Memorial Day, Juneteenth, Independence Day, Labor Day, Thanksgiving.
CME_FULL_CLOSURE_NAMES = {"New Year's Day", "Good Friday", "Christmas Day"}


def get_session_status(d: date) -> SessionStatus:
    """Return combined Nasdaq cash-equity and CME Globex NQ futures session status."""
    if d.weekday() >= 5:
        return SessionStatus(
            trading_date=d,
            is_weekend=True,
            holiday_name=None,
            cash_open=False,
            cash_early_close=None,
            futures_open=False,
            futures_modified_hours=None,
            should_run_reports=False,
            after_open_mode="closed",
        )

    holidays = get_us_market_holidays(d.year)
    early_closes = get_cash_early_closes(d.year)
    holiday_name = holidays.get(d)

    if holiday_name:
        if holiday_name in CME_FULL_CLOSURE_NAMES:
            return SessionStatus(
                trading_date=d,
                is_weekend=False,
                holiday_name=holiday_name,
                cash_open=False,
                cash_early_close=None,
                futures_open=False,
                futures_modified_hours="CME Globex NQ futures closed for full holiday",
                should_run_reports=False,
                after_open_mode="closed",
            )
        # Cash closed, CME Globex NQ futures open with holiday halt (typically 1:00 PM ET)
        return SessionStatus(
            trading_date=d,
            is_weekend=False,
            holiday_name=holiday_name,
            cash_open=False,
            cash_early_close=None,
            futures_open=True,
            futures_modified_hours=(
                "Cash equities CLOSED; CME Globex NQ futures OPEN with holiday early halt (~1:00 PM ET, verify CME notice)"
            ),
            should_run_reports=True,
            after_open_mode="futures_session_review",
        )

    early_info = early_closes.get(d)
    if early_info:
        reason, close_time = early_info
        return SessionStatus(
            trading_date=d,
            is_weekend=False,
            holiday_name=reason,
            cash_open=True,
            cash_early_close=close_time,
            futures_open=True,
            futures_modified_hours=f"Cash early close at {close_time}; CME Globex NQ typically halts early (~1:15 PM ET)",
            should_run_reports=True,
            after_open_mode="cash_first_hour",
        )

    return SessionStatus(
        trading_date=d,
        is_weekend=False,
        holiday_name=None,
        cash_open=True,
        cash_early_close=None,
        futures_open=True,
        futures_modified_hours=None,
        should_run_reports=True,
        after_open_mode="cash_first_hour",
    )
