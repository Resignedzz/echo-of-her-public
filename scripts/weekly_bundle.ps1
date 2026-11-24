<#
Echo of Her — 每周离线全历史备份 + 每月整树归档

用法：
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\weekly_bundle.ps1
  powershell ... -RepoRoot "F:\echo-of-her" -BackupDir "F:\echo-backups" -KeepBundles 12
  powershell ... -WithTree     # 强制本次同时做整树 zip（默认每月 1-7 号自动做）
#>
param(
  [string]$RepoRoot = (Split-Path -Parent $PSScriptRoot),
  [string]$BackupDir = $(if (Test-Path 'F:\') { 'F:\echo-backups' } else { Join-Path $env:USERPROFILE 'EchoOfHer-Backups' }),
  [int]$KeepBundles = 12,
  [switch]$WithTree
)

$ErrorActionPreference = 'Stop'
if (-not (Test-Path (Join-Path $RepoRoot '.git'))) {
  Write-Host "FAIL: $RepoRoot 不是 git 仓库"
  exit 1
}

$gitDir = Join-Path $BackupDir 'git'
New-Item -ItemType Directory -Force -Path $gitDir | Out-Null

# ── 1. 全历史 bundle（包含所有分支与 tag，可离线 clone）──
$stamp  = Get-Date -Format 'yyyyMMdd'
$bundle = Join-Path $gitDir "eoh-$stamp.bundle"
if (Test-Path $bundle) { Remove-Item $bundle -Force }
git -C $RepoRoot bundle create $bundle --all
if ($LASTEXITCODE -ne 0) { Write-Host "FAIL: git bundle 创建失败"; exit 1 }
git -C $RepoRoot bundle verify $bundle | Out-Null
if ($LASTEXITCODE -ne 0) { Write-Host "FAIL: git bundle 校验失败"; exit 1 }
$mb = (Get-Item $bundle).Length / 1MB
Write-Host ("OK  bundle: {0}  ({1:N1} MB)" -f $bundle, $mb)

# ── 2. bundle 保留：只留最近 KeepBundles 份 ──
$bundles = Get-ChildItem $gitDir -Filter 'eoh-*.bundle' -File | Sort-Object Name -Descending
$bundles | Select-Object -Skip $KeepBundles | ForEach-Object {
  Remove-Item $_.FullName -Force
  Write-Host "  prune $($_.Name)"
}

# ── 3. 整树归档：每月 1-7 号自动做，或 -WithTree 强制 ──
$doTree = $WithTree -or ((Get-Date).Day -le 7)
if ($doTree) {
  $treeDir = Join-Path $BackupDir 'tree'
  $stage   = Join-Path $env:TEMP "eoh-tree-$stamp"
  $zip     = Join-Path $treeDir "eoh-tree-$stamp.zip"
  New-Item -ItemType Directory -Force -Path $treeDir | Out-Null
  if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }

  # 排除可重建的大目录与隐私/运行数据
  $rc = robocopy $RepoRoot $stage /E /NFL /NDL /NJH /NJS /NP /R:1 /W:1 `
    /XD ".git" "node_modules" "dist" "__pycache__" ".pytest_cache" "build-res" "data" "voice_samples" `
    /XF "*.db" "*.db-shm" "*.db-wal" ".env"
  if ($LASTEXITCODE -ge 8) { Write-Host "FAIL: robocopy 失败 ($LASTEXITCODE)"; exit 1 }

  if (Test-Path $zip) { Remove-Item $zip -Force }
  Compress-Archive -Path (Join-Path $stage '*') -DestinationPath $zip -CompressionLevel Optimal
  Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue
  $zmb = (Get-Item $zip).Length / 1MB
  Write-Host ("OK  tree:   {0}  ({1:N1} MB)" -f $zip, $zmb)

  # 整树归档保留最近 6 份
  Get-ChildItem $treeDir -Filter 'eoh-tree-*.zip' -File | Sort-Object Name -Descending |
    Select-Object -Skip 6 | ForEach-Object {
      Remove-Item $_.FullName -Force
      Write-Host "  prune $($_.Name)"
    }
} else {
  Write-Host "跳过整树归档（每月 1-7 号自动执行，或用 -WithTree 强制）"
}
