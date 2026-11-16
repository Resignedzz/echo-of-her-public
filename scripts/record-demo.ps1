<#
.SYNOPSIS
    Echo of Her 演示视频录制脚本（配合 docs/demo-video-script.md 分镜使用）。

.DESCRIPTION
    - 自动定位 ffmpeg；缺失时可按提示下载到 tools\ffmpeg（约 110MB）
    - 录制全屏画面，可选麦克风收音
    - 按分镜时间轴在控制台提示每个镜头该做什么
    - 录制结束自动保存为 MP4，并输出文件大小

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\scripts\record-demo.ps1

.EXAMPLE
    # 只录画面，不收音（推荐：旁白单独录）
    .\scripts\record-demo.ps1 -DurationSec 210

.EXAMPLE
    # 同时录麦克风（先用 -ListDevices 查设备名）
    .\scripts\record-demo.ps1 -WithAudio -AudioDevice "麦克风 (USB Audio)"
#>
[CmdletBinding()]
param(
    [int]$DurationSec = 210,
    [int]$Fps = 30,
    [string]$Output = "",
    [switch]$WithAudio,
    [string]$AudioDevice = "",
    [switch]$ListDevices,
    [switch]$NoDownload,
    [switch]$Yes,
    [int]$AppPort = 17580
)

$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}
$Host.UI.RawUI.WindowTitle = 'Echo of Her - 演示录制'

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$ToolsDir    = Join-Path $ProjectRoot 'tools\ffmpeg'
if (-not $Output) {
    $Output = Join-Path $ProjectRoot ('docs\demo\demo-raw-{0}.mp4' -f (Get-Date -Format 'yyyyMMdd-HHmmss'))
}

function Write-Step($text) { Write-Host "`n==> $text" -ForegroundColor Cyan }
function Write-Info($text) { Write-Host "    $text" -ForegroundColor Gray }
function Write-Warn($text) { Write-Host "    [注意] $text" -ForegroundColor Yellow }
function Write-Err($text)  { Write-Host "    [错误] $text" -ForegroundColor Red }

function Confirm-Action($question) {
    if ($Yes) { return $true }
    $answer = Read-Host "$question [Y/n]"
    return ($answer -eq '' -or $answer -match '^[Yy]')
}

function Find-FFmpeg {
    $cmd = Get-Command ffmpeg -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    if (Test-Path $ToolsDir) {
        $exe = Get-ChildItem -Path $ToolsDir -Recurse -Filter 'ffmpeg.exe' -ErrorAction SilentlyContinue |
               Select-Object -First 1
        if ($exe) { return $exe.FullName }
    }
    return $null
}

function Install-FFmpeg {
    Write-Step '未找到 ffmpeg，准备下载'
    $url = 'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip'
    $zip = Join-Path $env:TEMP 'ffmpeg-essentials.zip'
    New-Item -ItemType Directory -Path $ToolsDir -Force | Out-Null
    Write-Info '下载地址：' + $url
    Write-Info '文件约 110MB，请保持网络畅通…'
    if (Get-Command curl.exe -ErrorAction SilentlyContinue) {
        & curl.exe -L --fail --retry 2 -o $zip $url
        if ($LASTEXITCODE -ne 0) { throw 'curl 下载失败' }
    } else {
        $oldProgress = $ProgressPreference
        $ProgressPreference = 'SilentlyContinue'
        Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing
        $ProgressPreference = $oldProgress
    }
    Write-Info '解压中…'
    Expand-Archive -LiteralPath $zip -DestinationPath $ToolsDir -Force
    Remove-Item -LiteralPath $zip -Force -ErrorAction SilentlyContinue
    $exe = Get-ChildItem -Path $ToolsDir -Recurse -Filter 'ffmpeg.exe' | Select-Object -First 1
    if (-not $exe) { throw '解压后未找到 ffmpeg.exe' }
    return $exe.FullName
}

