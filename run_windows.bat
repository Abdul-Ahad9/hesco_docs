@echo off
cd /d "%~dp0"
if not exist .venv python -m venv .venv
echo Checking the installation...
.venv\Scripts\python -m pip install -q -r requirements.txt
if not exist .env copy .env.example .env
start "" cmd /c "timeout /t 4 >nul & start http://localhost:8501"
.venv\Scripts\python -m uvicorn server:app --port 8501
pause
