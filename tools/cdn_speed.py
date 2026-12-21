# -*- coding: utf-8 -*-
"""实测各 CDN 从本机（深圳）拉一个真实音频分片的速度，找出缓冲根因。"""
import json
import os
import re
import sys
import time

import requests

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")

lib = open(os.path.join(BASE, "static", "library.js"), encoding="utf-8").read()
bases = json.loads(re.search(r'"bases":\s*(\[.*?\])', lib, re.S).group(1))
bvid = re.search(r'"bvid":\s*"([^"]+)"', lib).group(1)
fname = re.search(r'"file":\s*"([^"]+)"', lib).group(1)
key = bvid + "/" + fname
print("测试分片:", key, "\n")

CAND = list(bases) + [
    "https://gcore.jsdelivr.net/gh/zhoujinq/dj-visualizer@main/audio/",
    "https://testingcf.jsdelivr.net/gh/zhoujinq/dj-visualizer@main/audio/",
    "https://cdn.jsdmirror.com/gh/zhoujinq/dj-visualizer@main/audio/",
    "https://raw.githubusercontent.com/zhoujinq/dj-visualizer/main/audio/",
    "https://cdn.statically.io/gh/zhoujinq/dj-visualizer/main/audio/",
]

rows = []
for b in CAND:
    url = b + key
    host = url.split("/")[2]
    try:
        t0 = time.time()
        r = requests.get(url, headers={"User-Agent": UA}, stream=True, timeout=25)
        t_head = time.time() - t0
        if r.status_code != 200:
            rows.append((host, "HTTP %d" % r.status_code, t_head, 0, 0))
            print("%-34s HTTP %d" % (host, r.status_code), flush=True)
            continue
        got = 0
        t1 = time.time()
        for chunk in r.iter_content(1 << 16):
            got += len(chunk)
            if time.time() - t1 > 12:      # 最多测 12 秒
                break
        el = time.time() - t1
        kbs = got / 1024 / el if el > 0 else 0
        rows.append((host, "200", t_head, got / 1048576, kbs))
        print("%-34s 200  首包 %.2fs  %6.2f MB  %8.1f KB/s" % (host, t_head, got / 1048576, kbs),
              flush=True)
    except Exception as e:
        rows.append((host, type(e).__name__, 0, 0, 0))
        print("%-34s %s" % (host, type(e).__name__), flush=True)

print("\n结论（播放码率约 8 KB/s，低于它就会缓冲）：")
ok = [r for r in rows if r[1] == "200" and r[4] > 0]
ok.sort(key=lambda r: -r[4])
for r in ok:
    print("  %-34s %8.1f KB/s  = 码率的 %.0f 倍" % (r[0], r[4], r[4] / 8))
