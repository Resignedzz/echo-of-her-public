@echo off
cd /d F:\echo-of-her

:: 启动 FastAPI 后端（源码目录）
echo Starting Echo of Her server...
start /b E:\python\python.exe -m uvicorn src.server:app --port 17580

:: 等 3 秒让服务就绪
timeout /t 3 /nobreak >nul

:: 启动 Electron（开发模式，读源码目录）
echo Starting Electron...
cd electron-app
npx electron .
