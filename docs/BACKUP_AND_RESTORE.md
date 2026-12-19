# Backup and Restore Guide

## 1. Creating a Clean Backup (Secrets Excluded)
Run the backup script from the project root:
```powershell
powershell -ExecutionPolicy Bypass -File scripts\backup_restore.ps1
```
This creates a timestamped ZIP archive in `backups\` containing source code, configs, docs, scripts, and tests — while automatically excluding `.env`, `.venv`, `logs/`, and `__pycache__/`.

## 2. Preserving Local Credentials Safely
- Store your `.env` (or BotFather token) in a password manager. Never upload `.env` to public GitHub or unencrypted cloud shares.

## 3. Restoring on a Newly Formatted Windows PC
1. Clone or extract the backup into `Desktop\NQ-Radar`.
2. Run `powershell -ExecutionPolicy Bypass -File scripts\install.ps1`.
3. Run `.\.venv\Scripts\python.exe scripts\setup_telegram.py` (or restore your `.env`).
4. Register the Windows background services:
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\install_ollama_service.ps1
   powershell -ExecutionPolicy Bypass -File scripts\install_windows_scheduler.ps1
   ```
