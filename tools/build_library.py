# -*- coding: utf-8 -*-
"""生成静态曲库 library.js（前端双击打开或托管在 GitHub Pages 时使用）。

v1.0 变化：
  - 分类只有 dj / lofi / classical 三大类，不再有 channel 小类
  - 标题是 curate.json 里人工清洗过的（≤20 字，去掉「6861 Radio」「第 XX 期」这类噪音）
  - 额外注入古典主题的轮播图列表 slides 与 lofi 主题的循环视频地址

用法：
  python tools/build_library.py                     # 多 CDN 回退列表
  python tools/build_library.py --base ./audio/     # 本地预览（audio 目录在同层）
"""
import argparse
import json
import os

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB_JSON = os.path.join(BASE, "dist", "library.json")
IMG_DIR = os.path.join(BASE, "dist", "img")
OUT = os.path.join(BASE, "static", "library.js")
CAT_ORDER = ["dj", "lofi", "classical"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="", help="音频根地址，留空则按 config.json 的 repo 生成多 CDN 列表")
    args = ap.parse_args()

    cfg = json.load(open(os.path.join(BASE, "config.json"), encoding="utf-8"))
    vids = json.load(open(LIB_JSON, encoding="utf-8"))
    repo = cfg.get("repo", "")
    owner, name = repo.split("/", 1) if "/" in repo else ("", "")
    if args.base:
        bases = [args.base]
    else:
        # jsDelivr 国内有节点且带 CORS；GitHub Pages 兜底（国内慢但可用）
        bases = [
            "https://cdn.jsdelivr.net/gh/%s@main/audio/" % repo,
            "https://fastly.jsdelivr.net/gh/%s@main/audio/" % repo,
            "https://%s.github.io/%s/audio/" % (owner, name),
        ]

    items = []
    for v in vids:
        if not v.get("parts"):
            continue
        items.append({
            "bvid": v["bvid"],
            "title": v["title"],
            "cat": v.get("cat", "dj"),
            "seconds": v["seconds"],
            "bytes": v.get("bytes", 0),
            "parts": [{"file": p["file"], "start": p["start"], "dur": p["dur"]}
                      for p in v["parts"]],
        })
    # 分类顺序固定（DJ → lofi → 古典），组内按标题
    items.sort(key=lambda x: (CAT_ORDER.index(x["cat"]) if x["cat"] in CAT_ORDER else 99,
                              x["title"]))

    slides = sorted("img/" + f for f in os.listdir(IMG_DIR)
                    if f.startswith("alps_") and f.endswith(".jpg")) \
        if os.path.isdir(IMG_DIR) else []

    blob = {"bases": bases, "videos": items, "slides": slides, "lofi": "media/lofi_loop.mp4"}
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("// 由 tools/build_library.py 生成，请勿手改\n")
        f.write("window.LIBRARY = ")
        json.dump(blob, f, ensure_ascii=False, indent=1)
        f.write(";\n")

    nparts = sum(len(i["parts"]) for i in items)
    total = sum(i["bytes"] for i in items)
    cats = {}
    for i in items:
        cats[i["cat"]] = cats.get(i["cat"], 0) + 1
    print("写入 %s：%d 首 / %d 段，音频 %.1f MB，分类 %s，轮播图 %d 张，bases=%s" % (
        OUT, len(items), nparts, total / 1048576, cats, len(slides), bases[0]))


if __name__ == "__main__":
    main()
