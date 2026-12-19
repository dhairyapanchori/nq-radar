# Telegram Bot Setup Guide

NQ Radar V5 delivers each market briefing as a single Telegram message (`<= 3,500` characters) to your personal chat.

## 1. Create or Retrieve Your Bot Token via `@BotFather`
1. Open Telegram and search for **`@BotFather`** (verified blue checkmark).
2. **New bot**: Send `/newbot`, choose a display name and a username ending in `bot`, and copy the HTTP API token.
3. **Existing bot**: Send `/mybots`, select your bot, and tap **API Token** (or **Revoke current token** if you need a fresh token).

## 2. Run the Secure Setup Wizard
```powershell
cd "$env:USERPROFILE\Desktop\NQ-Radar"
.\.venv\Scripts\python.exe scripts\setup_telegram.py
```
- Paste your BotFather token at the hidden prompt (`getpass` — characters are not echoed).
- Open Telegram and send `/start` to your bot.
- The wizard automatically discovers your `TELEGRAM_CHAT_ID`, writes `.env` locally (never committed to Git), validates the API connection, and sends **one** confirmation test message.

## 3. Security Rules
- Never commit `.env` to Git or share your bot token.
- `.env.example` contains only placeholders (`your_bot_token_here`, `your_chat_id_here`).
