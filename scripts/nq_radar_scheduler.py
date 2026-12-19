"""NQ Radar V5 — Independent Windows Scheduler Daemon.

- Uses America/New_York with DST-aware zoneinfo.
- Dispatches 07:00 ET, 09:00 ET, and 10:30 ET reports Monday-Friday (respecting CME holidays).
- Handles Windows sleep/wake catch-up within catchup_window_minutes.
- Prevents duplicate processes (SingleInstanceLock) and duplicate deliveries (state store).
- Waits for Ollama readiness before running a report.
- Sends a Telegram health alert after repeated consecutive failures.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.analysis.ollama_client import OllamaClient  # noqa: E402
from src.calendar.holidays import get_session_status  # noqa: E402
from src.telegram.client import TelegramClient  # noqa: E402
from src.utils.config import load_settings, setup_logging  # noqa: E402
from src.utils.lock import SingleInstanceLock  # noqa: E402
from src.utils.state import RadarStateStore, SchedulerStateStore  # noqa: E402

ET_TZ = ZoneInfo("America/New_York")


def _due_report_for_now(now_et: datetime, settings: dict) -> str | None:
    """Return report_type if now_et is within [scheduled_time, scheduled_time + catchup_window]."""
    sched_cfg = settings.get("schedule", {})
    reports_cfg = sched_cfg.get("reports", {})
    catchup_min = int(sched_cfg.get("catchup_window_minutes", 35))

    now_minutes = now_et.hour * 60 + now_et.minute
    for report_type, cfg in reports_cfg.items():
        hh, mm = map(int, str(cfg.get("time_et", "07:00")).split(":"))
        target_minutes = hh * 60 + mm
        if target_minutes <= now_minutes <= target_minutes + catchup_min:
            return report_type
    return None


def _dispatch_report(report_type: str, logger) -> bool:
    """Invoke run_radar.py in a clean UTF-8 headless subprocess."""
    python_exe = sys.executable
    runner = PROJECT_ROOT / "scripts" / "run_radar.py"
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

    logger.info("Dispatching report %s via %s", report_type, runner)
    res = subprocess.run(
        [python_exe, str(runner), "--report", report_type],
        cwd=str(PROJECT_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=creation_flags,
        timeout=480,
    )
    if res.returncode != 0:
        logger.error("Report %s failed (exit=%s): %s", report_type, res.returncode, res.stderr[-500:])
        return False
    logger.info("Report %s completed successfully.", report_type)
    return True


def _maybe_send_failure_alert(sched_state: dict, settings: dict, logger) -> None:
    threshold = int(settings.get("schedule", {}).get("consecutive_failures_alert_threshold", 3))
    failures = int(sched_state.get("consecutive_failures", 0))
    if failures < threshold:
        return
    tg = TelegramClient()
    if not tg.is_configured():
        return
    try:
        tg.send_message(
            f"⚠️ NQ RADAR HEALTH WARNING\n\n"
            f"The standalone scheduler recorded {failures} consecutive report failures.\n"
            f"Check logs at {PROJECT_ROOT / 'logs' / 'scheduler.log'}."
        )
        sched_state["last_alert_utc"] = datetime.now(timezone.utc).isoformat()
    except Exception as exc:
        logger.warning("Could not send failure alert to Telegram: %s", exc)


def run_scheduler_tick(settings: dict, sched_store: SchedulerStateStore, radar_store: RadarStateStore, logger) -> None:
    now_et = datetime.now(ET_TZ)
    sched_state = sched_store.load()
    sched_state["scheduler_pid"] = os.getpid()
    sched_state["last_heartbeat_utc"] = datetime.now(timezone.utc).isoformat()

    session = get_session_status(now_et.date())
    if session.should_run_reports:
        due_report = _due_report_for_now(now_et, settings)
        if due_report:
            date_str = now_et.strftime("%Y-%m-%d")
            slot_key = f"{date_str}:{due_report}"
            already_dispatched = bool(sched_state.get("dispatched_slots", {}).get(slot_key))
            already_sent = radar_store.was_report_sent(date_str, due_report)

            if not already_dispatched and not already_sent:
                ollama = OllamaClient(settings)
                if not ollama.is_healthy():
                    logger.info("Waiting for Ollama readiness before dispatching %s...", due_report)
                    ollama.wait_until_ready()

                ok = _dispatch_report(due_report, logger)
                if ok:
                    sched_state.setdefault("dispatched_slots", {})[slot_key] = datetime.now(timezone.utc).isoformat()
                    sched_state["consecutive_failures"] = 0
                else:
                    sched_state["consecutive_failures"] = int(sched_state.get("consecutive_failures", 0)) + 1
                    _maybe_send_failure_alert(sched_state, settings, logger)

    sched_store.save(sched_state)


def main() -> int:
    parser = argparse.ArgumentParser(description="NQ Radar V5 Standalone Scheduler Daemon")
    parser.add_argument("--once-check", action="store_true", help="Run one scheduler tick and exit")
    args = parser.parse_args()

    settings = load_settings(PROJECT_ROOT)
    logger = setup_logging("nq_radar.scheduler", log_filename="scheduler.log")

    lock = SingleInstanceLock("nq_radar_scheduler")
    if not lock.acquire():
        logger.info("Scheduler daemon already running. Exiting duplicate.")
        return 0

    sched_store = SchedulerStateStore()
    radar_store = RadarStateStore()
    poll_sec = int(settings.get("schedule", {}).get("poll_interval_seconds", 20))

    try:
        logger.info("NQ Radar V5 Standalone Scheduler started (PID=%s, ET=%s)", os.getpid(), datetime.now(ET_TZ).strftime("%Y-%m-%d %H:%M %Z"))
        if args.once_check:
            run_scheduler_tick(settings, sched_store, radar_store, logger)
            return 0

        while True:
            try:
                run_scheduler_tick(settings, sched_store, radar_store, logger)
            except Exception as exc:
                logger.exception("Scheduler tick error: %s", exc)
            time.sleep(poll_sec)
    except KeyboardInterrupt:
        logger.info("Scheduler daemon stopped.")
        return 0
    finally:
        lock.release()


if __name__ == "__main__":
    raise SystemExit(main())
