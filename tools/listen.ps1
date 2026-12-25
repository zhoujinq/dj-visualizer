# 本地听歌启动器
# 端口上已经有服务在跑 → 直接开浏览器，绝不重复起（否则会报 Address already in use）
# 没在跑 → 起服务，等真的就绪了再开浏览器（避免打开一个"无法访问"的页面）
#
# 用法：powershell -ExecutionPolicy Bypass -File listen.ps1 [-NoBrowser] [-Port 8765]
#
# v2.2.0：启动器由「启动听歌.bat」用 start + -WindowStyle Hidden 拉起，窗口是隐藏的，
# 所以这里不能再用 Read-Host 等回车（隐藏窗口里会永远卡住，用户只看到服务没起来）。
# 失败改用弹窗，成功直接退出 —— 黑框自己就灭了。
#
# v2.2.1：窗口这条线彻底钉死——
#   1) 脚本里没有任何"等回车"的东西，所以不可能留下一个关不掉的窗口；
#   2) 服务用 Start-Process -WindowStyle Hidden 起，拿到的是自己的隐藏控制台，
#      不挂在启动器窗口上 → 就算把启动器窗口/进程关掉，音乐继续放；
#   3) 唯一会出现的窗口是出错的弹窗（标题「DJ 听歌」），有确定按钮、点右上角 X 也能关；
#   4) 新增 -Port 参数：让验收脚本能在不碰用户 8765 服务的前提下跑完整条启动路径。

param([switch]$NoBrowser, [int]$Port = 8765)

$ErrorActionPreference = 'SilentlyContinue'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $here
$url = "http://127.0.0.1:$Port/"

function Say($msg, $title) {
  # 弹窗在隐藏窗口下也照常弹得出来，比往控制台写字有用
  try {
    (New-Object -ComObject WScript.Shell).Popup($msg, 0, $title, 0) | Out-Null
  } catch {
    Write-Host $msg
  }
}

function Test-Up {
  try {
    $r = Invoke-WebRequest "$url`index.html" -UseBasicParsing -TimeoutSec 3
    return ($r.StatusCode -eq 200)
  } catch {
    return $false
  }
}

# 1) 已在跑 → 什么都不用起
if (Test-Up) {
  Write-Host "本地服务已在运行：$url" -ForegroundColor Green
  if (-not $NoBrowser) { Start-Process $url }
  exit 0
}

# 2) 找 python（python / py / python3 都试一遍）
$py = $null
foreach ($n in @('python', 'py', 'python3')) {
  $c = Get-Command $n -ErrorAction SilentlyContinue
  if ($c) { $py = $c.Source; break }
}
if (-not $py) {
  Say "没找到 Python，无法启动本地听歌服务。`n`n装 Python 时记得勾选 Add python.exe to PATH，装完重启一次再双击本图标。" "DJ 听歌"
  exit 1
}

# 3) 起服务（后台隐藏窗口），然后轮询到真的能访问为止
Write-Host "正在启动本地听歌服务 $url ..." -ForegroundColor Cyan
$pyArgs = @('-m', 'http.server', "$Port", '--bind', '127.0.0.1')
if ($py -like '*py.exe') { $pyArgs = @('-3') + $pyArgs }   # py 启动器要显式给版本
$p = Start-Process -FilePath $py -ArgumentList $pyArgs -WorkingDirectory $here -PassThru -WindowStyle Hidden

$ok = $false
for ($i = 0; $i -lt 60; $i++) {
  Start-Sleep -Milliseconds 500
  if (Test-Up) { $ok = $true; break }
  if ($p.HasExited) { break }
}

if (-not $ok) {
  $why = "$Port 端口可能被别的程序占了。"
  if ($p.HasExited) { $why = "Python 退出码：$($p.ExitCode)。" }
  Say "本地听歌服务没起来。`n`n$why`n`n在本文件夹按住 Shift 右键 → 在终端中打开 → 运行 python -m http.server $($Port + 1) 换端口试试。" "DJ 听歌"
  exit 1
}

Write-Host "就绪：$url" -ForegroundColor Green
if (-not $NoBrowser) { Start-Process $url }
exit 0
