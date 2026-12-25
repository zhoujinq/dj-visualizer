# 启动器验收（v2.2.1）：窗口这条线
#
# 用法：
#   powershell -NoProfile -ExecutionPolicy Bypass -File tests\launcher_check.ps1
#   powershell -NoProfile -ExecutionPolicy Bypass -File tests\launcher_check.ps1 -LocalDir "D:\...\12-21周一 DJ听歌"
#
# 验的是用户真正会点的三样东西：桌面快捷方式、文件夹里的 listen.vbs、启动听歌.bat。
# 硬要求：
#   A  双击 bat（最坏情况，cmd 会闪一下）→ 服务起来、没有任何窗口停留超过 1 秒
#   A2 直接跑 listen.vbs（零窗口入口）  → 全程一个新窗口都不许出现
#   B  服务已在跑（真 8765）走桌面快捷方式 → 零窗口、不重复起服务
#   C  唯一会出现的窗口（出错弹窗）必须能关掉，关掉后启动器干净退出
#   D  服务独立：启动器进程全干掉，音乐服务照样在
#
# 测试端口 8799 / 8797 / 8798，绝不碰用户正在用的 8765。

param([string]$LocalDir = 'D:\私人资料\豆包工作的Agent文件夹\12-21周一 DJ听歌')

$ErrorActionPreference = 'Continue'
$script:pass = 0
$script:fail = 0
function Ok($msg, $detail) { $script:pass++; Write-Host ("  ✓ " + $msg + "  " + $detail) -ForegroundColor Green }
function Bad($msg, $detail) { $script:fail++; Write-Host ("  ✗ " + $msg + "  " + $detail) -ForegroundColor Red }

$bat = Join-Path $LocalDir '启动听歌.bat'
$vbs = Join-Path $LocalDir 'listen.vbs'
$ps1 = Join-Path $LocalDir 'listen.ps1'
foreach ($f in @($bat, $vbs, $ps1)) {
  if (-not (Test-Path $f)) {
    Write-Host "本地听歌文件夹缺文件：$f（先跑 python tools/make_local.py）" -ForegroundColor Red
    exit 2
  }
}

$code = @'
using System;
using System.Text;
using System.Runtime.InteropServices;
public class LWin {
  public delegate bool EnumProc(IntPtr hWnd, IntPtr lParam);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc lpEnumFunc, IntPtr lParam);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern int GetWindowText(IntPtr hWnd, StringBuilder s, int n);
  [DllImport("user32.dll")] public static extern int GetWindowTextLength(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern int GetClassName(IntPtr hWnd, StringBuilder s, int n);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid);
  [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr hWnd, uint msg, IntPtr w, IntPtr l);
}
'@
Add-Type -TypeDefinition $code

function Get-Wins {
  $list = New-Object System.Collections.ArrayList
  $cb = [LWin+EnumProc]{
    param($h, $l)
    if ([LWin]::IsWindowVisible($h)) {
      $len = [LWin]::GetWindowTextLength($h)
      $sb = New-Object System.Text.StringBuilder ($len + 2)
      [void][LWin]::GetWindowText($h, $sb, $sb.Capacity)
      $cn = New-Object System.Text.StringBuilder 256
      [void][LWin]::GetClassName($h, $cn, 256)
      $pid2 = 0
      [void][LWin]::GetWindowThreadProcessId($h, [ref]$pid2)
      [void]$list.Add([pscustomobject]@{ Hwnd = $h; Pid = $pid2; Title = $sb.ToString(); Class = $cn.ToString() })
    }
    return $true
  }
  [void][LWin]::EnumWindows($cb, [IntPtr]::Zero)
  return $list
}

# 只盯"像启动器"的窗口，免得用户屏幕上别的应用弹窗算进来
function Is-LauncherWin($w) {
  if ($w.Title -match '(?i)cmd\.exe|powershell|DJ 听歌|python|命令提示符|Windows PowerShell') { return $true }
  if ($w.Class -match 'ConsoleWindowClass|CASCADIA_HOSTING_WINDOW_CLASS|PseudoConsoleWindow|#32770') { return $true }
  return $false
}