function Test-AppPort($port) {
    $client = New-Object Net.Sockets.TcpClient
    try {
        $iar = $client.BeginConnect('127.0.0.1', $port, $null, $null)
        if (-not $iar.AsyncWaitHandle.WaitOne(400)) { return $false }
        $client.EndConnect($iar)
        return $true
    } catch { return $false } finally { $client.Close() }
}

# ── 1. 定位 ffmpeg ───────────────────────────────────────────
$ffmpeg = Find-FFmpeg
if (-not $ffmpeg) {
    if ($NoDownload) {
        Write-Err '未找到 ffmpeg，且已指定 -NoDownload。'
        Write-Info '请安装 ffmpeg 并加入 PATH，或去掉 -NoDownload 允许脚本自动下载。'
        exit 2
    }
    if (-not (Confirm-Action '是否下载 ffmpeg 到 tools\ffmpeg？')) {
        Write-Info '已取消。'
        exit 2
    }
    $ffmpeg = Install-FFmpeg
}

Write-Step '录制环境'
Write-Info ('ffmpeg: ' + $ffmpeg)
$version = (& $ffmpeg -version 2>&1 | Select-Object -First 1)
Write-Info $version

# ── 2. 音频设备 ──────────────────────────────────────────────
if ($ListDevices) {
    Write-Step '可用音频设备（dshow）'
    $deviceText = cmd /c ('"{0}" -hide_banner -list_devices true -f dshow -i dummy 2>&1' -f $ffmpeg)
    $deviceText -split "`r?`n" |
        Where-Object { $_ -match '\(audio\)|Alternative name' } |
        ForEach-Object { Write-Info $_.Trim() }
    Write-Info '用法：-WithAudio -AudioDevice "设备名称"'
    exit 0
}

if ($WithAudio -and -not $AudioDevice) {
    Write-Warn '已开启 -WithAudio 但未指定 -AudioDevice，将只录画面。'
    Write-Info '先运行：.\scripts\record-demo.ps1 -ListDevices'
}

# ── 3. 应用状态检查 ──────────────────────────────────────────
Write-Step '应用状态检查'
if (Test-AppPort $AppPort) {
    Write-Info ("后端端口 $AppPort 已就绪")
} else {
    Write-Warn ("未检测到后端端口 $AppPort。请先运行 启动EchoOfHer.bat，或 start.bat 开发模式。")
    if (-not (Confirm-Action '仍然继续录制？')) { exit 0 }
}

# ── 4. 录制前检查清单 ────────────────────────────────────────
Write-Step '开拍前检查（详见 docs/demo-video-script.md）'
@(
    '桌宠窗口已出现，可拖拽',
    '关闭微信/QQ/邮件通知，开启勿扰模式',
    '桌面壁纸中性，任务栏无敏感图标',
    '设置页 API Key 已打码，聊天记录无隐私',
    '已准备好演示对话与追问句'
) | ForEach-Object { Write-Info ('[ ] ' + $_) }

if (-not (Confirm-Action '检查完毕，开始录制？')) { exit 0 }

# ── 5. 准备输出目录 ──────────────────────────────────────────
$outDir = Split-Path -Parent $Output
New-Item -ItemType Directory -Path $outDir -Force | Out-Null
if (Test-Path $Output) { Remove-Item -LiteralPath $Output -Force }

# ── 6. 倒计时 ────────────────────────────────────────────────
Write-Step '倒计时'
for ($i = 3; $i -ge 1; $i--) {
    Write-Host "    $i ..." -ForegroundColor Yellow
    Start-Sleep -Seconds 1
}

# ── 7. 启动 ffmpeg ───────────────────────────────────────────
$argLine = '-hide_banner -loglevel warning -y -f gdigrab -framerate {0} -i desktop -t {1} -c:v libx264 -preset veryfast -crf 18 -pix_fmt yuv420p' -f $Fps, $DurationSec
if ($WithAudio -and $AudioDevice) {
    $argLine += ' -f dshow -i "audio=' + $AudioDevice + '" -c:a aac -b:a 192k'
}
$argLine += ' "' + $Output + '"'

