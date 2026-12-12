# 校验快捷方式指向是否正确
$ErrorActionPreference = 'Stop'
$lnk = 'D:\DSH\抖音私信转发器.lnk'

if (-not (Test-Path $lnk)) { throw "快捷方式不存在：$lnk" }

$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut($lnk)

Write-Output ("Target : " + $sc.TargetPath)
Write-Output ("Args   : " + $sc.Arguments)
Write-Output ("WorkDir: " + $sc.WorkingDirectory)
Write-Output ("Icon   : " + $sc.IconLocation)
Write-Output ("Desc   : " + $sc.Description)
Write-Output "--- 依赖文件存在性 ---"
Write-Output ("wscript.exe : " + (Test-Path $sc.TargetPath))

$vbsPath = [regex]::Match($sc.Arguments, '"([^"]+)"').Groups[1].Value
Write-Output ("launch vbs  : " + $vbsPath + "  exists=" + (Test-Path $vbsPath))

$icoPath = ($sc.IconLocation -split ',')[0]
Write-Output ("app.ico     : " + $icoPath + "  exists=" + (Test-Path $icoPath))
