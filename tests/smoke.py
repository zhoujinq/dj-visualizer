# -*- coding: utf-8 -*-
"""真实链路冒烟：拉全量投稿列表 → 抽一条音频 → 校验文件。

用法：python tests/smoke.py [mid]
"""
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bili  # noqa: E402


def main(mid="419578689", name="Magnivincentw"):
    t0 = time.time()
    vids, ts, source = bili.list_videos_cached(mid, name)
    print("videos:", len(vids), "via", source, "in %.1fs" % (time.time() - t0))
    chans = bili.group_channels(vids)
    print("channels:", ", ".join("%s(%d)" % (c["name"], c["count"]) for c in chans))
    assert vids, "投稿列表为空"

    # 取时长最短的一条做抽取测试
    short = sorted(vids, key=lambda v: v["seconds"] or 99999)[0]
    print("pick:", short["bvid"], short["title"], short["seconds"], "s")
    p = bili.ensure_audio(short["bvid"])
    print("audio:", p, "%.2f MB" % (os.path.getsize(p) / 1048576))

    probe = subprocess.run(
        [bili.ffmpeg_bin(), "-hide_banner", "-i", p],
        capture_output=True, text=True, timeout=60)
    line = [l.strip() for l in probe.stderr.splitlines() if "Audio:" in l or "Duration:" in l]
    for l in line:
        print("  ", l)
    print("SMOKE OK")


if __name__ == "__main__":
    main(*sys.argv[1:])
