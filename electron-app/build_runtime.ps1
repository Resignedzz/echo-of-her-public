# 重建 Echo of Her 内置便携 Python runtime（产物：electron-app/build-res/runtime/python）
# 用法：powershell -ExecutionPolicy Bypass -File electron-app\build_runtime.ps1 [-PythonSrc E:\python]
param(
  [string]$PythonSrc = 'E:\python'
)
$ErrorActionPreference = 'Continue'

$appDir = $PSScriptRoot
$repo   = Split-Path -Parent $appDir
$dst    = Join-Path $appDir 'build-res\runtime\python'
$req    = Join-Path $repo 'requirements.txt'

if (-not (Test-Path (Join-Path $PythonSrc 'python.exe'))) {
  Write-Host "✗ 找不到 Python 解释器：$PythonSrc\python.exe" -ForegroundColor Red
  Write-Host "  用 -PythonSrc 指定一个可用的 Python 安装目录" -ForegroundColor Yellow
  exit 1
}

Write-Host "=== 1. 清空旧 runtime ===" -ForegroundColor Cyan
if (Test-Path $dst) { Remove-Item $dst -Recurse -Force -ErrorAction SilentlyContinue }
New-Item -ItemType Directory -Force -Path $dst | Out-Null

Write-Host "`n=== 2. 复制解释器 + 标准库（排除 Doc/include/libs/tcl/site-packages/测试库）===" -ForegroundColor Cyan
$rc = robocopy $PythonSrc $dst /E /NFL /NDL /NJH /NJS /NP /R:1 /W:1 `
  /XD "Doc" "include" "libs" "tcl" "__pycache__" `
      "$($PythonSrc)\Lib\site-packages" "$($PythonSrc)\Lib\test" "$($PythonSrc)\Lib\idlelib" `
      "$($PythonSrc)\Lib\tkinter" "$($PythonSrc)\Lib\ensurepip" "$($PythonSrc)\Scripts" `
  /XF "*.pdb"
Write-Host "  robocopy exit=$($LASTEXITCODE) (0-7 为成功)"

Write-Host "`n=== 3. 校验解释器基础文件 ===" -ForegroundColor Cyan
foreach ($f in @('python.exe','pythonw.exe','python3.dll','vcruntime140.dll','vcruntime140_1.dll','Lib\os.py','Lib\encodings\__init__.py','Lib\sqlite3\__init__.py')) {
  Write-Host ("  {0,-38} {1}" -f $f, (Test-Path (Join-Path $dst $f)))
}
Write-Host ("  DLLs\_ssl.pyd                        {0}" -f (Test-Path (Join-Path $dst 'DLLs\_ssl.pyd')))
Write-Host ("  DLLs\_sqlite3.pyd                    {0}" -f (Test-Path (Join-Path $dst 'DLLs\_sqlite3.pyd')))

Write-Host "`n=== 4. 按 requirements.txt 安装依赖（--target 隔离安装）===" -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path (Join-Path $dst 'Lib\site-packages') | Out-Null
& (Join-Path $PythonSrc 'python.exe') -m pip install -r $req python-multipart --target (Join-Path $dst 'Lib\site-packages') --upgrade --no-warn-script-location -i https://pypi.tuna.tsinghua.edu.cn/simple 2>&1 | Select-Object -Last 25

Write-Host "`n=== 5. 真·隔离测试（PATH 只留 runtime，-I 忽略 PYTHON* 环境）===" -ForegroundColor Cyan
$oldPath = $env:PATH
$env:PATH = "$dst;C:\Windows\System32;C:\Windows"
$env:PYTHONHOME = $null
$env:PYTHONPATH = $null
$test = @'
import sys
print("prefix:", sys.prefix)
print("path[1:4]:", sys.path[1:4])
mods = ["fastapi","uvicorn","edge_tts","aiohttp","numpy","cv2","faster_whisper","multipart","starlette","pydantic"]
bad = []
for m in mods:
    try:
        __import__(m)
        print("  ok:", m)
    except Exception as e:
        bad.append(f"{m}: {e}")
        print("  FAIL:", m, e)
print("RESULT:", "ALL OK" if not bad else f"{len(bad)} FAILED")
'@
$tmp = Join-Path $env:TEMP 'eoh_isolated_test.py'
Set-Content -Path $tmp -Value $test -Encoding UTF8
& (Join-Path $dst 'python.exe') -I $tmp

Write-Host "`n=== 6. 服务器模块导入测试 ===" -ForegroundColor Cyan
Push-Location $repo
& (Join-Path $dst 'python.exe') -I -c "import src.server; print('src.server OK')"
Pop-Location
$env:PATH = $oldPath

Write-Host "`n=== 7. 最终大小 ===" -ForegroundColor Cyan
$sz = (Get-ChildItem $dst -Recurse -File -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum
Write-Host ("  runtime: {0:N0} MB" -f ($sz/1MB))
