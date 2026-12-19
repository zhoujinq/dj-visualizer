# -*- coding: utf-8 -*-
"""把分片重封装成 faststart（moov 挪到文件头）。

为什么：MP4 默认把索引（moov）放在文件末尾，浏览器必须把整个分片下完才能解析、
才能出声。faststart 之后只要拿到文件头几十 KB 就能开始播，首播从几十秒降到几秒。
纯重新封装（-c copy），不重编码、不掉音质。

用法：
  python tools/faststart.py            # 处理 dist/audio 下所有分片
  python tools/faststart.py --check    # 只检查，不改
"""
import argparse
import os
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AUDIO = os.path.join(BASE, "dist", "audio")
FFMPEG = os.environ.get("FFMPEG", "ffmpeg")


def moov_first(path, head=262144):
    """moov 是否在文件头（读前 256KB 找 'moov'）"""
    with open(path, "rb") as f:
        return f.read(head).find(b"moov") > 0


def remux(path):
    out = os.path.join(tempfile.gettempdir(), "djviz_faststart.m4a")
    r = subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-i", path, "-c", "copy",
                        "-movflags", "+faststart", out], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg 失败：%s" % r.stderr[:200])
    os.replace(out, path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()

    files = []
    for bvid in sorted(os.listdir(AUDIO)):
        d = os.path.join(AUDIO, bvid)
        if os.path.isdir(d):
            files += [os.path.join(d, n) for n in sorted(os.listdir(d)) if n.endswith(".m4a")]

    todo = [f for f in files if not moov_first(f)]
    print("分片 %d 个，其中 %d 个需要 faststart" % (len(files), len(todo)))
    if args.check or not todo:
        return 0

    for i, f in enumerate(todo, 1):
        remux(f)
        if i % 20 == 0 or i == len(todo):
            print("  %d/%d" % (i, len(todo)), flush=True)

    bad = [f for f in files if not moov_first(f)]
    assert not bad, "仍有分片不是 faststart：%s" % bad[:3]
    print("全部 faststart ✓")
    return 0


if __name__ == "__main__":
    sys.exit(main())
