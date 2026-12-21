# -*- coding: utf-8 -*-
"""从线上 CDN 把某首歌的原始分片拉回本地（用于本地分片被误操作破坏后的恢复）。

用法：python tools/restore_parts.py BV1PW1gB2EFZ
"""
import os
import sys

import requests

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(BASE, "dist")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
BASES = [
    "https://cdn.jsdelivr.net/gh/zhoujinq/dj-visualizer@main/audio/",
    "https://gcore.jsdelivr.net/gh/zhoujinq/dj-visualizer@main/audio/",
    "https://fastly.jsdelivr.net/gh/zhoujinq/dj-visualizer@main/audio/",
    "https://zhoujinq.github.io/dj-visualizer/audio/",
]


def main():
    bvid = sys.argv[1]
    out = os.path.join(DIST, "audio", bvid)
    os.makedirs(out, exist_ok=True)
    i = 0
    while True:
        name = "p%03d.m4a" % i
        got = None
        for b in BASES:
            try:
                r = requests.get(b + bvid + "/" + name, headers={"User-Agent": UA}, timeout=60)
                if r.status_code == 200 and len(r.content) > 10000:
                    got = r.content
                    print("  ↓ %s  %.2f MB  (%s)" % (name, len(got) / 1048576, b.split("/")[2]),
                          flush=True)
                    break
            except Exception as e:
                print("  ✗ %s %s" % (b.split("/")[2], type(e).__name__), flush=True)
        if not got:
            print("共恢复 %d 段" % i, flush=True)
            return 0
        with open(os.path.join(out, name), "wb") as f:
            f.write(got)
        i += 1
        if i > 200:
            return 1


if __name__ == "__main__":
    sys.exit(main())
