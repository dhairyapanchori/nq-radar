"""Local Ollama HTTP client with readiness wait, JSON mode, and memory unloading."""

from __future__ import annotations

import json
import logging
import time
from typing import Any

import requests

logger = logging.getLogger(__name__)


class OllamaClient:
    """Thin, reliable HTTP client for local Ollama inference."""

    def __init__(self, settings: dict[str, Any]) -> None:
        cfg = settings.get("ollama", {})
        self.host = str(cfg.get("host", "http://127.0.0.1:11434")).rstrip("/")
        self.model = str(cfg.get("model", "qwen2.5:3b"))
        self.timeout = int(cfg.get("timeout_seconds", 90))
        self.startup_wait = int(cfg.get("startup_wait_seconds", 45))
        self.keep_alive = str(cfg.get("keep_alive", "2m"))
        self.unload_after_run = bool(cfg.get("unload_after_run", True))
        self.temperature = float(cfg.get("temperature", 0.15))
        self.num_ctx = int(cfg.get("num_ctx", 4096))

    def is_healthy(self) -> bool:
        """Check if Ollama API is reachable."""
        try:
            resp = requests.get(f"{self.host}/api/tags", timeout=3)
            return resp.status_code == 200
        except Exception:
            return False

    def has_model(self) -> bool:
        """Check if the configured model is available locally."""
        try:
            resp = requests.get(f"{self.host}/api/tags", timeout=5)
            if resp.status_code != 200:
                return False
            models = resp.json().get("models", [])
            names = [m.get("name", "") for m in models]
            return any(n == self.model or n.startswith(f"{self.model}:") for n in names)
        except Exception:
            return False

    def wait_until_ready(self, max_wait_seconds: int | None = None) -> bool:
        """Wait for Ollama to become ready, up to max_wait_seconds."""
        deadline = time.monotonic() + (max_wait_seconds if max_wait_seconds is not None else self.startup_wait)
        while time.monotonic() < deadline:
            if self.is_healthy():
                return True
            time.sleep(2)
        return self.is_healthy()

    def generate_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any] | None:
        """Call Ollama /api/chat in JSON mode and parse the response dict."""
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "format": "json",
            "stream": False,
            "keep_alive": self.keep_alive,
            "options": {
                "temperature": self.temperature,
                "num_ctx": self.num_ctx,
            },
        }
        try:
            resp = requests.post(
                f"{self.host}/api/chat",
                json=payload,
                timeout=self.timeout,
            )
            if resp.status_code != 200:
                logger.warning("Ollama HTTP %s: %s", resp.status_code, resp.text[:200])
                return None
            data = resp.json()
            content = data.get("message", {}).get("content", "")
            if not content:
                return None
            parsed = json.loads(content)
            return parsed if isinstance(parsed, dict) else None
        except (requests.Timeout, requests.RequestException) as exc:
            logger.warning("Ollama request failed: %s", exc)
            return None
        except json.JSONDecodeError as exc:
            logger.warning("Ollama returned invalid JSON: %s", exc)
            return None

    def unload_model(self) -> None:
        """Unload model from RAM immediately after analysis when configured."""
        if not self.unload_after_run:
            return
        try:
            requests.post(
                f"{self.host}/api/generate",
                json={"model": self.model, "prompt": "", "keep_alive": 0, "stream": False},
                timeout=10,
            )
        except Exception:
            pass
