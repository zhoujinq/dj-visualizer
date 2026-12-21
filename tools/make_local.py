# -*- coding: utf-8 -*-
"""把站点打成一个「纯本地」可运行的文件夹：音频、图片、页面全部落在本机磁盘。

为什么：CDN 在国内时好时坏，实测 150 秒累计卡顿 43.8 秒。本地读盘没有任何网络变量，
最稳。生成的文件夹自带 index.html，用 `python -m http.server` 起一个本地服务即可听。

用法：python tools/make_local.py [目标目录]
"""
import json
import os
import shutil
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_OUT = r"D:\私人资料\豆包工作的Agent文件夹\12-21周一 DJ听歌"
OUT = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_OUT

IMG_DIR = os.path.join(BASE, "dist", "img")
LIB_JSON = os.path.join(BASE, "dist", "library.json")


def copytree(src, dst):
    if not os.path.isdir(src):
        print("  跳过（不存在）:", src)
        return 0
    n = 0
    for root, _dirs, files in os.walk(src):
        rel = os.path.relpath(root, src)
        target_dir = os.path.join(dst, rel) if rel != "." else dst
        os.makedirs(target_dir, exist_ok=True)
        for f in files:
            shutil.copy2(os.path.join(root, f), os.path.join(target_dir, f))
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
            "parts": [{"file": p["file"], "start": p["start"], "dur": p["dur"]}
                      for p in v["parts"]],
        })
    items.sort(key=lambda x: (-x["play"], x["title"]))
    slides = sorted("img/" + f for f in os.listdir(IMG_DIR)
                    if f.startswith("alps_") and f.endswith(".jpg")) \
        if os.path.isdir(IMG_DIR) else []
    blob = {"bases": ["audio/"], "videos": items, "slides": slides,
            "lofi": "media/lofi_loop.mp4"}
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

    # 双击即可起服务
    bat = os.path.join(OUT, "启动听歌.bat")
    with open(bat, "w", encoding="utf-8") as f:
        f.write("@echo off\r\n")
        f.write("cd /d \"%%~dp0\"\r\n")
        f.write("echo 正在启动本地听歌服务： http://localhost:8765/\r\n")
        f.write("start http://localhost:8765/\r\n")
        f.write("python -m http.server 8765\r\n")
        f.write("pause\r\n")
    print("  ✓ 启动听歌.bat", flush=True)
    print("完成。打开 http://localhost:8765/ 即可（双击「启动听歌.bat」自动开浏览器）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
