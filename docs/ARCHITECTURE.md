# System Architecture — NQ Radar V5

NQ Radar V5 is a local-first, modular Python market intelligence pipeline designed to run headlessly on Windows without relying on cloud AI APIs or external orchestrators.

## 1. Component Responsibilities

- **`src/news/collector.py`**: Polls primary (Federal Reserve, BLS, BEA, SEC, Nasdaq, NVIDIA) and secondary (CNBC, Yahoo Finance, MarketWatch) RSS feeds, deduplicates stories, scores NQ relevance, and fetches full accessible article HTML. Explicitly flags paywalled or HTTP-blocked pages.
- **`src/market/collector.py`**: Fetches delayed free quotes via `yfinance` for `NQ=F`, `QQQ`, `^NDX`, US Treasury yields (`^TNX`, `^IRX`), `DX-Y.NYB`, `^VIX`, `GC=F`, `CL=F`, `SOXX`, Nasdaq-100 tech leaders, and global indices. Distinguishes unavailable data (`None`) from `0.0` and attaches ET timestamps.
- **`src/calendar/holidays.py` & `economic.py`**: Maintains separate Nasdaq/NYSE cash-equity and CME Globex NQ futures holiday calendars, plus upcoming USD macro releases and FOMC dates in both `America/New_York` (ET) and `Asia/Kolkata` (IST).
- **`src/analysis/ollama_client.py`**: Communicates with local Ollama (`/api/chat` JSON mode) using `qwen2.5:3b` and unloads the model after each run (`keep_alive: "2m"` + explicit unload).
- **`src/analysis/guardrails.py` & `interpreter.py`**: Validates AI JSON schema and verifies numerical claims against source text and verified market quotes. Rejects hallucinations and falls back to deterministic Python interpretation when Ollama is offline or fails validation.
- **`src/analysis/bias.py`**: Computes dual-horizon fundamental bias (**Today's Session** and **Next 1–3 Sessions**) from yields, VIX, DXY, semiconductors, and weighted macro/tech stories.
- **`src/briefing/formatter.py` & `src/telegram/client.py`**: Formats a single complete Telegram message (`<= 3,500` chars) and delivers it with anti-duplicate state tracking (`data/state.json`) and safe read-timeout handling.

## 2. Data Flow

```text
[RSS Feeds + Article HTML] ──┐
[yfinance Market Quotes]   ──┼──▶ [Local Ollama (qwen2.5:3b) + Guardrails] ──▶ [Bias Engine]
[Economic & CME Calendars] ──┘              │ (fallback if offline)                  │
                                            ▼                                        ▼
                                 [Single-Message Formatter (<=3500 chars)] ◀─────────┘
                                            │
                                            ▼
                                 [Telegram Bot API + data/state.json]
```

## 3. Scheduler Architecture

Two independent Windows Task Scheduler tasks launch at user logon via `pythonw.exe` (zero terminal popups):
1. **`NQ-Radar-Ollama-Service`** (`scripts/ollama_service_wrapper.py`): Supervises `ollama serve`, restarts on crash, and holds a PID lock (`data/ollama_service.lock`).
2. **`NQ-Radar-Standalone-Scheduler`** (`scripts/nq_radar_scheduler.py`): Polls the DST-aware `America/New_York` clock every 20 seconds, waits for Ollama readiness, dispatches `07:00`, `09:00`, and `10:30` ET Mon–Fri reports (with sleep/wake catch-up), prevents duplicate delivery, and sends Telegram health alerts after repeated failures.
