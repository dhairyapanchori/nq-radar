"""Free market data engine with aligned close references, point changes, and discrepancy checks."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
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
    change_abs: float | None = None
    quote_dt_et: datetime | None = None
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
    first_hour_nq_points: float | None = None
    first_hour_open_price: float | None = None
    first_hour_latest_price: float | None = None
    first_hour_latest_time_et: str | None = None
    first_hour_data_fresh: bool = False
    first_hour_note: str = "Not checked"
    discrepancy_warning: str | None = None
    warnings: list[str] = field(default_factory=list)


def _to_et_datetime(ts: Any) -> datetime:
    if hasattr(ts, "tz_convert"):
        if ts.tzinfo is None:
            ts = ts.tz_localize("UTC")
        return ts.tz_convert(ET_TZ).to_pydatetime()
    if isinstance(ts, datetime):
        if ts.tzinfo is None:
            return ts.replace(tzinfo=ET_TZ)
        return ts.astimezone(ET_TZ)
    return datetime.now(ET_TZ)


def _fetch_single_quote(symbol: str, label: str) -> QuoteSnapshot:
    """Fetch a single ticker quote safely via yfinance with date-aligned prev_close."""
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

        last_daily_dt = _to_et_datetime(hist.index[-1])
        last_price = float(hist["Close"].iloc[-1])
        prev_close = float(hist["Close"].iloc[-2]) if len(hist) >= 2 else None
        quote_dt_et = last_daily_dt

        # Check intraday bars for fresher timestamp & price
        try:
            intraday = ticker.history(period="1d", interval="5m", prepost=True, auto_adjust=False)
            if intraday is not None and not intraday.empty:
                intraday = intraday.dropna(subset=["Close"])
                if not intraday.empty:
                    intraday_price = float(intraday["Close"].iloc[-1])
                    intraday_dt_et = _to_et_datetime(intraday.index[-1])
                    # Align prev_close to the prior trading session date
                    if intraday_dt_et.date() > last_daily_dt.date():
                        prev_close = float(hist["Close"].iloc[-1])
                    last_price = intraday_price
                    quote_dt_et = intraday_dt_et
        except Exception:
            pass

        change_abs: float | None = None
        change_pct: float | None = None
        if prev_close is not None and prev_close != 0.0:
            change_abs = last_price - prev_close
            change_pct = (change_abs / prev_close) * 100.0

        return QuoteSnapshot(
            symbol=symbol,
            label=label,
            price=round(last_price, 2),
            prev_close=round(prev_close, 2) if prev_close is not None else None,
            change_pct=round(change_pct, 2) if change_pct is not None else None,
            change_abs=round(change_abs, 2) if change_abs is not None else None,
            quote_time_et=quote_dt_et.strftime("%Y-%m-%d %H:%M ET"),
            quote_dt_et=quote_dt_et,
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


def _parse_quote_time_et(q: QuoteSnapshot) -> datetime | None:
    if q.quote_dt_et is not None:
        return q.quote_dt_et.astimezone(ET_TZ) if q.quote_dt_et.tzinfo else q.quote_dt_et.replace(tzinfo=ET_TZ)
    if not q.quote_time_et:
        return None
    for fmt in ("%Y-%m-%d %H:%M ET", "%Y-%m-%d %H:%M:%S ET"):
        try:
            return datetime.strptime(q.quote_time_et.strip(), fmt).replace(tzinfo=ET_TZ)
        except ValueError:
            continue
    return None


def _mask_future_quote(q: QuoteSnapshot | None, cutoff_et: datetime) -> QuoteSnapshot | None:
    if q is None or not q.available:
        return q
    q_dt = _parse_quote_time_et(q)
    if q_dt is not None and q_dt > cutoff_et:
        return QuoteSnapshot(
            symbol=q.symbol,
            label=q.label,
            price=None,
            prev_close=None,
            change_pct=None,
            quote_time_et=None,
            change_abs=None,
            quote_dt_et=None,
            is_delayed=True,
            delay_note=q.delay_note,
            available=False,
            error=f"Excluded: quote timestamp ({q.quote_time_et}) is after report cutoff",
        )
    return q


def sanitize_market_for_cutoff(market: MarketSnapshot, cutoff_et: datetime) -> MarketSnapshot:
    """Return a copy of MarketSnapshot excluding any quote timestamped after cutoff_et."""
    cutoff = cutoff_et.astimezone(ET_TZ) if cutoff_et.tzinfo else cutoff_et.replace(tzinfo=ET_TZ)
    new_core = {k: _mask_future_quote(v, cutoff) for k, v in market.core.items() if v is not None}
    new_tech = [mq for mq in (_mask_future_quote(q, cutoff) for q in market.tech_leaders) if mq is not None]
    new_semis = _mask_future_quote(market.semis, cutoff)
    new_global = [mq for mq in (_mask_future_quote(q, cutoff) for q in market.global_indices) if mq is not None]

    # Check first-hour data against cutoff
    fh_pct = market.first_hour_nq_change_pct
    fh_pts = market.first_hour_nq_points
    fh_open = market.first_hour_open_price
    fh_last = market.first_hour_latest_price
    fh_time = market.first_hour_latest_time_et
    fh_fresh = market.first_hour_data_fresh
    fh_note = market.first_hour_note

    if fh_pct is not None and fh_time:
        try:
            t_obj = datetime.strptime(fh_time.replace(" ET", "").strip(), "%I:%M %p").time()
            fh_dt = datetime.combine(cutoff.date(), t_obj, tzinfo=ET_TZ)
            if fh_dt > cutoff:
                fh_pct = fh_pts = fh_open = fh_last = None
                fh_time = None
                fh_fresh = False
                fh_note = f"Excluded: intraday snapshot was after report cutoff ({cutoff.strftime('%I:%M %p ET').lstrip('0')})."
        except ValueError:
            pass

    return MarketSnapshot(
        collected_at_et=market.collected_at_et,
        core=new_core,  # type: ignore[arg-type]
        tech_leaders=new_tech,
        semis=new_semis,
        global_indices=new_global,
        first_hour_nq_change_pct=fh_pct,
        first_hour_nq_points=fh_pts,
        first_hour_open_price=fh_open,
        first_hour_latest_price=fh_last,
        first_hour_latest_time_et=fh_time,
        first_hour_data_fresh=fh_fresh,
        first_hour_note=fh_note,
        discrepancy_warning=check_nq_qqq_discrepancy(new_core.get("nq_futures"), new_core.get("qqq")),
        warnings=list(market.warnings),
    )


def check_nq_qqq_discrepancy(
    nq: QuoteSnapshot | None,
    qqq: QuoteSnapshot | None,
    threshold_pct: float = 0.8,
) -> str | None:
    """Flag unusual NQ vs QQQ divergence or mismatched quote timestamps."""
    if not (nq and qqq and nq.available and qqq.available):
        return None
    if nq.change_pct is None or qqq.change_pct is None:
        return None

    diff = abs(nq.change_pct - qqq.change_pct)
    if diff >= threshold_pct:
        nq_t = nq.quote_time_et or "unknown time"
        qqq_t = qqq.quote_time_et or "unknown time"
        return (
            f"Data check: NQ ({nq.change_pct:+.2f}%, {nq_t}) and QQQ ({qqq.change_pct:+.2f}%, {qqq_t}) "
            f"diverge by {diff:.2f}%; treat as separate session/delayed snapshots."
        )
    return None


def _check_first_hour_nq_move(
    symbol: str = "NQ=F",
) -> tuple[float | None, float | None, float | None, float | None, str | None, bool, str]:
    """Check 9:30 AM ET to latest bar movement in points and percentage."""
    now_et = datetime.now(ET_TZ)
    try:
        ticker = yf.Ticker(symbol)
        intraday = ticker.history(period="1d", interval="5m", prepost=True, auto_adjust=False)
        if intraday is None or intraday.empty:
            return None, None, None, None, None, False, "No intraday 5m bars available from free feed."

        intraday = intraday.dropna(subset=["Close"])
        if intraday.empty:
            return None, None, None, None, None, False, "Empty intraday series."

        idx_et = (
            intraday.index.tz_convert(ET_TZ)
            if intraday.index.tzinfo
            else intraday.index.tz_localize("UTC").tz_convert(ET_TZ)
        )
        today_bars = intraday[idx_et.date == now_et.date()]
        if today_bars.empty:
            return None, None, None, None, None, False, "No bars for today's ET date yet."

        today_idx = (
            today_bars.index.tz_convert(ET_TZ)
            if today_bars.index.tzinfo
            else today_bars.index.tz_localize("UTC").tz_convert(ET_TZ)
        )
        open_930 = today_bars[(today_idx.hour == 9) & (today_idx.minute >= 30)]
        if open_930.empty:
            return None, None, None, None, None, False, "9:30 AM ET cash-open bar not yet available in delayed feed."

        open_price = float(open_930["Open"].iloc[0])
        latest_price = float(today_bars["Close"].iloc[-1])
        latest_time_et = today_idx[-1]
        latest_time_str = latest_time_et.strftime("%I:%M %p ET").lstrip("0")
        age_minutes = (now_et - latest_time_et.to_pydatetime()).total_seconds() / 60.0

        if open_price == 0.0:
            return None, None, None, None, latest_time_str, False, "Invalid open price (0)."

        points = round(latest_price - open_price, 1)
        pct = round((points / open_price) * 100.0, 2)
        if age_minutes > 25:
            return (
                pct,
                points,
                round(open_price, 2),
                round(latest_price, 2),
                latest_time_str,
                False,
                f"Feed delayed by {int(age_minutes)} min (latest bar {latest_time_str}).",
            )
        return (
            pct,
            points,
            round(open_price, 2),
            round(latest_price, 2),
            latest_time_str,
            True,
            f"09:30 ET open ({open_price:,.2f}) to {latest_time_str} ({latest_price:,.2f}).",
        )
    except Exception as exc:
        return None, None, None, None, None, False, f"First-hour intraday check failed: {exc}"


def collect_market_snapshot(settings: dict[str, Any], include_first_hour: bool = False) -> MarketSnapshot:
    """Collect all configured market quotes with timestamps, delay notices, and discrepancy checks."""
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

    snap.discrepancy_warning = check_nq_qqq_discrepancy(snap.core.get("nq_futures"), snap.core.get("qqq"))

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
        pct, pts, open_p, last_p, last_t, fresh, note = _check_first_hour_nq_move(
            tickers_cfg.get("nq_futures", "NQ=F")
        )
        snap.first_hour_nq_change_pct = pct
        snap.first_hour_nq_points = pts
        snap.first_hour_open_price = open_p
        snap.first_hour_latest_price = last_p
        snap.first_hour_latest_time_et = last_t
        snap.first_hour_data_fresh = fresh
        snap.first_hour_note = note

    return snap
