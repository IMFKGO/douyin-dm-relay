# 生成「抖音私信转发器」快捷方式（放在工作区主目录）
#
# 设计取舍：
#   不经 VBScript 中间层 —— 直接让快捷方式调用 pythonw.exe 跑脚本。
#   原因：vbs 在 LF 换行 / 中文编码下容易出语法错，且脚本宿主在本机被安全策略拦，
#   出问题难以排查。直接调 python 最少环节、最可靠。
#   pythonw.exe = 无控制台窗口，双击不弹黑窗。
$ErrorActionPreference = 'Stop'

$root    = 'D:\DSH\repo\douyin-dm-relay'
$script  = Join-Path $root 'src\douyin_dm\webui.py'
$icon    = Join-Path $root 'src\douyin_dm\public\app.ico'
$lnkPath = 'D:\DSH\抖音私信转发器.lnk'

# 找 pythonw.exe（无窗口）。按常见位置依次找，找不到退到 python.exe。
$pyw = $null
$candidates = @(
    'C:\Program Files\Python312\pythonw.exe',
    'C:\Program Files\Python311\pythonw.exe',
    'C:\Program Files\Python313\pythonw.exe',
    (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\pythonw.exe'),
    (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python311\pythonw.exe')
)
foreach ($c in $candidates) {
    if (Test-Path $c) { $pyw = $c; break }
}
if (-not $pyw) {
    $found = Get-Command pythonw.exe -ErrorAction SilentlyContinue
    if ($found) { $pyw = $found.Source }
}
if (-not $pyw) {
    $found = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($found) { $pyw = $found.Source }
}
if (-not $pyw) { throw '找不到 python，请先安装 Python 3.10+' }

foreach ($f in @($script, $icon)) {
    if (-not (Test-Path $f)) { throw "缺少文件：$f" }
}

# 删旧快捷方式（可能指向已废弃的 vbs）
if (Test-Path $lnkPath) { Remove-Item $lnkPath -Force }

$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut($lnkPath)
$sc.TargetPath       = $pyw
$sc.Arguments        = '"' + $script + '"'
$sc.WorkingDirectory = $root
$sc.IconLocation     = $icon + ',0'
$sc.Description      = '抖音私信里的分享，自动下载转码转发到 QQ / 微信 / webhook'
$sc.WindowStyle      = 1
$sc.Save()

if (-not (Test-Path $lnkPath)) { throw '快捷方式创建失败' }

Write-Output '=== 已创建 ==='
Write-Output ('路径   : ' + $lnkPath)
Write-Output ('大小   : ' + (Get-Item $lnkPath).Length + ' B')
Write-Output ''
Write-Output '=== 回读校验 ==='
$v = $ws.CreateShortcut($lnkPath)
Write-Output ('Target : ' + $v.TargetPath)
Write-Output ('Args   : ' + $v.Arguments)
Write-Output ('WorkDir: ' + $v.WorkingDirectory)
Write-Output ('Icon   : ' + $v.IconLocation)
Write-Output ''
Write-Output '=== 依赖存在性 ==='
Write-Output ('python  : ' + (Test-Path $v.TargetPath))
$arg = [regex]::Match($v.Arguments, '"([^"]+)"').Groups[1].Value
Write-Output ('script  : ' + $arg + '  exists=' + (Test-Path $arg))
$ico = ($v.IconLocation -split ',')[0]
Write-Output ('icon    : ' + $ico + '  exists=' + (Test-Path $ico))

# 图标能否被 Windows 加载
Add-Type -AssemblyName System.Drawing
try {
    $ic = New-Object System.Drawing.Icon($ico)
    Write-Output ('图标加载: 成功 ' + $ic.Width + 'x' + $ic.Height)
    $ic.Dispose()
} catch {
    Write-Output ('图标加载: 失败 ' + $_.Exception.Message)
}
