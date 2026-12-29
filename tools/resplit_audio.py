# -*- coding: utf-8 -*-
"""把现有 8 分钟分片重切成 2 分钟分片（-c copy，不重编码，无音质损失）。

为什么重切：
  v1.1.0 之前分片 8 分钟（≈3.8MB）。实测本机 cdn.jsdelivr.net 只有 320KB/s，
  整段下完要 12 秒，起播太慢；改成「整段下完再播」后这个延迟不可接受。
  2 分钟分片（≈0.95MB）3 秒下完，配合预取可以做到「点了就响、切段无感」。

输出：dist/audio/<bvid>/p000.m4a …（每段 ≤ SEG 秒），并重写 dist/library.json 的 parts。
用法：python tools/resplit_audio.py [--seg 120] [--only BVxxx]
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bili  # noqa: E402
import faststart  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(BASE, "dist")
AUDIO_DIR = os.path.join(DIST, "audio")
LIB_JSON = os.path.join(DIST, "library.json")

SEG = 120
ONLY = None
for i, a in enumerate(sys.argv):
    if a == "--seg" and i + 1 < len(sys.argv):
        SEG = int(sys.argv[i + 1])
    if a == "--only" and i + 1 < len(sys.argv):
        ONLY = sys.argv[i + 1]


def probe(path):
    p = subprocess.run([bili.ffmpeg_bin(), "-hide_banner", "-i", path],
                       capture_output=True, text=True, timeout=120)
    for line in (p.stderr or "").splitlines():
        if "Duration:" in line:
            hms = line.split("Duration:")[1].split(",")[0].strip()
            h, m, s = hms.split(":")
            return int(h) * 3600 + int(m) * 60 + float(s)
    return 0.0


def resplit_bvid(bvid):
    src_dir = os.path.join(AUDIO_DIR, bvid)
    olds = sorted(f for f in os.listdir(src_dir) if f.endswith(".m4a"))
    if not olds:
        raise RuntimeError("没有旧分片")
    orig_total = sum(probe(os.path.join(src_dir, f)) for f in olds)

    tmp = tempfile.mkdtemp(prefix="resplit_" + bvid + "_", dir=DIST)
    try:
        return _resplit_staged(src_dir, olds, orig_total, tmp)
    finally:
        # 回滚失败时保留备份，不能连原文件一起删掉
        if not os.path.exists(os.path.join(tmp, ".retain")):
            shutil.rmtree(tmp, ignore_errors=True)


def _resplit_staged(src_dir, olds, orig_total, tmp):
    n = 0
    for old in olds:
        src = os.path.join(src_dir, old)
        dur = probe(src)
        if dur <= SEG * 1.15:                     # 已经够短，原样搬过去
            shutil.copy2(src, os.path.join(tmp, "q%04d.m4a" % n))
            n += 1
            continue
        out = os.path.join(tmp, "s%04d_%%03d.m4a" % n)
        cmd = [bili.ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y", "-i", src,
               "-vn", "-c:a", "copy", "-f", "segment", "-segment_time", str(SEG),
               "-reset_timestamps", "1", out]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
        if p.returncode != 0:
            raise RuntimeError((p.stderr or "")[:200])
        # 前缀必须先固定下来：n 在循环里自增，startswith 里再算就会漏掉后面几段
        prefix = "s%04d_" % n
        for f in sorted(os.listdir(tmp)):
            if f.startswith(prefix) and f.endswith(".m4a"):
                os.replace(os.path.join(tmp, f), os.path.join(tmp, "q%04d.m4a" % n))
                n += 1
        made = n - (int(prefix[1:5]))
        got = probe(os.path.join(tmp, "q%04d.m4a" % (n - 1)))
        if made < 1 or got <= 0:
            raise RuntimeError("分段产出异常（%d 段，末段 %.1fs）" % (made, got))

    # 先在临时目录完成改名、faststart 和时长校验，全部通过才替换原分片
    staged = os.path.join(tmp, "staged")
    backup = os.path.join(tmp, "backup")
    os.mkdir(staged)
    os.mkdir(backup)
    parts, t = [], 0.0
    for k in range(n):
        name = "p%03d.m4a" % k
        src = os.path.join(tmp, "q%04d.m4a" % k)
        dst = os.path.join(staged, name)
        os.replace(src, dst)
        if not faststart.moov_first(dst):
            faststart.remux(dst)
        d = probe(dst)
        parts.append({"file": name, "start": round(t, 2), "dur": round(d, 2),
                      "bytes": os.path.getsize(dst)})
        t += d
    new_total = sum(p["dur"] for p in parts)
    if abs(new_total - orig_total) > 2.0:
        raise RuntimeError("时长不守恒：原 %.1fs → 新 %.1fs（切丢数据，已中止）"
                           % (orig_total, new_total))

    old_names = os.listdir(src_dir)
    for f in old_names:
        if os.path.isdir(os.path.join(src_dir, f)) and not os.path.islink(os.path.join(src_dir, f)):
            raise IsADirectoryError("分片目录里有子目录：%s" % f)

    moved, installed = [], []
    try:
        for f in old_names:
            os.replace(os.path.join(src_dir, f), os.path.join(backup, f))
            moved.append(f)
        for part in parts:
            name = part["file"]
            os.replace(os.path.join(staged, name), os.path.join(src_dir, name))
            installed.append(name)
    except BaseException:
        try:
            for name in installed:
                os.remove(os.path.join(src_dir, name))
            for f in moved:
                os.replace(os.path.join(backup, f), os.path.join(src_dir, f))
        except BaseException:
            with open(os.path.join(tmp, ".retain"), "w"):
                pass
            raise
        raise
    return parts


def main():
    ff = bili.ffmpeg_bin()
    if not ff:
        raise SystemExit("没有 ffmpeg")
    lib = json.load(open(LIB_JSON, encoding="utf-8"))
    total = 0
    for i, v in enumerate(lib, 1):
        bvid = v["bvid"]
        if ONLY and bvid != ONLY:
            continue
        try:
            parts = resplit_bvid(bvid)
        except Exception as e:
            print("[%d/%d] %s ✗ %s" % (i, len(lib), bvid, str(e)[:200]), flush=True)
            continue
        v["parts"] = parts
        v["bytes"] = sum(p["bytes"] for p in parts)
        v["seconds"] = round(sum(p["dur"] for p in parts))
        total += v["bytes"]
        json.dump(lib, open(LIB_JSON, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        mx = max(p["dur"] for p in parts)
        print("[%d/%d] %s → %d 段，最长 %.1fs，%.1f MB"
              % (i, len(lib), bvid, len(parts), mx, v["bytes"] / 1048576), flush=True)
    print("完成，总体积 %.1f MB" % (total / 1048576), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
