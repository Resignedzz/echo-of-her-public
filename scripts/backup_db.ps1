<#
Echo of Her — 数据库每日备份（SQLite 在线备份，不复制写一半的库）

用法：
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\backup_db.ps1
  powershell ... -RepoRoot "F:\echo-of-her" -BackupDir "F:\echo-backups\db" -KeepDays 14 -KeepMonths 12
#>
param(
  [string]$RepoRoot = (Split-Path -Parent $PSScriptRoot),
  [string]$BackupDir = $(if (Test-Path 'F:\') { 'F:\echo-backups\db' } else { Join-Path $env:USERPROFILE 'EchoOfHer-Backups\db' }),
  [int]$KeepDays = 14,
  [int]$KeepMonths = 12
)

$ErrorActionPreference = 'Stop'
$db = Join-Path $RepoRoot 'echo.db'
if (-not (Test-Path $db)) {
  Write-Host "跳过：找不到 echo.db（$db）"
  exit 0
}

New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
$stamp  = Get-Date -Format 'yyyyMMdd'
$target = Join-Path $BackupDir "echo-$stamp.db"
if (Test-Path $target) { Remove-Item $target -Force }

# VACUUM INTO 是 SQLite 官方在线备份方式，能拿到一致快照
$code = @'
import sqlite3, sys
src, dst = sys.argv[1], sys.argv[2]
con = sqlite3.connect(src)
try:
    con.execute("VACUUM INTO ?", (dst,))
finally:
    con.close()
print("ok")
'@
$code | & python - $db $target
if ($LASTEXITCODE -ne 0 -or -not (Test-Path $target)) {
  Write-Host "FAIL: 备份失败（退出码 $LASTEXITCODE）"
  exit 1
}
$size = (Get-Item $target).Length / 1MB
Write-Host ("OK  {0}  ({1:N1} MB)" -f $target, $size)

# ── 保留策略：最近 KeepDays 天全留；更早的每月留最早一份；超过 KeepMonths 个月删除 ──
$items = @()
foreach ($f in Get-ChildItem $BackupDir -Filter 'echo-*.db' -File) {
  if ($f.Name -match '^echo-(\d{4})(\d{2})(\d{2})\.db$') {
    $d = [datetime]::ParseExact("$($matches[1])-$($matches[2])-$($matches[3])", 'yyyy-MM-dd', $null)
    $items += [pscustomobject]@{ File = $f; Date = $d }
  }
}
$cutoff      = (Get-Date).Date.AddDays(-$KeepDays)
$monthCutoff = (Get-Date).Date.AddMonths(-$KeepMonths)
$keepMonthly = @{}
foreach ($it in ($items | Where-Object { $_.Date -lt $cutoff -and $_.Date -ge $monthCutoff } | Sort-Object Date)) {
  $key = $it.Date.ToString('yyyy-MM')
  if (-not $keepMonthly.ContainsKey($key)) { $keepMonthly[$key] = $it.File.Name }
}
foreach ($it in $items) {
  $keep = ($it.Date -ge $cutoff) -or $keepMonthly.ContainsValue($it.File.Name)
  if (-not $keep) {
    Remove-Item $it.File.FullName -Force
    Write-Host "  prune $($it.File.Name)"
  }
}
Write-Host "保留 $((Get-ChildItem $BackupDir -Filter 'echo-*.db' -File).Count) 份备份"
