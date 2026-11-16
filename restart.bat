@echo off
chcp 65001 >nul
echo Stopping Echo of Her...
REM Kill by port (more precise than process name)
for /f "tokens=5" %%a in ('netstat -ano ^| findstr :17580 ^| findstr LISTENING') do (
  taskkill /PID %%a /F >nul 2>&1
)
taskkill /IM electron.exe /F >nul 2>&1
timeout /t 1 /nobreak >nul
echo Starting Echo of Her...
cd /d F:\echo-of-her
start "EchoOfHer-Server" /min python -m uvicorn src.server:app --port 17580 --log-level warning
timeout /t 2 /nobreak >nul
cd /d F:\echo-of-her\electron-app
start "EchoOfHer-App" npx electron .
echo Done.
