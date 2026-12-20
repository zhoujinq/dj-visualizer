# -*- coding: utf-8 -*-
"""抓约 9 张阿尔卑斯山风景图，供古典主题轮播。

为什么不用 Wikimedia Commons：本机网络访问 commons.wikimedia.org / upload.wikimedia.org 全部超时。
改用 Unsplash（Unsplash License：免费用于个人与商业用途，无需授权、无需署名）。
Unsplash 没有公开免 key 的搜索接口，所以这里用一份精选 photo id 清单，
下载后人工核对画面（是否真的是阿尔卑斯风景），不合用的直接删。

输出：dist/img/alps_01.jpg ... + dist/img/credits.json
用法：python tools/fetch_alps.py
"""
import json
import os
import sys

import requests

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(BASE, "dist", "img")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) dj-visualizer/1.0"
WIDTH = 1600

# Unsplash photo id（雪山 / 阿尔卑斯 / 高山湖泊类）
CANDIDATES = [
    ("photo-1464822759023-fed622ff2c3b", "山脊与谷地"),
    ("photo-1506905925346-21bda4d32df4", "阿尔卑斯雪峰"),
    ("photo-1454496522488-7a8e488e8606", "雪峰近景"),
    ("photo-1483728642387-6c3bdd6c93e5", "雾中群峰"),
    ("photo-1439853949127-fa647821eba0", "高山湖泊倒影"),
    ("photo-1476514525535-07fb3b4ae5f1", "湖光山色"),
    ("photo-1527668752968-14dc70a27c95", "阿尔卑斯山谷"),
    ("photo-1491555103944-7c647fd857e6", "雪山云海"),
    ("photo-1519681393784-d120267933ba", "雪山夜色"),
    ("photo-1502786129293-79981df4e689", "高山草甸"),
    ("photo-1464278533981-50106e6176b1", "山谷湖泊"),
    ("photo-1426604966848-d7adac402bff", "林间雪山"),
]


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    ok = []
    for i, (pid, note) in enumerate(CANDIDATES, 1):
        url = ("https://images.unsplash.com/%s?w=%d&q=82&fm=jpg&fit=crop"
               % (pid, WIDTH))
        try:
            r = requests.get(url, headers={"User-Agent": UA}, timeout=60)
            r.raise_for_status()
            if len(r.content) < 40 * 1024:
                print("✗ %s 太小（%d KB）" % (pid, len(r.content) // 1024))
                continue
            name = "cand_%02d.jpg" % i
            with open(os.path.join(OUT_DIR, name), "wb") as f:
                f.write(r.content)
            ok.append({"file": name, "id": pid, "note": note, "bytes": len(r.content)})
            print("✓ %s  %s  %.0f KB  %s" % (name, pid, len(r.content) / 1024, note))
        except Exception as e:
            print("✗ %s  %s" % (pid, str(e)[:90]))

    with open(os.path.join(OUT_DIR, "candidates.json"), "w", encoding="utf-8") as f:
        json.dump(ok, f, ensure_ascii=False, indent=1)
    print("可用 %d 张" % len(ok))
    return 0


if __name__ == "__main__":
    sys.exit(main())
