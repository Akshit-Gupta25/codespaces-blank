@echo off
setlocal
if not exist .venv\Scripts\python.exe (
  echo Python virtual environment not found.
  echo First run: py -3.12 -m venv .venv
  echo Then: .venv\Scripts\python.exe -m pip install -r requirements.txt
  pause
  exit /b 1
)
if not exist logs mkdir logs
echo Starting AURA with Uvicorn access and application logging enabled...
echo Text logs : logs\aura.log
echo JSON logs : logs\aura.jsonl
echo Press Ctrl+C to stop the server.
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --log-level info --access-log
if errorlevel 1 (
  echo.
  echo AURA stopped with an error. Check logs\aura.log and logs\aura.jsonl.
  pause
)
endlocal
