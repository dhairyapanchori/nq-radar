"""Safe Telegram Bot API client with anti-duplicate timeout handling."""

from __future__ import annotations

import logging
import os
import time
from typing import Any

import requests

logger = logging.getLogger(__name__)


class TelegramDeliveryError(RuntimeError):
    """Raised when Telegram message delivery fails definitively."""


class TelegramClient:
    """Minimal, reliable Telegram Bot API client."""

    BASE_URL = "https://api.telegram.org"

    def __init__(
        self,
        token: str | None = None,
        chat_id: str | None = None,
        timeout: int = 20,
    ) -> None:
        self.token = (token or os.getenv("TELEGRAM_BOT_TOKEN", "")).strip()
        self.chat_id = (chat_id or os.getenv("TELEGRAM_CHAT_ID", "")).strip()
        self.timeout = timeout

    def is_configured(self) -> bool:
        return bool(self.token and self.chat_id)

    def _url(self, method: str) -> str:
        return f"{self.BASE_URL}/bot{self.token}/{method}"

    def get_me(self) -> dict[str, Any]:
        resp = requests.get(self._url("getMe"), timeout=self.timeout)
        data = resp.json()
        if not resp.ok or not data.get("ok"):
            raise TelegramDeliveryError(f"getMe failed: {data.get('description', resp.status_code)}")
        return data["result"]

    def get_updates(self, offset: int | None = None, timeout: int = 10) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"timeout": timeout}
        if offset is not None:
            params["offset"] = offset
        resp = requests.get(self._url("getUpdates"), params=params, timeout=timeout + 5)
        data = resp.json()
        if not resp.ok or not data.get("ok"):
            raise TelegramDeliveryError(f"getUpdates failed: {data.get('description', resp.status_code)}")
        return data.get("result", [])

    def send_message(self, text: str, max_retries: int = 2) -> int | None:
        """
        Send a single Telegram message.
        IMPORTANT: Never blindly resends after a ReadTimeout (ambiguous delivery).
        """
        if not self.is_configured():
            raise TelegramDeliveryError("TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID is not configured.")

        if len(text) > 4096:
            text = text[:4060] + "\n[Truncated]"

        payload = {
            "chat_id": self.chat_id,
            "text": text,
            "disable_web_page_preview": True,
        }

        last_err: Exception | None = None
        for attempt in range(max_retries + 1):
            try:
                resp = requests.post(self._url("sendMessage"), json=payload, timeout=self.timeout)
                data = resp.json()
                if resp.ok and data.get("ok"):
                    return int(data["result"]["message_id"])
                if resp.status_code in (429, 500, 502, 503, 504) and attempt < max_retries:
                    retry_after = int(data.get("parameters", {}).get("retry_after", 3))
                    time.sleep(min(retry_after, 10))
                    continue
                raise TelegramDeliveryError(f"Telegram API error {resp.status_code}: {data.get('description')}")
            except requests.ReadTimeout as exc:
                # Ambiguous timeout: Telegram may have already received and delivered the message!
                # Do NOT resend to prevent duplicate delivery.
                logger.error("Ambiguous Telegram ReadTimeout (not retrying to avoid duplicate): %s", exc)
                return None
            except (requests.ConnectionError, requests.ConnectTimeout) as exc:
                last_err = exc
                if attempt < max_retries:
                    time.sleep(2 * (attempt + 1))
                    continue
                raise TelegramDeliveryError(f"Telegram connection failed: {exc}") from exc

        raise TelegramDeliveryError(f"Telegram send failed: {last_err}")
