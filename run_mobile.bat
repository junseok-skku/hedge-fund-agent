@echo off
chcp 65001 > nul
cd /d "%~dp0"
REM Phone access on the same Wi-Fi. Set DASH_PASSWORD in .env first!
if not exist ".venv\Scripts\python.exe" (echo Run run.bat once first. & pause & exit /b 1)
call ".venv\Scripts\activate.bat"
findstr /b /c:"DASH_PASSWORD=" .env | findstr /v /x /c:"DASH_PASSWORD=" > nul
if errorlevel 1 (echo [ERROR] Set DASH_PASSWORD=yourpassword in .env first. & pause & exit /b 1)
echo.
echo On your phone (same Wi-Fi), open:  http://YOUR-PC-IP:8000
echo Your PC IP address(es):
for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /c:"IPv4"') do echo    %%a
echo Login: any username + DASH_PASSWORD
echo.
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
pause
