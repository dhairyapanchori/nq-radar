"""Secure interactive Telegram setup wizard for @Dhairya_NQ_Radar_Bot.

- Accepts BotFather token via hidden terminal input (getpass).
- Never prints or exposes the token.
- Auto-discovers Chat ID when the user sends /start to the bot.
- Validates connection, saves to .env, and sends exactly ONE test message.
"""

from __future__ import annotations

import getpass
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.telegram.client import TelegramClient, TelegramDeliveryError  # noqa: E402


def _print_botfather_recovery_guide() -> None:
    print(
        "\n--- How to Retrieve or Regenerate Your Bot Token via @BotFather ---\n"
        "1. Open Telegram and search for @BotFather (verified blue checkmark).\n"
        "2. Send /mybots and select @Dhairya_NQ_Radar_Bot.\n"
        "3. Tap 'API Token' to view your existing token.\n"
        "4. If the old token was compromised or you want a fresh one, tap 'Revoke current token'.\n"
        "5. Re-run this wizard and paste the token at the hidden prompt.\n"
    )


def _write_env_file(env_path: Path, token: str, chat_id: str, bot_username: str) -> None:
    existing_lines: list[str] = []
    if env_path.exists():
        existing_lines = env_path.read_text(encoding="utf-8").splitlines()

    updates = {
        "TELEGRAM_BOT_TOKEN": token,
        "TELEGRAM_CHAT_ID": chat_id,
        "TELEGRAM_BOT_USERNAME": bot_username,
    }
    seen_keys: set[str] = set()
    new_lines: list[str] = []

    for line in existing_lines:
        stripped = line.strip()
        if "=" in stripped and not stripped.startswith("#"):
            k = stripped.split("=", 1)[0].strip()
            if k in updates:
                new_lines.append(f"{k}={updates[k]}")
                seen_keys.add(k)
                continue
        new_lines.append(line)

    for k, v in updates.items():
        if k not in seen_keys:
            new_lines.append(f"{k}={v}")

    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def main() -> int:
    print("=" * 60)
    print("NQ Radar V5 — Secure Telegram Setup Wizard")
    print("Target Bot: @Dhairya_NQ_Radar_Bot")
    print("=" * 60)
    print("If you don't have your token handy, press Enter with empty input for recovery instructions.\n")

    token = getpass.getpass("Paste your BotFather token (hidden input): ").strip()
    if not token:
        _print_botfather_recovery_guide()
        return 1

    client = TelegramClient(token=token)
    try:
        me = client.get_me()
    except TelegramDeliveryError as exc:
        print(f"\n[ERROR] Could not validate bot token: {exc}")
        _print_botfather_recovery_guide()
        return 1

    bot_username = me.get("username", "Dhairya_NQ_Radar_Bot")
    print(f"\n[OK] Connected to bot: @{bot_username} (id={me.get('id')})")
    print(f"\nNow open Telegram, find @{bot_username}, and send /start to it.")
    print("Waiting up to 120 seconds for /start...")

    offset: int | None = None
    discovered_chat_id: str | None = None
    deadline = time.monotonic() + 120

    while time.monotonic() < deadline:
        try:
            updates = client.get_updates(offset=offset, timeout=5)
            for upd in updates:
                offset = int(upd["update_id"]) + 1
                msg = upd.get("message") or upd.get("edited_message") or {}
                text = (msg.get("text") or "").strip()
                chat = msg.get("chat") or {}
                if chat.get("id") and ("/start" in text.lower() or text):
                    discovered_chat_id = str(chat["id"])
                    break
            if discovered_chat_id:
                break
        except Exception as exc:
            print(f"[WARN] Polling error: {exc}")
            time.sleep(2)

    if not discovered_chat_id:
        print("\n[ERROR] Timed out waiting for /start. Please re-run this script and send /start to the bot.")
        return 1

    print(f"[OK] Discovered Chat ID: {discovered_chat_id}")

    env_path = PROJECT_ROOT / ".env"
    _write_env_file(env_path, token=token, chat_id=discovered_chat_id, bot_username=bot_username)
    print(f"[OK] Credentials saved securely to {env_path}")

    # Send exactly ONE test message
    client.chat_id = discovered_chat_id
    test_msg = (
        "🌎 NQ RADAR V5 — TELEGRAM CONNECTED\n\n"
        f"Bot: @{bot_username}\n"
        "Status: Setup verified and credentials stored locally.\n"
        "Scheduled US Trading Day Reports (ET):\n"
        "• 07:00 AM ET — Big Morning Briefing\n"
        "• 09:00 AM ET — Final Pre-Market Update\n"
        "• 10:30 AM ET — After-Open Market Reaction"
    )
    msg_id = client.send_message(test_msg)
    print(f"[OK] One test message sent (message_id={msg_id}). Setup complete!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
