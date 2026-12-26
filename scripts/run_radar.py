"""NQ Radar V5 — Main report execution entrypoint."""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.analysis.bias import compute_fundamental_bias  # noqa: E402
from src.analysis.interpreter import interpret_articles  # noqa: E402
from src.analysis.ollama_client import OllamaClient  # noqa: E402
from src.briefing.formatter import format_briefing_message  # noqa: E402
from src.calendar.economic import get_economic_calendar_split  # noqa: E402
from src.calendar.holidays import get_session_status  # noqa: E402
from src.market.collector import collect_market_snapshot  # noqa: E402
from src.news.collector import collect_news  # noqa: E402
from src.telegram.client import TelegramClient  # noqa: E402
from src.utils.config import load_settings, load_sources, setup_logging  # noqa: E402
from src.utils.state import RadarStateStore  # noqa: E402

ET_TZ = ZoneInfo("America/New_York")


def run_health_check() -> int:
    settings = load_settings(PROJECT_ROOT)
    ollama = OllamaClient(settings)
    tg = TelegramClient()
    print(f"Project Root : {PROJECT_ROOT}")
    print(f"Ollama API   : {'OK' if ollama.is_healthy() else 'OFFLINE'} ({ollama.host})")
    print(f"Ollama Model : {'OK' if ollama.has_model() else 'MISSING'} ({ollama.model})")
    print(f"Telegram Env : {'CONFIGURED' if tg.is_configured() else 'NOT CONFIGURED'}")
    return 0


def run_report(
    report_type: str,
    dry_run: bool = False,
    force: bool = False,
    override_date: str | None = None,
) -> int:
    settings = load_settings(PROJECT_ROOT)
    sources_cfg = load_sources(PROJECT_ROOT)
    logger = setup_logging(
        "nq_radar.runner",
        log_filename="nq_radar.log",
        level=settings.get("app", {}).get("log_level", "INFO"),
    )

    now_et = datetime.now(ET_TZ)
    if override_date:
        parsed_d = datetime.strptime(override_date, "%Y-%m-%d").date()
        now_et = now_et.replace(year=parsed_d.year, month=parsed_d.month, day=parsed_d.day)

    trading_date_str = now_et.strftime("%Y-%m-%d")
    session = get_session_status(now_et.date())

    if not session.should_run_reports and not force:
        logger.info("Skipping %s on %s (market/futures closed: %s)", report_type, trading_date_str, session.holiday_name or "Weekend")
        return 0

    state_store = RadarStateStore()
    if not dry_run and not force and state_store.was_report_sent(trading_date_str, report_type):
        logger.info("Duplicate protection: %s for %s already delivered. Skipping.", report_type, trading_date_str)
        return 0

    state = state_store.load()
    seen_hashes = set(state.get("seen_article_hashes", []))
    prev_summary = state.get("last_report_summary")

    ollama = OllamaClient(settings)
    if not ollama.is_healthy():
        logger.info("Waiting briefly for Ollama readiness...")
        ollama.wait_until_ready(max_wait_seconds=15)

    include_first_hour = report_type == "after_open_reaction" and session.after_open_mode == "cash_first_hour"
    logger.info("Collecting market data for %s...", report_type)
    market = collect_market_snapshot(settings, include_first_hour=include_first_hour)

    logger.info("Collecting news feeds...")
    max_articles = int(settings.get("ollama", {}).get("max_articles_per_run", 8))
    articles, feed_warnings = collect_news(
        settings,
        sources_cfg,
        seen_hashes=seen_hashes,
        max_articles=max_articles,
    )
    if feed_warnings:
        logger.warning("Feed warnings: %s", "; ".join(feed_warnings[:5]))

    logger.info("Interpreting %d articles (Ollama healthy=%s)...", len(articles), ollama.is_healthy())
    stories, ai_used = interpret_articles(articles, ollama, market=market, max_ai_articles=max_articles)

    upcoming_events, released_events, cal_notes = get_economic_calendar_split(ref_et=now_et, days_ahead=3)
    if cal_notes:
        logger.info("Calendar notes: %s", "; ".join(cal_notes))

    bias = compute_fundamental_bias(market, stories)

    max_chars = int(settings.get("telegram", {}).get("max_message_chars", 3500))
    message = format_briefing_message(
        report_type=report_type,
        now_et=now_et,
        session=session,
        market=market,
        stories=stories,
        bias=bias,
        events=upcoming_events,
        recent_events=released_events,
        ai_available=ai_used,
        previous_summary=prev_summary,
        max_chars=max_chars,
    )

    if dry_run:
        out_path = PROJECT_ROOT / "logs" / f"last_dry_run_{report_type}.txt"
        out_path.write_text(message, encoding="utf-8")
        logger.info("Dry-run complete (%d chars). Saved to %s", len(message), out_path)
        if sys.stdout is not None:
            print(message)
        return 0

    tg = TelegramClient(timeout=int(settings.get("telegram", {}).get("request_timeout_seconds", 20)))
    if not tg.is_configured():
        logger.error("Telegram credentials missing in .env; cannot deliver %s.", report_type)
        return 2

    msg_id = tg.send_message(message)
    new_hashes = list(seen_hashes | {a.article_id for a in articles})
    state["seen_article_hashes"] = new_hashes
    state_store.save(state)

    summary_ctx = {
        "date": trading_date_str,
        "report_type": report_type,
        "today_bias": bias.today_bias,
        "short_term_bias": bias.short_term_bias,
        "story_ids": [s.article.article_id for s in stories],
    }
    state_store.mark_report_sent(trading_date_str, report_type, msg_id, summary_context=summary_ctx)
    logger.info("Delivered %s for %s (message_id=%s, chars=%d).", report_type, trading_date_str, msg_id, len(message))
    return 0


def main() -> int:
    os.environ.setdefault("PYTHONUTF8", "1")
    parser = argparse.ArgumentParser(description="NQ Radar V5 Report Runner")
    parser.add_argument(
        "--report",
        choices=["morning_briefing", "premarket_update", "after_open_reaction"],
        default="morning_briefing",
    )
    parser.add_argument("--dry-run", action="store_true", help="Generate report without sending to Telegram")
    parser.add_argument("--force", action="store_true", help="Bypass weekend/holiday/duplicate checks")
    parser.add_argument("--date", dest="override_date", default=None, help="Override ET date YYYY-MM-DD (testing)")
    parser.add_argument("--health-check", action="store_true", help="Print component health and exit")
    args = parser.parse_args()

    if args.health_check:
        return run_health_check()
    return run_report(
        report_type=args.report,
        dry_run=args.dry_run,
        force=args.force,
        override_date=args.override_date,
    )


if __name__ == "__main__":
    raise SystemExit(main())
