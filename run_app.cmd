@echo off
cd /d "%~dp0"
"C:\Users\Saidus\Documents\Personal Codex\Signals and System\.venv-censorly\Scripts\python.exe" -m uvicorn app:app --host 0.0.0.0 --port 8010
