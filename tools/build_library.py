# -*- coding: utf-8 -*-
"""生成静态曲库 library.js（前端双击打开或托管在 GitHub Pages 时使用）。

用法：
  python tools/build_library.py                     # 用 GitHub Pages 地址
  python tools/build_library.py --base ./audio/     # 本地预览（audio 目录在同层）
"""
import argparse
import json
import os

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB_JSON = os.path.join(BASE, "dist", "library.json")
OUT = os.path.join(BASE, "static", "library.js")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="", help="音频根地址，留空则按 config.json 的 repo 推 Pages 地址")
    args = ap.parse_args()

    cfg = json.load(open(os.path.join(BASE, "config.json"), encoding="utf-8"))
    vids = json.load(open(LIB_JSON, encoding="utf-8"))
    repo = cfg.get("repo", "")
    owner, name = repo.split("/", 1) if "/" in repo else ("", "")
    base = args.base or ("https://%s.github.io/%s/audio/" % (owner, name))

    items = []
    for v in vids:
        if not v.get("file"):
            continue
        items.append({
            "bvid": v["bvid"],
            "title": v["title"],
            "channel": v["channel"],
            "seconds": v["seconds"],
            "file": v["file"],
        })
    items.sort(key=lambda x: x["title"])
    blob = {"base": base, "videos": items}
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("// 由 tools/build_library.py 生成，请勿手改\n")
        f.write("window.LIBRARY = ")
        json.dump(blob, f, ensure_ascii=False, indent=1)
        f.write(";\n")
    total = sum(os.path.getsize(os.path.join(BASE, "dist", "audio", i["file"]))
                for i in items if os.path.exists(os.path.join(BASE, "dist", "audio", i["file"])))
    print("写入 %s：%d 首，音频 %.1f MB，base=%s" % (OUT, len(items), total / 1048576, base))


if __name__ == "__main__":
    main()
