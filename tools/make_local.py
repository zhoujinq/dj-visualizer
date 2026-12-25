# -*- coding: utf-8 -*-
"""把站点打成一个「纯本地」可运行的文件夹：音频、图片、页面全部落在本机磁盘。

为什么：CDN 在国内时好时坏，实测 150 秒累计卡顿 43.8 秒。本地读盘没有任何网络变量，
最稳。生成的文件夹自带 index.html，用 `python -m http.server` 起一个本地服务即可听。

用法：python tools/make_local.py [目标目录]
"""
import json
import os
import shutil
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_OUT = r"D:\私人资料\豆包工作的Agent文件夹\12-21周一 DJ听歌"
OUT = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_OUT

IMG_DIR = os.path.join(BASE, "dist", "img")
LIB_JSON = os.path.join(BASE, "dist", "library.json")


def copytree(src, dst):
    """整目录复制。大小和修改时间都没变的文件直接跳过 ——
    不重写正在被播放器读取的音频分片，免得同步一次就把正在放的歌掐断。"""
    if not os.path.isdir(src):
        print("  跳过（不存在）:", src)
        return 0
    n = 0
    for root, _dirs, files in os.walk(src):
        rel = os.path.relpath(root, src)
        target_dir = os.path.join(dst, rel) if rel != "." else dst
        os.makedirs(target_dir, exist_ok=True)
        for f in files:
            s = os.path.join(root, f)
            d = os.path.join(target_dir, f)
            try:
                a, b = os.stat(s), os.stat(d)
                if a.st_size == b.st_size and abs(a.st_mtime - b.st_mtime) < 2:
                    continue          # 一模一样，不碰
            except OSError:
                pass                  # 目标不存在或读不到，照常复制
            shutil.copy2(s, d)
            n += 1
    return n


def main():
    os.makedirs(OUT, exist_ok=True)
    print("目标目录:", OUT, flush=True)

    # 页面与渲染脚本
    for f in ("index.html", "viz.js"):
        shutil.copy2(os.path.join(BASE, "static", f), os.path.join(OUT, f))
    print("  ✓ index.html / viz.js", flush=True)

    # 本地曲库：bases 用相对路径，前端识别到非 http 就跳过 IndexedDB 与预取
    vids = json.load(open(LIB_JSON, encoding="utf-8"))
    items = []
    for v in vids:
        if not v.get("parts"):
            continue
        items.append({
            "bvid": v["bvid"], "title": v["title"], "cat": v.get("cat", "dj"),
            "seconds": v["seconds"], "bytes": v.get("bytes", 0),
            "play": int(v.get("play") or 0),
            "pubdate": int(v.get("pubdate") or 0),
            "parts": [{"file": p["file"], "start": p["start"], "dur": p["dur"]}
                      for p in v["parts"]],
        })
    items.sort(key=lambda x: (-x["play"], x["title"]))
    slides = sorted("img/" + f for f in os.listdir(IMG_DIR)
                    if f.startswith("alps_") and f.endswith(".jpg")) \
        if os.path.isdir(IMG_DIR) else []
    blob = {"bases": ["audio/"], "videos": items, "slides": slides,
            "lofi": "media/lofi_calm.mp4"}
    with open(os.path.join(OUT, "library.js"), "w", encoding="utf-8") as f:
        f.write("// 由 tools/make_local.py 生成，请勿手改\nwindow.LIBRARY = ")
        json.dump(blob, f, ensure_ascii=False, indent=1)
        f.write(";\n")
    nparts = sum(len(i["parts"]) for i in items)
    print("  ✓ library.js：%d 首 / %d 段（bases=audio/，本地直读）" % (len(items), nparts),
          flush=True)

    n = copytree(os.path.join(BASE, "dist", "audio"), os.path.join(OUT, "audio"))
    print("  ✓ audio：%d 个分片" % n, flush=True)
    n = copytree(IMG_DIR, os.path.join(OUT, "img"))
    print("  ✓ img：%d 个文件" % n, flush=True)
    n = copytree(os.path.join(BASE, "dist", "media"), os.path.join(OUT, "media"))
    print("  ✓ media：%d 个文件" % n, flush=True)

    # 启动器：listen.ps1 必须带 UTF-8 BOM —— Windows PowerShell 5.1 没有 BOM 就按 ANSI 读，
    # 中文会乱码并把字符串终止符搞崩（实测报 "Unexpected token '}'"）。
    src_ps1 = os.path.join(BASE, "tools", "listen.ps1")
    if os.path.exists(src_ps1):
        txt = open(src_ps1, encoding="utf-8-sig").read()
        with open(os.path.join(OUT, "listen.ps1"), "w", encoding="utf-8-sig",
                  newline="\r\n") as f:
            f.write(txt)
        print("  ✓ listen.ps1（UTF-8 BOM）", flush=True)

    # 双击即可起服务。注意 %~dp0 是单百分号；写双百分号会让 cd 失败。
    # 真正干活的是 listen.vbs（wscript 是 GUI 进程 + Run(...,0,False) 隐藏 PowerShell）。
    # 实测（Windows 终端当默认控制台宿主时）：
    #   start "" powershell -WindowStyle Hidden → 冒出 2 个窗口，活 3~4 秒；
    #   conhost.exe --headless powershell      → 命令根本不跑；
    #   wscript.exe + Run(...,0,False)         → 零窗口，命令正常跑。
    # 所以 bat 只负责转发给 wscript；想连 cmd 那一闪都没有，就直接双击 listen.vbs。
    src_vbs = os.path.join(BASE, "tools", "listen.vbs")
    if os.path.exists(src_vbs):
        with open(src_vbs, encoding="utf-8") as f:
            vbs_txt = f.read()
        with open(os.path.join(OUT, "listen.vbs"), "w", encoding="utf-8",
                  newline="\r\n") as f:
            f.write(vbs_txt)
        print("  ✓ listen.vbs（零窗口入口）", flush=True)

    bat = os.path.join(OUT, "启动听歌.bat")
    with open(bat, "w", encoding="utf-8", newline="") as f:
        f.write("@echo off\r\n")
        f.write("REM 本地听歌启动器（双击即可）。逻辑全在 listen.ps1 里，"
                "这里只负责转发给 listen.vbs。\r\n")
        f.write("REM 想要连 cmd 那一闪都没有：直接双击 listen.vbs 或桌面「DJ 听歌」。\r\n")
        f.write("cd /d \"%~dp0\"\r\n")
        f.write("start \"\" wscript.exe //nologo \"%~dp0listen.vbs\" %*\r\n")
        f.write("exit /b 0\r\n")
    print("  ✓ 启动听歌.bat", flush=True)

    # 桌面快捷方式用的图标（与站点 logo 同一套设计）
    try:
        subprocess.run([sys.executable, os.path.join(BASE, "tools", "make_icon.py"),
                        os.path.join(OUT, "dj.ico")], check=True,
                       capture_output=True)
        print("  ✓ dj.ico", flush=True)
    except Exception as e:  # 图标只是锦上添花，失败不影响听歌
        print("  ! dj.ico 生成失败（不影响使用）:", str(e)[:80], flush=True)

    print("完成。打开 http://127.0.0.1:8765/ 即可"
          "（双击「启动听歌.bat」或桌面「DJ 听歌」自动起服务并开浏览器）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
