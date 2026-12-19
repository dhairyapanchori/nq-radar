"""Atomic JSON state persistence and duplicate-delivery protection."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.utils.config import get_project_root


def _read_json(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    if not path.exists():
        return dict(default)
    try:
        with path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return dict(default)


def _write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(f"{path.suffix}.tmp.{os.getpid()}")
    with tmp_path.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
    os.replace(tmp_path, path)


class RadarStateStore:
    """Manages data/state.json for duplicate-report protection and cross-report context."""

    DEFAULT_STATE: dict[str, Any] = {
        "last_updated_utc": None,
        "sent_reports": {},
        "last_report_summary": None,
        "seen_article_hashes": [],
    }

    def __init__(self, state_path: Path | None = None) -> None:
        self.path = state_path or (get_project_root() / "data" / "state.json")

    def load(self) -> dict[str, Any]:
        return _read_json(self.path, self.DEFAULT_STATE)

    def save(self, state: dict[str, Any]) -> None:
        state["last_updated_utc"] = datetime.now(timezone.utc).isoformat()
        # Keep only the latest 300 seen article hashes to bound file size
        hashes = state.get("seen_article_hashes", [])
        if len(hashes) > 300:
            state["seen_article_hashes"] = hashes[-300:]
        # Prune sent_reports older than 14 days
        sent = state.get("sent_reports", {})
        if len(sent) > 60:
            keys = sorted(sent.keys())[-60:]
            state["sent_reports"] = {k: sent[k] for k in keys}
        _write_json_atomic(self.path, state)

    @staticmethod
    def report_key(trading_date_et: str, report_type: str) -> str:
        return f"{trading_date_et}:{report_type}"

    def was_report_sent(self, trading_date_et: str, report_type: str) -> bool:
        state = self.load()
        key = self.report_key(trading_date_et, report_type)
        entry = state.get("sent_reports", {}).get(key)
        return bool(entry and entry.get("delivered") is True)

    def mark_report_sent(
        self,
        trading_date_et: str,
        report_type: str,
        message_id: int | None,
        summary_context: dict[str, Any] | None = None,
    ) -> None:
        state = self.load()
        key = self.report_key(trading_date_et, report_type)
        state.setdefault("sent_reports", {})[key] = {
            "delivered": True,
            "message_id": message_id,
            "sent_at_utc": datetime.now(timezone.utc).isoformat(),
        }
        if summary_context is not None:
            state["last_report_summary"] = summary_context
        self.save(state)


class SchedulerStateStore:
    """Manages data/scheduler_state.json for independent daemon health and slot tracking."""

    DEFAULT_STATE: dict[str, Any] = {
        "scheduler_pid": None,
        "last_heartbeat_utc": None,
        "consecutive_failures": 0,
        "last_alert_utc": None,
        "dispatched_slots": {},
    }

    def __init__(self, state_path: Path | None = None) -> None:
        self.path = state_path or (get_project_root() / "data" / "scheduler_state.json")

    def load(self) -> dict[str, Any]:
        return _read_json(self.path, self.DEFAULT_STATE)

    def save(self, state: dict[str, Any]) -> None:
        dispatched = state.get("dispatched_slots", {})
        if len(dispatched) > 60:
            keys = sorted(dispatched.keys())[-60:]
            state["dispatched_slots"] = {k: dispatched[k] for k in keys}
        _write_json_atomic(self.path, state)
