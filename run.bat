@echo off
chcp 65001 > nul
cd /d "%~dp0"
echo [1/4] Checking Python...
python --version
if errorlevel 1 (echo [ERROR] Python not found. Install Python 3.10+ from python.org and check "Add python.exe to PATH". & pause & exit /b 1)
if not exist ".venv\Scripts\python.exe" (echo [2/4] Creating virtual env... & python -m venv .venv)
call ".venv\Scripts\activate.bat"
echo [3/4] Installing packages (first run takes 1-3 min)...
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 (echo [ERROR] pip install failed. & pause & exit /b 1)
if not exist ".env" copy ".env.example" ".env" > nul
echo.
echo [4/4] Starting server. Open http://localhost:8000 in your browser  (Ctrl+C to stop)
echo.
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
pause