Write-Step '开始录制'
Write-Info ('画面：全屏 {0}fps，时长 {1:N0} 秒' -f $Fps, $DurationSec)
if ($WithAudio -and $AudioDevice) { Write-Info ('音频：' + $AudioDevice) } else { Write-Info '音频：无（建议旁白后期单独录制）' }
Write-Info ('输出：' + $Output)
Write-Warn '录制中按 Ctrl+C 可提前结束（ffmpeg 会尝试正常封装）。'

$proc = Start-Process -FilePath $ffmpeg -ArgumentList $argLine -PassThru -NoNewWindow

# ── 8. 按分镜时间轴提示 ──────────────────────────────────────
$scenes = @(
    @{ At = 0;   Text = '镜头1 冷开场：桌宠呼吸 → 点击「打招呼」' },
    @{ At = 15;  Text = '镜头2 对话：输入「今天有点累，陪我聊会儿」→ 展示流式回复与语音' },
    @{ At = 50;  Text = '镜头3 记忆：打开「记忆」页 → 高亮事实 → 回对话追问「我下周三要干嘛？」' },
    @{ At = 80;  Text = '镜头4 技能：发起调研任务 → 展示 5 维验证、成长进度与进化路径' },
    @{ At = 115; Text = '镜头5 人格：展示 6 维人格、关系阶段与亲密度成长' },
    @{ At = 145; Text = '镜头6 桌宠：切换发色/衣服/肤色 → 换姿态 → 打开天气 → 拖动窗口' },
    @{ At = 170; Text = '镜头7 工程：设置页 → 语音试听 → 展示 LLM 降级状态与本地数据' },
    @{ At = 195; Text = '镜头8 收尾：回到桌宠做「挥手」→ 定格，准备口播 Slogan' }
)

$clock = [Diagnostics.Stopwatch]::StartNew()
$next = 0
Write-Host ''
while (-not $proc.HasExited) {
    $elapsed = [int]$clock.Elapsed.TotalSeconds
    while ($next -lt $scenes.Count -and $scenes[$next].At -le $elapsed) {
        if ($next -gt 0) { Write-Host '' }
        Write-Host ('[{0:mm\:ss}] {1}' -f [TimeSpan]::FromSeconds($elapsed), $scenes[$next].Text) -ForegroundColor Green
        $next++
    }
    Start-Sleep -Milliseconds 250
    try { $proc.Refresh() } catch {}
}
$clock.Stop()

# ── 9. 结果检查 ──────────────────────────────────────────────
Write-Host ''
Write-Step '录制结束'
if ($proc.ExitCode -ne 0) {
    Write-Warn ('ffmpeg 退出码：' + $proc.ExitCode + '（若提前 Ctrl+C，通常仍已正常封装）')
}

if (Test-Path $Output) {
    $file = Get-Item -LiteralPath $Output
    Write-Info ('文件：' + $file.FullName)
    Write-Info ('大小：{0:N1} MB' -f ($file.Length / 1MB))
    $durationText = cmd /c ('"{0}" -hide_banner -i "{1}" 2>&1' -f $ffmpeg, $Output)
    $durationLine = ($durationText -split "`r?`n" | Select-String 'Duration' | Select-Object -First 1)
    if ($durationLine) { Write-Info ($durationLine.Line.Trim()) }
    Write-Step '下一步'
    Write-Info '1. 按分镜补录旁白，或直接使用 TTS 配音'
    Write-Info '2. 剪辑关键节点：记忆、PDCA、65 API、8 音色'
    Write-Info '3. 导出 1080p H.264 / AAC 192kbps，内嵌中文字幕'
} else {
    Write-Err '未生成输出文件，请检查 ffmpeg 报错信息。'
    exit 1
}
