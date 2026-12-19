"""Single-instance PID lockfile helper to prevent duplicate background processes."""

from __future__ import annotations

import os
from pathlib import Path

import psutil

from src.utils.config import get_project_root


class SingleInstanceLock:
    """Prevents duplicate instances of a script/daemon using a PID lockfile."""

    def __init__(self, name: str, lock_dir: Path | None = None) -> None:
        base = lock_dir or (get_project_root() / "data")
        base.mkdir(parents=True, exist_ok=True)
        self.lock_path = base / f"{name}.lock"
        self.acquired = False

    def _is_pid_running(self, pid: int) -> bool:
        if pid <= 0 or pid == os.getpid():
            return False
        if not psutil.pid_exists(pid):
            return False
        try:
            proc = psutil.Process(pid)
            return proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            return False

    def acquire(self) -> bool:
        """Attempt to acquire the lock. Returns True if acquired, False if another instance is alive."""
        if self.lock_path.exists():
            try:
                existing_pid = int(self.lock_path.read_text(encoding="utf-8").strip())
                if self._is_pid_running(existing_pid):
                    return False
            except Exception:
                pass
        self.lock_path.write_text(str(os.getpid()), encoding="utf-8")
        self.acquired = True
        return True

    def release(self) -> None:
        """Release the lockfile if owned by this process."""
        if not self.acquired:
            return
        try:
            if self.lock_path.exists():
                pid_text = self.lock_path.read_text(encoding="utf-8").strip()
                if pid_text == str(os.getpid()):
                    self.lock_path.unlink(missing_ok=True)
        except Exception:
            pass
        self.acquired = False

    def __enter__(self) -> "SingleInstanceLock":
        if not self.acquire():
            raise RuntimeError(f"Another instance is already running (lock: {self.lock_path})")
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.release()
