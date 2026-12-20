# -*- coding: utf-8 -*-
"""把一组图片拼成联系表，方便一次看完所有候选。

用法：python tools/contact_sheet.py dist/img/cand_*.jpg dist/img/_sheet.jpg [cols]
"""
import glob
import os
import shutil
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
import bili  # noqa: E402


def main():
    srcs = sorted(glob.glob(sys.argv[1]))
    out = sys.argv[2]
    cols = int(sys.argv[3]) if len(sys.argv) > 3 else 4
    if not srcs:
        raise SystemExit("没有匹配到图片")
    n = len(srcs)
    rows = (n + cols - 1) // cols
    w, h = 400, 250
    args = [bili.ffmpeg_bin() or "ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    for s in srcs:
        args += ["-i", s]
    fc = "".join("[%d:v]scale=%d:%d:force_original_aspect_ratio=decrease,"
                 "pad=%d:%d:(ow-iw)/2:(oh-ih)/2[v%d];" % (i, w, h, w, h, i)
                 for i in range(n))
    layout = "|".join("%d_%d" % ((i % cols) * w, (i // cols) * h) for i in range(n))
    fc += "".join("[v%d]" % i for i in range(n)) + \
          "xstack=inputs=%d:layout=%s:fill=black" % (n, layout)
    args += ["-filter_complex", fc, "-frames:v", "1", "-q:v", "3", out]
    p = subprocess.run(args, capture_output=True, text=True)
    if p.returncode != 0:
        raise SystemExit((p.stderr or "")[:400])
    print("%s  (%d 张, %dx%d)" % (out, n, cols * w, rows * h))


if __name__ == "__main__":
    main()