function Up([int]$port) {
  try {
    $r = Invoke-WebRequest "http://127.0.0.1:$port/index.html" -UseBasicParsing -TimeoutSec 3
    return ($r.StatusCode -eq 200)
  } catch { return $false }
}

function LauncherProcs {
  @(Get-CimInstance Win32_Process | Where-Object {
      $_.CommandLine -and ($_.CommandLine -match 'listen\.ps1' -or $_.CommandLine -match 'listen\.vbs' -or $_.CommandLine -match '启动听歌')
    })
}

function KillPort([int]$port) {
  Get-CimInstance Win32_Process | Where-Object {
    $_.CommandLine -and $_.CommandLine -match "http\.server\s+$port"
  } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
  Start-Sleep -Milliseconds 600
}

# 采样窗口 + 等服务起来，返回 @{ Seen=...; Up=$bool }
function Watch-Launch([int]$port, [int]$seconds, [scriptblock]$Launch) {
  $before = @((Get-Wins | Where-Object { Is-LauncherWin $_ }) | ForEach-Object { $_.Hwnd })
  $seen = @{}
  $t0 = Get-Date
  & $Launch
  $up = $false
  while (((Get-Date) - $t0).TotalSeconds -lt $seconds) {
    foreach ($w in (Get-Wins | Where-Object { Is-LauncherWin $_ })) {
      if ($before -notcontains $w.Hwnd) {
        if (-not $seen.ContainsKey("$($w.Hwnd)")) {
          $seen["$($w.Hwnd)"] = [pscustomobject]@{ Hwnd = $w.Hwnd; Title = $w.Title; Class = $w.Class; Pid = $w.Pid; First = (Get-Date); Last = (Get-Date) }
        } else { $seen["$($w.Hwnd)"].Last = Get-Date }
      }
    }
    if (-not $up -and (Up $port)) { $up = $true }
    Start-Sleep -Milliseconds 100
  }
  return @{ Seen = $seen; Up = $up; Before = $before }
}

function Report-Wins($seen, [double]$limitSec, [string]$what) {
  $maxLife = 0
  foreach ($k in $seen.Keys) {
    $life = ($seen[$k].Last - $seen[$k].First).TotalSeconds
    if ($life -gt $maxLife) { $maxLife = $life }
    Write-Host ("     闪过窗口：[{0}] {1} pid={2} {3:N2}s" -f $seen[$k].Title, $seen[$k].Class, $seen[$k].Pid, $life) -ForegroundColor DarkGray
  }
  if ($seen.Count -eq 0) { Ok "$what 全程零窗口" "" ; return }
  if ($maxLife -lt $limitSec) { Ok "$what 只有一闪（<${limitSec}s），自己灭了" ("最长 {0:N2}s" -f $maxLife) }
  else { Bad "$what 有窗口停留超过 ${limitSec} 秒" ("最长 {0:N2}s" -f $maxLife) }
}

# ---------- 前置检查 ----------
Write-Host "== 启动器验收 ==" -ForegroundColor Cyan
Write-Host "本地文件夹：$LocalDir"

$ps1Text = Get-Content $ps1 -Raw
$batText = Get-Content $bat -Raw
$vbsText = Get-Content $vbs -Raw
# Read-Host 只允许出现在注释里
$badReadHost = @($ps1Text -split "`n" | Where-Object { $_ -match 'Read-Host' -and $_ -notmatch '^\s*#' })
if ($badReadHost.Count -eq 0) { Ok "listen.ps1 里没有会卡住的 Read-Host" "" } else { Bad "listen.ps1 还有会卡住的 Read-Host" ($badReadHost -join ' | ') }
if ($vbsText -match 'Run cmd, 0, False') { Ok "listen.vbs 用 Run(...,0,False) 隐藏窗口" "" } else { Bad "listen.vbs 没隐藏窗口" "" }
if ($batText -match 'wscript\.exe\s+//nologo' -and $batText -match 'listen\.vbs') { Ok "bat 转发给 wscript + listen.vbs" "" } else { Bad "bat 没转发给 listen.vbs" "" }
if ($batText -match 'exit /b 0') { Ok "bat 结尾自己退出" "" } else { Bad "bat 结尾没有 exit" "" }

