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
import shutil
import struct
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AUDIO = os.path.join(BASE, "dist", "audio")
FFMPEG = os.environ.get("FFMPEG", "ffmpeg")


def moov_first(path):
    """按顶层 MP4 box 的实际顺序判断 moov 是否在 mdat 之前。"""
    with open(path, "rb") as f:
        end = f.seek(0, os.SEEK_END)
        pos = 0
        while pos + 8 <= end:
            f.seek(pos)
            size, kind = struct.unpack(">I4s", f.read(8))
            header = 8
            if size == 1:
                ext = f.read(8)
                if len(ext) != 8:
                    return False
                size = struct.unpack(">Q", ext)[0]
                header = 16
            elif size == 0:                 # 0 表示这个 box 一直延伸到文件末尾
                size = end - pos
            if size < header or pos + size > end:
                return False
            if kind == b"moov":
                return True
            if kind == b"mdat":
                return False
            pos += size
    return False


def remux(path):
    # 临时文件与目标同目录：替换不会跨文件系统，同时运行的任务也不会互相覆盖
    directory = os.path.dirname(os.path.abspath(path))
    fd, out = tempfile.mkstemp(prefix=".faststart-", suffix=".tmp", dir=directory)
    try:
        os.close(fd)
        r = subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-i", path, "-c", "copy",
                            "-movflags", "+faststart", "-f", "ipod", out], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError("ffmpeg 失败：%s" % r.stderr[:200])
        shutil.copymode(path, out)
        os.replace(out, path)
    finally:
        if os.path.exists(out):
            os.remove(out)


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
