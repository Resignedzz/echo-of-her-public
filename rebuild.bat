@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

rem ═══════════════════════════════════════════════════════
rem  Echo of Her — 一键重打包
rem  用法: rebuild.bat                 （完整：runtime + 依赖 + 打包 + 冒烟）
rem        rebuild.bat --skip-runtime  （复用现有 runtime）
rem  产物: electron-app\dist\EchoOfHer-Setup-1.0.0.exe
rem ═══════════════════════════════════════════════════════

set SKIP_RUNTIME=0
if /I "%~1"=="--skip-runtime" set SKIP_RUNTIME=1

echo.
echo  ==========================================
echo    Echo of Her  -  Rebuild ^& Package
echo  ==========================================
echo.

if "%SKIP_RUNTIME%"=="0" (
  echo  [1/5] 重建内置 Python runtime...
  powershell -NoProfile -ExecutionPolicy Bypass -File "electron-app\build_runtime.ps1"
  if errorlevel 1 (
    echo  X runtime 构建失败
    exit /b 1
  )
  echo  [2/5] 精简 runtime...
  python "electron-app\trim_runtime.py"
  if errorlevel 1 (
    echo  X runtime 精简失败
    exit /b 1
  )
) else (
  echo  [1/5] 跳过 runtime 重建
  echo  [2/5] 跳过 runtime 精简
)

rem 3. 清旧产物
if exist "electron-app\dist" (
  echo  [3/5] 清理旧 dist...
  rmdir /s /q "electron-app\dist"
) else (
  echo  [3/5] 无旧 dist，跳过
)

rem 4. 安装依赖并打包
echo  [4/5] npm install ^&^& electron-builder --win nsis ...
cd electron-app
call npm install
if errorlevel 1 (
  echo  X npm install 失败，检查网络
  exit /b 1
)
call npm run build
if errorlevel 1 (
  echo  X 打包失败
  exit /b 1
)

rem 5. 产物 + 冒烟
echo  [5/5] 产物:
for %%f in ("dist\EchoOfHer-Setup-*.exe") do echo    %%~nxf  --  %%~zf 字节
powershell -NoProfile -ExecutionPolicy Bypass -File "smoke_test_packaged.ps1"
if errorlevel 1 (
  echo  X 冒烟测试失败，不要发布该安装包
  exit /b 1
)

echo.
echo  OK: 打包与冒烟测试通过
pause
