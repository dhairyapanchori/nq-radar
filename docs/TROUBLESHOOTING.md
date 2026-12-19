# Troubleshooting Guide

## Ollama Server Failures
- Check `logs\ollama_service.log` and run `ollama list`.
- Restart the task: `Restart-ScheduledTask` via `Stop-ScheduledTask` / `Start-ScheduledTask` on `NQ-Radar-Ollama-Service`.
- Even if Ollama is offline, `run_radar.py` automatically falls back to the deterministic Python analyzer so reports still deliver.

## Model Download Errors
- If `ollama pull qwen2.5:3b` fails due to a transient DNS/network drop, re-run `ollama pull qwen2.5:3b` — Ollama automatically resumes partial layer downloads.

## Telegram Authentication Errors
- Verify `.env` exists in the project root with `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`.
- If the token was revoked, re-run `.\.venv\Scripts\python.exe scripts\setup_telegram.py`.

## Unicode Encoding Errors on Windows
- All Python file I/O, logging, and subprocesses use explicit `encoding="utf-8"` and `PYTHONUTF8=1`. If running manually in older PowerShell, run `$env:PYTHONUTF8 = "1"`.

## Windows Task Scheduler Failures
- Verify tasks point to the current project path:
  `Get-ScheduledTask -TaskName "NQ-Radar-*" | Select-Object TaskName, State, @{N="Args";E={$_.Actions.Arguments}}`
- Re-run `install_ollama_service.ps1` and `install_windows_scheduler.ps1` if you moved the folder.

## Internet Interruptions & Duplicate Prevention
- `data\state.json` records every delivered `(date, report_type)` slot.
- `TelegramClient.send_message()` never blindly resends on an ambiguous `ReadTimeout`, preventing duplicate messages.

## RAM Limitations
- `qwen2.5:3b` uses ~2.2 GB RAM on CPU/iGPU and unloads automatically after each run (`keep_alive: "2m"` + explicit unload). You can further lower `num_ctx` in `config/settings.yaml` if needed.
