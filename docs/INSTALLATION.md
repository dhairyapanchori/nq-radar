# Fresh Windows Installation Guide

## Prerequisites
- **OS**: Windows 10 or Windows 11 (64-bit)
- **RAM**: 16 GB recommended (8 GB minimum with deterministic fallback or smaller context)
- **Python**: Python 3.11+ (`python` in PATH)
- **Ollama**: Official Windows build from https://ollama.com/download/windows
- **Git**: Git for Windows

## Step-by-Step Setup

1. **Clone the repository**:
   ```powershell
   cd "$env:USERPROFILE\Desktop"
   git clone https://github.com/dhairyapanchori/nq-radar.git NQ-Radar
   cd NQ-Radar
   ```

2. **Run the automated installer**:
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\install.ps1
   ```
   This creates `.venv`, installs `requirements.txt`, pulls `qwen2.5:3b`, and runs `pytest`.

3. **Configure your Telegram bot**:
   ```powershell
   .\.venv\Scripts\python.exe scripts\setup_telegram.py
   ```
   See [TELEGRAM_SETUP.md](TELEGRAM_SETUP.md) for BotFather steps.

4. **Register Windows background services**:
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\install_ollama_service.ps1
   powershell -ExecutionPolicy Bypass -File scripts\install_windows_scheduler.ps1
   ```

5. **Verify health**:
   ```powershell
   .\.venv\Scripts\python.exe scripts\run_radar.py --health-check
   .\.venv\Scripts\python.exe scripts\run_radar.py --report morning_briefing --dry-run --force
   ```
