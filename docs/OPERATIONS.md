# Daily Operations Guide

## 1. Daily US Trading Schedule (`America/New_York`, DST-aware)
- **07:00 AM ET** — **THE BIG MORNING BRIEFING** (2–3 min read): Full macro, overnight Asia/Europe, Fed/rates, yields/DXY/VIX/oil/gold, tech & semis, economic calendar, dual-horizon bias.
- **09:00 AM ET** — **FINAL PRE-MARKET UPDATE** (1–2 min read): What changed since 7 AM, breaking news, pre-market tech movers, opening bell watchpoints.
- **10:30 AM ET** — **AFTER-OPEN MARKET REACTION** (1–2 min read): First-hour NQ reaction, leaders/laggards, confirmation vs divergence vs morning bias (or Futures Holiday Review when cash equities are closed).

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
