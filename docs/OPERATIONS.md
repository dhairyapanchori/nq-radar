# Daily Operations Guide

## 1. Daily US Trading Schedule (`America/New_York`, DST-aware)
- **07:00 AM ET** — **THE BIG MORNING BRIEFING** (~250–350 words, 2–3 min read): Overall mood, max 3 overnight/previous-session developments with short source links, global/cross-asset snapshot, strictly upcoming economic calendar (ET & IST), and final bias summary.
- **09:00 AM ET** — **FINAL PRE-MARKET UPDATE** (~160–220 words, 1–2 min read): Only what changed since the morning report, pre-market conditions, strictly upcoming catalysts, opening bell outlook, and final bias summary.
- **10:30 AM ET** — **AFTER-OPEN MARKET REACTION** (~170–230 words, 1–2 min read): Compact first-hour review — initial bias vs first-hour NQ move (points & %), tech leaders/laggards, 10Y yield/VIX/DXY changes, session outlook & upcoming catalysts, and final bias summary (or Futures Holiday Review when cash equities are closed).

> **Note**: Your Windows PC must remain powered on and logged into your Windows account (screen may be locked) for the local scheduler to run.

## 2. Monitoring the Two Windows Services
```powershell
Get-ScheduledTask -TaskName "NQ-Radar-*" | Format-Table TaskName, State
.\.venv\Scripts\python.exe scripts\run_radar.py --health-check
```
Logs are written in UTF-8 to:
- `logs\scheduler.log` — Scheduler heartbeats, slot dispatches, catch-ups, errors
- `logs\ollama_service.log` — Headless Ollama supervision & restarts
- `logs\nq_radar.log` — Report generation, news/market warnings, Telegram delivery

## 3. Starting, Stopping & Restarting
```powershell
# Restart both services
Stop-ScheduledTask -TaskName "NQ-Radar-Ollama-Service","NQ-Radar-Standalone-Scheduler"
Start-ScheduledTask -TaskName "NQ-Radar-Ollama-Service","NQ-Radar-Standalone-Scheduler"

# Uninstall services
powershell -ExecutionPolicy Bypass -File scripts\uninstall_windows_scheduler.ps1
powershell -ExecutionPolicy Bypass -File scripts\uninstall_ollama_service.ps1
```
