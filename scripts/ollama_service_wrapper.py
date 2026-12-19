"""Headless Ollama background service wrapper for Windows Task Scheduler.

- Ensures single instance via PID lock.
- Starts `ollama serve` with CREATE_NO_WINDOW (no terminal popup).
- Automatically restarts Ollama if it exits unexpectedly.
- Writes persistent UTF-8 logs to logs/ollama_service.log.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import requests

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.utils.config import load_settings, setup_logging  # noqa: E402
from src.utils.lock import SingleInstanceLock  # noqa: E402


def _find_ollama_exe() -> str:
    candidate = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
    if candidate.exists():
        return str(candidate)
    found = shutil.which("ollama")
    if found:
        return found
    raise FileNotFoundError("ollama.exe not found in LOCALAPPDATA or PATH.")


def _is_api_up(host: str) -> bool:
    try:
        r = requests.get(f"{host}/api/tags", timeout=3)
        return r.status_code == 200
    except Exception:
        return False


def main() -> int:
    settings = load_settings(PROJECT_ROOT)
    logger = setup_logging("nq_radar.ollama_service", log_filename="ollama_service.log")
    host = str(settings.get("ollama", {}).get("host", "http://127.0.0.1:11434")).rstrip("/")

    lock = SingleInstanceLock("ollama_service")
    if not lock.acquire():
        logger.info("Ollama service wrapper already running. Exiting duplicate.")
        return 0

    try:
        ollama_exe = _find_ollama_exe()
        logger.info("Starting headless Ollama service wrapper using %s (host=%s)", ollama_exe, host)

        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        env = os.environ.copy()
        env["OLLAMA_HOST"] = host.replace("http://", "").replace("https://", "")

        proc: subprocess.Popen[bytes] | None = None
        while True:
            if _is_api_up(host):
                time.sleep(15)
                continue

            if proc is None or proc.poll() is not None:
                logger.info("Launching `ollama serve` headlessly...")
                proc = subprocess.Popen(
                    [ollama_exe, "serve"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    stdin=subprocess.DEVNULL,
                    creationflags=creation_flags,
                    env=env,
                )
                # Wait up to 20s for API to respond
                for _ in range(10):
                    if _is_api_up(host):
                        logger.info("Ollama API is healthy at %s (pid=%s)", host, proc.pid)
                        break
                    time.sleep(2)
            time.sleep(10)
    except KeyboardInterrupt:
        logger.info("Ollama service wrapper stopped by interrupt.")
        return 0
    except Exception as exc:
        logger.exception("Fatal error in Ollama service wrapper: %s", exc)
        return 1
    finally:
        lock.release()


if __name__ == "__main__":
    raise SystemExit(main())
