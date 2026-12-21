# -*- coding: utf-8 -*-
"""校验 dist/library.json 与 dist/audio 磁盘实际分片一致（段数 / 文件名 / 累计时长）。"""
import json
import os
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
vids = json.load(open(os.path.join(BASE, "dist", "library.json"), encoding="utf-8"))

bad = 0
tot_seg = tot_bytes = 0
for v in vids:
    d = os.path.join(BASE, "dist", "audio", v["bvid"])
    disk = sorted(f for f in os.listdir(d) if f.startswith("p") and f.endswith(".m4a"))
    want = [p["file"] for p in v["parts"]]
    if disk != want:
        bad += 1
        print("✗ %s 段名不一致：磁盘 %d 段，json %d 段" % (v["bvid"], len(disk), len(want)))
        continue
    size = sum(os.path.getsize(os.path.join(d, f)) for f in disk)
    if abs(size - v.get("bytes", size)) > 2048:
        bad += 1
        print("✗ %s 体积不一致：磁盘 %d，json %d" % (v["bvid"], size, v["bytes"]))
        continue
    for p in v["parts"]:
        if not p.get("dur") or p["dur"] <= 0:
            bad += 1
            print("✗ %s %s 缺 dur" % (v["bvid"], p["file"]))
            break
    tot_seg += len(disk)
    tot_bytes += size

# 抽 6 首用 ffprobe 实测首段时长，和 json 的 dur 对一下
probe = []
for v in vids[:6]:
    p = v["parts"][0]
    f = os.path.join(BASE, "dist", "audio", v["bvid"], p["file"])
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", f],
        capture_output=True, text=True).stdout.strip()
    try:
        real = float(out)
    except ValueError:
        real = -1
    if abs(real - p["dur"]) > 1.5:
        bad += 1
        print("✗ %s 首段时长不符：实测 %.2f，json %.2f" % (v["bvid"], real, p["dur"]))
    probe.append("%s %s 实测%.1fs/json%.1fs" % (v["bvid"], p["file"], real, p["dur"]))

print("\n".join("  " + x for x in probe))
print("总计：%d 首 / %d 段 / %.1f MB，问题 %d 处"
      % (len(vids), tot_seg, tot_bytes / 1048576, bad))
sys.exit(1 if bad else 0)
