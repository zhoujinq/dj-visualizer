# -*- coding: utf-8 -*-
"""从候选图里挑出古典主题轮播用的 9 张，按「一天的光线」顺序编号。

人工核对结论（见 dist/img/_sheet.jpg 联系表）：
  cand_01 河谷雪山   ✔        cand_02 云海日出   ✔
  cand_03 云雾群峰   ✔        cand_04 青绿孤峰   ✗ 色调与整体不搭
  cand_05 竖构图     ✗ 轮播会出黑边
  cand_06 船头湖光   ✔        cand_07 绿地雪山   ✔
  cand_08 马特洪峰   ✔        cand_09 星空雪山   ✔
  cand_10 雾中湖     ✔        cand_11 红岩倒影   ✗ 不像阿尔卑斯
  cand_12 山谷黑白   ✔
输出：dist/img/alps_01..09.jpg + dist/img/credits.json
"""
import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMG = os.path.join(BASE, "dist", "img")

# 顺序 = 白天 → 午后 → 黄昏 → 夜晚
PICK = [
    ("cand_07.jpg", "绿地雪山湖泊"),
    ("cand_01.jpg", "河谷针叶林与雪峰"),
    ("cand_06.jpg", "船头视角的湖光山色"),
    ("cand_10.jpg", "雾中湖与雪山"),
    ("cand_03.jpg", "云雾群峰"),
    ("cand_08.jpg", "马特洪峰"),
    ("cand_12.jpg", "山谷（黑白）"),
    ("cand_02.jpg", "云海日出"),
    ("cand_09.jpg", "星空雪山"),
]


def main():
    cands = {}
    p = os.path.join(IMG, "candidates.json")
    if os.path.exists(p):
        for c in json.load(open(p, encoding="utf-8")):
            cands[c["file"]] = c

    credits = []
    for i, (src, title) in enumerate(PICK, 1):
        s = os.path.join(IMG, src)
        if not os.path.exists(s):
            print("✗ 缺 %s" % src)
            continue
        name = "alps_%02d.jpg" % i
        dst = os.path.join(IMG, name)
        with open(s, "rb") as f:
            data = f.read()
        with open(dst, "wb") as f:
            f.write(data)
        c = cands.get(src, {})
        credits.append({"file": name, "title": title,
                        "source": "Unsplash", "photo_id": c.get("id", ""),
                        "license": "Unsplash License（免费使用，无需署名）",
                        "bytes": len(data)})
        print("✓ %s ← %s  %.0f KB  %s" % (name, src, len(data) / 1024, title))

    with open(os.path.join(IMG, "credits.json"), "w", encoding="utf-8") as f:
        json.dump(credits, f, ensure_ascii=False, indent=1)

    # 候选图与联系表不进仓库
    for f in os.listdir(IMG):
        if f.startswith("cand_") or f.startswith("_sheet"):
            os.remove(os.path.join(IMG, f))
    if os.path.exists(p):
        os.remove(p)
    print("完成 %d 张，共 %.1f MB" % (len(credits), sum(c["bytes"] for c in credits) / 1048576))
    return 0


if __name__ == "__main__":
    sys.exit(main())
