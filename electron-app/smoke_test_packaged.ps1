# 打包产物冒烟测试：启动 win-unpacked，探测后端与静态资源，然后关闭
$ErrorActionPreference = 'Continue'
$exe = Join-Path $PSScriptRoot 'dist\win-unpacked\Echo of Her.exe'
if (-not (Test-Path $exe)) { Write-Host "FAIL: exe not found: $exe"; exit 1 }

$bootLogs = @(
  (Join-Path $env:APPDATA 'echo-of-her\echo-boot.log'),
  (Join-Path $env:APPDATA 'Echo of Her\echo-boot.log')
)
$bootLog = $bootLogs | Where-Object { Test-Path $_ } | Select-Object -First 1
if ($bootLog) { Remove-Item $bootLog -Force -ErrorAction SilentlyContinue }

Write-Host "=== cleanup stale processes ==="
Get-Process -Name 'Echo of Her' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Get-Process -Name 'python' -ErrorAction SilentlyContinue | Where-Object { $_.Path -like '*runtime*python*' } | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 2

Write-Host "=== launch packaged app ==="
$p = Start-Process -FilePath $exe -PassThru
Write-Host "  pid=$($p.Id)"

Write-Host "=== wait for backend (max 180s) ==="
$ok = $false
$port = $null
for ($i = 0; $i -lt 60; $i++) {
  Start-Sleep -Seconds 3
  if ($p.HasExited) { Write-Host "  app exited, code=$($p.ExitCode)"; break }
  foreach ($cand in 17580..17592) {
    try {
      $r = Invoke-WebRequest -Uri "http://127.0.0.1:$cand/api/llm" -UseBasicParsing -TimeoutSec 2
      if ($r.StatusCode -eq 200) { $ok = $true; $port = $cand; break }
    } catch {}
  }
  if ($ok) { break }
  if ($i % 5 -eq 4) { Write-Host "  ... waiting $([int](($i+1)*3))s" }
}

$failed = 0
if ($ok) {
  Write-Host ""
  Write-Host "PASS: backend ready on port $port"
  foreach ($ep in @('/api/llm','/api/thought-metrics','/api/skills','/api/emotion','/api/persona-growth')) {
    try {
      $x = Invoke-WebRequest -Uri "http://127.0.0.1:$port$ep" -UseBasicParsing -TimeoutSec 10
      $body = $x.Content
      if ($body.Length -gt 140) { $body = $body.Substring(0,140) + '...' }
      Write-Host "  $ep -> $($x.StatusCode)  $body"
    } catch { Write-Host "  $ep -> FAIL $($_.Exception.Message)"; $failed++ }
  }
  foreach ($st in @('/web/scene.js','/web/chat.js','/web/lib/three-vrm/three-vrm.module.js','/assets/pet-avatar.jpg','/index.html')) {
    try {
      $x = Invoke-WebRequest -Uri "http://127.0.0.1:$port$st" -UseBasicParsing -TimeoutSec 10
      Write-Host "  $st -> $($x.StatusCode) ($([math]::Round($x.RawContentLength/1KB)) KB)"
    } catch { Write-Host "  $st -> FAIL $($_.Exception.Message)"; $failed++ }
  }
} else {
  Write-Host ""
  Write-Host "FAIL: backend not ready"
  $failed++
  $log = $bootLogs | Where-Object { Test-Path $_ } | Select-Object -First 1
  if ($log) { Write-Host "--- echo-boot.log tail ---"; Get-Content $log -Tail 30 } else { Write-Host "  no boot log at $($bootLogs[0])" }
}

Write-Host ""
Write-Host "=== shutdown ==="
Get-Process -Name 'Echo of Her' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Get-Process -Name 'python' -ErrorAction SilentlyContinue | Where-Object { $_.Path -like '*runtime*python*' } | Stop-Process -Force -ErrorAction SilentlyContinue
Write-Host "  done"

if ($failed -gt 0) { exit 1 }
Write-Host "SMOKE PASS"
