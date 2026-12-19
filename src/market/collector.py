"""Free market data engine with explicit timestamps, delay flags, and missing-data safety."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

import yfinance as yf

logger = logging.getLogger(__name__)
ET_TZ = ZoneInfo("America/New_York")


@dataclass
class QuoteSnapshot:
    """Verified market quote snapshot. None means unavailable (never 0)."""

    symbol: str
    label: str
    price: float | None
    prev_close: float | None
    change_pct: float | None
    quote_time_et: str | None
    is_delayed: bool = True
    delay_note: str = "Free Yahoo Finance feed (may be delayed 15+ min)"
    available: bool = False
    error: str | None = None


@dataclass
class MarketSnapshot:
    """Complete verified market data package for a briefing."""

    collected_at_et: str
    core: dict[str, QuoteSnapshot] = field(default_factory=dict)
    tech_leaders: list[QuoteSnapshot] = field(default_factory=list)
    semis: QuoteSnapshot | None = None
    global_indices: list[QuoteSnapshot] = field(default_factory=list)
    first_hour_nq_change_pct: float | None = None
    first_hour_data_fresh: bool = False
    first_hour_note: str = "Not checked"
    warnings: list[str] = field(default_factory=list)


def _fetch_single_quote(symbol: str, label: str) -> QuoteSnapshot:
    """Fetch a single ticker quote safely via yfinance."""
    try:
        ticker = yf.Ticker(symbol)
        hist = ticker.history(period="5d", interval="1d", auto_adjust=False)
        if hist is None or hist.empty:
            return QuoteSnapshot(
                symbol=symbol,
                label=label,
                price=None,
                prev_close=None,
                change_pct=None,
                quote_time_et=None,
                available=False,
                error="No daily bars returned",
            )

        hist = hist.dropna(subset=["Close"])
        if hist.empty:
            return QuoteSnapshot(
                symbol=symbol,
                label=label,
                price=None,
                prev_close=None,
                change_pct=None,
                quote_time_et=None,
                available=False,
                error="Empty close series",
            )

        last_price = float(hist["Close"].iloc[-1])
        prev_close = float(hist["Close"].iloc[-2]) if len(hist) >= 2 else None

        # Try to get more recent intraday bar for timestamp & fresher price
        quote_dt = hist.index[-1]
        try:
            intraday = ticker.history(period="1d", interval="5m", prepost=True, auto_adjust=False)
            if intraday is not None and not intraday.empty:
                intraday = intraday.dropna(subset=["Close"])
                if not intraday.empty:
                    last_price = float(intraday["Close"].iloc[-1])
                    quote_dt = intraday.index[-1]
        except Exception:
            pass

        if hasattr(quote_dt, "tz_convert"):
            if quote_dt.tzinfo is None:
                quote_dt = quote_dt.tz_localize("UTC")
            dt_et = quote_dt.tz_convert(ET_TZ)
        else:
            dt_et = datetime.now(ET_TZ)

        change_pct: float | None = None
        if prev_close is not None and prev_close != 0.0:
            change_pct = ((last_price - prev_close) / prev_close) * 100.0

        return QuoteSnapshot(
            symbol=symbol,
            label=label,
            price=round(last_price, 2),
            prev_close=round(prev_close, 2) if prev_close is not None else None,
            change_pct=round(change_pct, 2) if change_pct is not None else None,
            quote_time_et=dt_et.strftime("%Y-%m-%d %H:%M ET"),
            is_delayed=True,
            delay_note="Yahoo Finance free quote (delayed/non-tick-real-time)",
            available=True,
        )
    except Exception as exc:
        logger.warning("Failed to fetch quote %s (%s): %s", symbol, label, exc)
        return QuoteSnapshot(
            symbol=symbol,
            label=label,
            price=None,
            prev_close=None,
            change_pct=None,
            quote_time_et=None,
            available=False,
            error=str(exc),
        )


def _check_first_hour_nq_move(symbol: str = "NQ=F") -> tuple[float | None, bool, str]:
    """Check 9:30 AM ET to latest bar movement for the 10:30 AM ET report."""
    now_et = datetime.now(ET_TZ)
    try:
        ticker = yf.Ticker(symbol)
        intraday = ticker.history(period="1d", interval="5m", prepost=True, auto_adjust=False)
        if intraday is None or intraday.empty:
            return None, False, "No intraday 5m bars available from free feed."

        intraday = intraday.dropna(subset=["Close"])
        if intraday.empty:
            return None, False, "Empty intraday series."

        idx_et = intraday.index.tz_convert(ET_TZ) if intraday.index.tzinfo else intraday.index.tz_localize("UTC").tz_convert(ET_TZ)
        today_bars = intraday[idx_et.date == now_et.date()]
        if today_bars.empty:
            return None, False, "No bars for today's ET date yet."

        today_idx = today_bars.index.tz_convert(ET_TZ) if today_bars.index.tzinfo else today_bars.index.tz_localize("UTC").tz_convert(ET_TZ)
        open_930 = today_bars[(today_idx.hour == 9) & (today_idx.minute >= 30)]
        if open_930.empty:
            return None, False, "9:30 AM ET cash-open bar not yet available in delayed feed."

        open_price = float(open_930["Open"].iloc[0])
        latest_price = float(today_bars["Close"].iloc[-1])
        latest_time_et = today_idx[-1]
        age_minutes = (now_et - latest_time_et.to_pydatetime()).total_seconds() / 60.0

        if open_price == 0.0:
            return None, False, "Invalid open price (0)."

        pct = round(((latest_price - open_price) / open_price) * 100.0, 2)
        if age_minutes > 25:
            return (
                pct,
                False,
                f"Feed delayed by {int(age_minutes)} min (latest bar {latest_time_et.strftime('%H:%M ET')}); treat first-hour read with caution.",
            )
        return pct, True, f"Measured from 09:30 ET open ({open_price:.2f}) to {latest_time_et.strftime('%H:%M ET')} ({latest_price:.2f})."
    except Exception as exc:
        return None, False, f"First-hour intraday check failed: {exc}"


def collect_market_snapshot(settings: dict[str, Any], include_first_hour: bool = False) -> MarketSnapshot:
    """Collect all configured market quotes with timestamps and delay notices."""
    market_cfg = settings.get("market", {})
    tickers_cfg = market_cfg.get("tickers", {})

    core_map = {
        "nq_futures": ("NQ=F", "NQ Futures"),
        "qqq": ("QQQ", "QQQ ETF"),
        "ndx": ("^NDX", "Nasdaq-100 Index"),
        "us10y": ("^TNX", "US 10Y Yield (%)"),
        "us2y": ("^IRX", "US 3M/Short Rate (%)"),
        "vix": ("^VIX", "VIX Volatility"),
        "dxy": ("DX-Y.NYB", "US Dollar Index (DXY)"),
        "gold": ("GC=F", "Gold Futures"),
        "oil": ("CL=F", "WTI Crude Oil"),
    }

    now_et_str = datetime.now(ET_TZ).strftime("%Y-%m-%d %H:%M:%S ET")
    snap = MarketSnapshot(collected_at_et=now_et_str)

    for key, (default_sym, label) in core_map.items():
        sym = tickers_cfg.get(key, default_sym)
        q = _fetch_single_quote(sym, label)
        snap.core[key] = q
        if not q.available:
            snap.warnings.append(f"{label} ({sym}) unavailable: {q.error}")

    for sym in market_cfg.get("tech_leaders", ["NVDA", "MSFT", "AAPL", "AMZN", "GOOGL", "META", "AVGO", "AMD", "MU"]):
        snap.tech_leaders.append(_fetch_single_quote(sym, sym))

    semis_sym = market_cfg.get("semis_etf", "SOXX")
    snap.semis = _fetch_single_quote(semis_sym, f"Semiconductors ({semis_sym})")

    global_map = {
        "nikkei": ("^N225", "Nikkei 225"),
        "hang_seng": ("^HSI", "Hang Seng"),
        "dax": ("^GDAXI", "DAX (Germany)"),
        "ftse": ("^FTSE", "FTSE 100 (UK)"),
        "stoxx50": ("^STOXX50E", "Euro Stoxx 50"),
    }
    global_cfg = market_cfg.get("global_indices", {})
    for key, (default_sym, label) in global_map.items():
        sym = global_cfg.get(key, default_sym)
        snap.global_indices.append(_fetch_single_quote(sym, label))

    if include_first_hour:
        pct, fresh, note = _check_first_hour_nq_move(tickers_cfg.get("nq_futures", "NQ=F"))
        snap.first_hour_nq_change_pct = pct
        snap.first_hour_data_fresh = fresh
        snap.first_hour_note = note

    return snap
