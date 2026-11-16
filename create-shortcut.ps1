# 创建桌面快捷方式
$WshShell = New-Object -ComObject WScript.Shell
$Desktop = [Environment]::GetFolderPath("Desktop")
$Shortcut = $WshShell.CreateShortcut("$Desktop\Echo of Her.lnk")

$Shortcut.TargetPath = "F:\echo-of-her\启动 EchoOfHer.bat"
$Shortcut.WorkingDirectory = "F:\echo-of-her"
$Shortcut.WindowStyle = 7  # 最小化
$Shortcut.Description = "Echo of Her - 桌面 AI 伴侣"
$Shortcut.IconLocation = "%SystemRoot%\System32\imageres.dll,195"  # 爱心图标

$Shortcut.Save()
Write-Host "桌面快捷方式已创建: $Desktop\Echo of Her.lnk"
