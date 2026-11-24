@echo off
setlocal
cd /d "%~dp0"

rem Echo of Her - rebuild and package
rem Usage: rebuild.bat [--skip-runtime]

set SKIP_RUNTIME=0
if /I "%~1"=="--skip-runtime" set SKIP_RUNTIME=1

echo.
echo  ==========================================
echo    Echo of Her  -  Rebuild ^& Package
echo  ==========================================
echo.

if "%SKIP_RUNTIME%"=="0" (
  echo  [1/5] Building embedded Python runtime...
  powershell -NoProfile -ExecutionPolicy Bypass -File "electron-app\build_runtime.ps1"
  if errorlevel 1 (
    echo  X runtime build failed
    exit /b 1
  )
  echo  [2/5] Trimming runtime...
  python "electron-app\trim_runtime.py"
  if errorlevel 1 (
    echo  X runtime trim failed
    exit /b 1
  )
) else (
  echo  [1/5] Skip runtime build
  echo  [2/5] Skip runtime trim
)

if exist "electron-app\dist" (
  echo  [3/5] Cleaning dist...
  rmdir /s /q "electron-app\dist"
) else (
  echo  [3/5] No dist to clean
)

echo  [4/5] npm install ^&^& electron-builder --win nsis ...
cd electron-app
call npm install
if errorlevel 1 (
  echo  X npm install failed, check network
  exit /b 1
)
call npm run build
if errorlevel 1 (
  echo  X build failed
  exit /b 1
)

echo  [5/5] Artifacts:
for %%f in ("dist\EchoOfHer-Setup-*.exe") do echo    %%~nxf  --  %%~zf bytes
powershell -NoProfile -ExecutionPolicy Bypass -File "smoke_test_packaged.ps1"
if errorlevel 1 (
  echo  X smoke test failed, do not publish
  exit /b 1
)

echo.
echo  OK: package and smoke test passed