$sh = New-Object -ComObject WScript.Shell
$lnk = $sh.CreateShortcut('C:\Users\gavinzhou\Desktop\DJ 听歌.lnk')
if ($lnk.TargetPath -match 'wscript\.exe' -and $lnk.Arguments -match 'listen\.vbs') {
  Ok "桌面快捷方式指向 wscript + listen.vbs" $lnk.TargetPath
} else {
  Bad "桌面快捷方式不对" "$($lnk.TargetPath) $($lnk.Arguments)"
}

# ---------- A 双击 bat：最坏情况（cmd 闪一下）----------
Write-Host "`n-- A 双击「启动听歌.bat」，端口空闲（8799）--" -ForegroundColor Cyan
KillPort 8799
if (Up 8799) { Bad "测试端口 8799 应该空闲" "" } else { Ok "测试端口 8799 空闲" "" }

$r = Watch-Launch 8799 12 { Start-Process -FilePath 'cmd.exe' -ArgumentList @('/c', "`"`"$bat`" -Port 8799 -NoBrowser`"") }
if ($r.Up) { Ok "服务起来了" "http://127.0.0.1:8799/" } else { Bad "服务没起来" "8799 不通" }
Report-Wins $r.Seen 1.0 "bat 路径"
$alive = @(Get-Wins | Where-Object { Is-LauncherWin $_ -and $r.Before -notcontains $_.Hwnd })
if ($alive.Count -eq 0) { Ok "bat 路径没留下任何窗口" "" } else { Bad "留下了窗口" (($alive | ForEach-Object { "[$($_.Title)|$($_.Class)]" }) -join ' ') }
Start-Sleep -Seconds 1
$lp = LauncherProcs
if ($lp.Count -eq 0) { Ok "启动器进程全部退出" "" } else { Bad "启动器进程还在" (($lp | ForEach-Object { "pid $($_.ProcessId)" }) -join ' ') }

# ---------- D 服务独立 ----------
Write-Host "`n-- D 服务独立：把启动器相关进程全干掉，服务还在 --" -ForegroundColor Cyan
Get-CimInstance Win32_Process | Where-Object {
  $_.CommandLine -and ($_.CommandLine -match 'listen\.ps1' -or $_.CommandLine -match 'listen\.vbs' -or $_.CommandLine -match '启动听歌')
} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 2
if (Up 8799) { Ok "启动器没了，服务照样在" "8799 仍 200" } else { Bad "服务被连坐杀掉了" "8799 不通" }

# ---------- A2 零窗口入口：直接跑 listen.vbs ----------
Write-Host "`n-- A2 直接跑 listen.vbs（零窗口入口，8797）--" -ForegroundColor Cyan
KillPort 8797
$r2 = Watch-Launch 8797 12 { Start-Process -FilePath 'wscript.exe' -ArgumentList @('//nologo', "`"$vbs`"", '-Port', '8797', '-NoBrowser') }
if ($r2.Up) { Ok "服务起来了" "http://127.0.0.1:8797/" } else { Bad "服务没起来" "8797 不通" }
if ($r2.Seen.Count -eq 0) { Ok "vbs 入口全程零窗口" "" } else {
  Bad "vbs 入口冒出了窗口" (($r2.Seen.Keys | ForEach-Object { "[$($r2.Seen[$_].Title)|$($r2.Seen[$_].Class)]" }) -join ' ')
}
Start-Sleep -Seconds 1
$lp2 = LauncherProcs
if ($lp2.Count -eq 0) { Ok "启动器进程全部退出" "" } else { Bad "启动器进程还在" (($lp2 | ForEach-Object { "pid $($_.ProcessId)" }) -join ' ') }

# ---------- B 服务已在跑（真 8765）走桌面快捷方式 ----------
Write-Host "`n-- B 服务已在跑（用户真在用的 8765），走桌面快捷方式 --" -ForegroundColor Cyan
if (Up 8765) { Ok "8765 服务在跑" "" } else { Bad "8765 服务不在" "" }

$pyBefore = @(Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -match 'http\.server 8765' }).Count
$beforeB = @((Get-Wins | Where-Object { Is-LauncherWin $_ }) | ForEach-Object { $_.Hwnd })
$newWin = @{}
$t1 = Get-Date
Start-Process -FilePath $lnk.TargetPath -ArgumentList @($lnk.Arguments, '-NoBrowser') -WorkingDirectory $LocalDir
while (((Get-Date) - $t1).TotalSeconds -lt 6) {
  foreach ($w in (Get-Wins | Where-Object { Is-LauncherWin $_ })) {
    if ($beforeB -notcontains $w.Hwnd) { $newWin["$($w.Hwnd)"] = $w }
  }
  Start-Sleep -Milliseconds 150
}
$ms = [int]((Get-Date) - $t1).TotalMilliseconds
if ($newWin.Count -eq 0) { Ok "快捷方式全程零窗口" "" } else { Bad "快捷方式冒出了窗口" (($newWin.Keys | ForEach-Object { "[$($newWin[$_].Title)|$($newWin[$_].Class)]" }) -join ' ') }
$lpB = LauncherProcs
if ($lpB.Count -eq 0) { Ok "启动器进程自己退干净" "" } else { Bad "启动器进程还在" (($lpB | ForEach-Object { "pid $($_.ProcessId)" }) -join ' ') }
$pyAfter = @(Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -match 'http\.server 8765' }).Count
if ($pyAfter -eq $pyBefore) { Ok "没有重复起服务" "python http.server 8765 数量 $pyBefore → $pyAfter" } else { Bad "重复起了服务" "$pyBefore → $pyAfter" }
if (Up 8765) { Ok "8765 仍然正常" "" } else { Bad "8765 挂了" "" }

# ---------- C 唯一会出现的窗口：出错弹窗必须能关 ----------
Write-Host "`n-- C 出错弹窗必须能关（8798 被占住）--" -ForegroundColor Cyan
$listener = New-Object System.Net.Sockets.TcpListener([System.Net.IPAddress]::Loopback, 8798)
try {
  $listener.Start()
  Start-Process -FilePath 'wscript.exe' -ArgumentList @('//nologo', "`"$vbs`"", '-Port', '8798', '-NoBrowser')

  $popup = $null
  for ($i = 0; $i -lt 80; $i++) {
    Start-Sleep -Milliseconds 500
    $w = Get-Wins | Where-Object { $_.Title -eq 'DJ 听歌' } | Select-Object -First 1
    if ($w) { $popup = $w; break }
  }

  if ($popup) {
    Ok "出错时弹了窗（不是黑框）" ("标题「{0}」 class {1}" -f $popup.Title, $popup.Class)
    [void][LWin]::PostMessage($popup.Hwnd, 0x0010, [IntPtr]::Zero, [IntPtr]::Zero)   # WM_CLOSE
    $gone = $false
    for ($i = 0; $i -lt 40; $i++) {
      Start-Sleep -Milliseconds 250
      if (@(Get-Wins | Where-Object { $_.Hwnd -eq $popup.Hwnd }).Count -eq 0) { $gone = $true; break }
    }
    if ($gone) { Ok "点关闭（WM_CLOSE）窗口就关掉了" "" } else { Bad "窗口关不掉" "hwnd $($popup.Hwnd) 还在" }
    $clean = $false
    for ($i = 0; $i -lt 40; $i++) {
      Start-Sleep -Milliseconds 250
      if ((LauncherProcs).Count -eq 0) { $clean = $true; break }
    }
    if ($clean) { Ok "窗口关掉后启动器干净退出" "" } else { Bad "启动器还挂着" ((LauncherProcs | ForEach-Object { "pid $($_.ProcessId)" }) -join ' ') }
  } else {
    Bad "没看到出错弹窗" "等了 40 秒"
  }
} finally {
  try { $listener.Stop() } catch {}
}

# ---------- 收尾 ----------
KillPort 8799
KillPort 8797
$left = LauncherProcs
if ($left.Count -eq 0) { Ok "收尾：没有残留启动器进程" "" } else { Bad "收尾：还有残留" (($left | ForEach-Object { "pid $($_.ProcessId)" }) -join ' ') }
if (Up 8765) { Ok "收尾：用户的 8765 服务没被碰坏" "" } else { Bad "收尾：8765 服务不见了" "" }

Write-Host ("`n{0} 项检查，失败 {1} 项" -f ($script:pass + $script:fail), $script:fail) -ForegroundColor Cyan
if ($script:fail -gt 0) { exit 1 }
exit 0
