@echo off
chcp 65001 >nul 2>nul
title Echo of Her
cd /d F:\echo-of-her

echo [1/2] Starting backend server...
start "" /b E:\python\python.exe -m uvicorn src.server:app --host 127.0.0.1 --port 17580
timeout /t 4 /nobreak >nul

echo [2/2] Starting Electron...
cd electron-app
call npx electron .
