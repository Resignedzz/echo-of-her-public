@echo off
chcp 65001 >nul
title Echo of Her
cd /d "F:\echo-of-her\electron-app"

echo.
echo  === Echo of Her ===
echo.
echo  Python:
where python 2>nul
echo.
echo  Starting Electron...
echo  (Terminal stays open until app closes)
echo.

start /wait "" node_modules\electron\dist\electron.exe .

echo.
echo  === Echo of Her exited ===
pause
