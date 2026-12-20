@echo off
rem Starts the web app on http://localhost:8000 (only reachable from this laptop;
rem the tunnel publishes it). Used by the Windows auto-start task; you can also
rem double-click it. Output goes to .local\server.log (no email bodies or tokens).
cd /d "%~dp0.."
if not exist ".local" mkdir ".local"
".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000 >> ".local\server.log" 2>&1
