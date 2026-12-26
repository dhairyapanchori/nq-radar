# NQ Radar V5 — Personal AI-Powered Nasdaq-100 Futures Market Intelligence

**NQ Radar V5** is a local-first, autonomous Windows market intelligence system built for E-mini Nasdaq-100 (`NQ`) futures traders. It collects free financial news and market data, reads complete articles locally using **Ollama (`qwen2.5:3b`)** with strict numerical hallucination guardrails, computes dual-horizon fundamental bias, and delivers three concise, single-message briefings every US trading day via Telegram.

## Why NQ Radar Was Created
Retail futures traders often face noisy headline feeds, paywalled summaries, or cloud-AI subscriptions. NQ Radar V5 automates morning and pre-market fundamental prep 100% locally on a standard Windows laptop—with zero paid API keys, strict factual guardrails, and independent Windows Task Scheduler execution.

## Main Features
- **3 Daily US Trading Briefings** (`America/New_York`, DST-aware) in a **compact, scannable December 11 format** (no mid-sentence truncation, no trimming notices):
  - `07:00 AM ET` — **THE BIG MORNING BRIEFING** (~250–350 words)
  - `09:00 AM ET` — **FINAL PRE-MARKET UPDATE** (~160–220 words)
  - `10:30 AM ET` — **AFTER-OPEN MARKET REACTION** (~170–230 words)
- **Strict Calendar & Quote Quality**: Past economic releases (`event_dt <= now_et`) are never shown as upcoming; NQ vs QQQ divergences/mismatched sessions are flagged automatically.
- **Local AI (`qwen2.5:3b` via Ollama)**: Interprets full accessible articles concisely with factual guardrails, automatic RAM unloading, and deterministic Python fallback if Ollama is offline.
- **Dual-Horizon Fundamental Bias**: Separate **Today's Session** and **Next 1–3 Sessions** assessments with confidence levels, strongest bullish/bearish factors, and what could change the bias.
- **Separate Cash & CME Futures Holiday Calendars**: Adapts the 10:30 AM report to a Futures Holiday Review when Nasdaq cash stocks are closed but CME Globex NQ futures remain open.
- **Single-Message Telegram Delivery**: Every report stays cleanly within `3,500` characters with anti-duplicate protection (`data/state.json`).
- **Headless Windows Automation**: Runs silently via `pythonw.exe` under Windows Task Scheduler with auto-restart and sleep/wake catch-up.

## System Architecture & Workflow
1. **News Collection (`src/news/collector.py`)**: Polls free primary (Fed, BLS, BEA, SEC, Nasdaq, NVIDIA) and secondary (CNBC, Yahoo Finance, MarketWatch) RSS feeds, ranks NQ relevance, and fetches full article text (flagging blocked/paywalled links).
2. **Market Data (`src/market/collector.py`)**: Fetches `NQ=F`, `QQQ`, `^NDX`, US yields (`^TNX`, `^IRX`), `DX-Y.NYB`, `^VIX`, `GC=F`, `CL=F`, `SOXX`, mega-cap tech leaders, and global indices with explicit ET timestamps and delayed-quote notices.
3. **AI & Guardrails (`src/analysis/`)**: `qwen2.5:3b` generates structured JSON interpretations; `guardrails.py` validates every number against source text + verified quotes; `bias.py` computes multi-factor fundamental bias.
4. **Calendar & Scenarios (`src/calendar/`)**: Tracks upcoming USD macro releases and FOMC dates in both **ET** and **IST** with higher/lower/in-line scenarios, plus CME/Nasdaq holiday rules.
5. **Formatting & Delivery (`src/briefing/`, `src/telegram/`)**: Formats one complete Telegram message (`<= 3,500` chars) and delivers it safely without duplicate resends on ambiguous timeouts.
6. **Independent Scheduler (`scripts/nq_radar_scheduler.py`, `scripts/ollama_service_wrapper.py`)**: Monitors `America/New_York` time, waits for Ollama readiness, prevents duplicate processes via PID locks, and alerts Telegram after repeated failures.

## Known Limitations
- Free `yfinance` market quotes are delayed (not tick-level real-time); delayed quotes are always labeled as such.
- Some publishers block automated article scraping (HTTP 401/403/429); those stories are explicitly marked `[RSS summary only]`.
- Your Windows PC must remain powered on and logged into Windows (screen may be locked) for the local scheduler to run.

## Quick Installation (Reproducible on Any Windows 10/11 PC)
```powershell
git clone https://github.com/dhairyapanchori/nq-radar.git "$env:USERPROFILE\Desktop\NQ-Radar"
cd "$env:USERPROFILE\Desktop\NQ-Radar"
powershell -ExecutionPolicy Bypass -File scripts\install.ps1
.\.venv\Scripts\python.exe scripts\setup_telegram.py
powershell -ExecutionPolicy Bypass -File scripts\install_ollama_service.ps1
powershell -ExecutionPolicy Bypass -File scripts\install_windows_scheduler.ps1
```

## Documentation
- [Architecture](docs/ARCHITECTURE.md)
- [Fresh Windows Installation](docs/INSTALLATION.md)
- [Telegram Bot Setup](docs/TELEGRAM_SETUP.md)
- [Daily Operations & Service Control](docs/OPERATIONS.md)
- [AI & Market Analysis Methodology](docs/AI_AND_MARKET_ANALYSIS.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)
- [Backup & Restore](docs/BACKUP_AND_RESTORE.md)

## Running, Stopping & Testing
```powershell
# Health check & manual dry-run
.\.venv\Scripts\python.exe scripts\run_radar.py --health-check
.\.venv\Scripts\python.exe scripts\run_radar.py --report morning_briefing --dry-run --force

# Run unit & guardrail tests
.\.venv\Scripts\python.exe -m pytest -v

# Check or stop background services
Get-ScheduledTask -TaskName "NQ-Radar-*" | Format-Table TaskName, State
powershell -ExecutionPolicy Bypass -File scripts\uninstall_windows_scheduler.ps1
powershell -ExecutionPolicy Bypass -File scripts\uninstall_ollama_service.ps1
```

## Backup & Restoration
```powershell
powershell -ExecutionPolicy Bypass -File scripts\backup_restore.ps1
```
See [docs/BACKUP_AND_RESTORE.md](docs/BACKUP_AND_RESTORE.md) for full recovery steps.
