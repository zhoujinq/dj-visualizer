# -*- coding: utf-8 -*-
"""把每首歌切成 ≤~5MB 的小段，供 jsDelivr CDN 分发。

为什么分片：
  jsDelivr 对 GitHub 单文件有 20MB 上限（实测 29MB 直接 403），
  而整首 60 分钟的 64kbps 音频有 29MB。切成 8 分钟一段（约 3.8MB）后
  每个文件都能过 CDN，而且前端可以「整段下完再播 + 本地缓存」，
  拖进度条、重复听都是本地速度。

输出：
  dist/audio/<bvid>/p000.m4a, p001.m4a ...
  dist/library.json   每首增加 parts: [{file, start, dur}]
已切好的会跳过，可重复运行；加 --rebuild 重切。
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bili  # noqa: E402
import faststart  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(BASE, "dist")
AUDIO_DIR = os.path.join(DIST, "audio")
LIB_JSON = os.path.join(DIST, "library.json")
BITRATE = os.environ.get("DJ_BITRATE", "64k")
SEG_SEC = int(os.environ.get("DJ_SEG_SEC", "480"))   # 8 分钟一段
REBUILD = "--rebuild" in sys.argv


def probe(path):
    p = subprocess.run([bili.ffmpeg_bin(), "-hide_banner", "-i", path],
                       capture_output=True, text=True, timeout=120)
    for line in (p.stderr or "").splitlines():
        if "Duration:" in line:
            hms = line.split("Duration:")[1].split(",")[0].strip()
            h, m, s = hms.split(":")
            return int(h) * 3600 + int(m) * 60 + float(s)
    return 0.0


def split(bvid):
    src = bili.ensure_audio(bvid)
    outdir = os.path.join(AUDIO_DIR, bvid)
    os.makedirs(outdir, exist_ok=True)
    for f in os.listdir(outdir):
        os.remove(os.path.join(outdir, f))
    pattern = os.path.join(outdir, "p%03d.m4a")
    cmd = [bili.ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y", "-i", src,
           "-vn", "-c:a", "aac", "-b:a", BITRATE, "-ar", "44100", "-ac", "2",
           "-f", "segment", "-segment_time", str(SEG_SEC), "-reset_timestamps", "1",
           "-movflags", "+faststart", pattern]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
    if p.returncode != 0:
        raise RuntimeError((p.stderr or "")[:200])
    parts, t = [], 0.0
    for name in sorted(os.listdir(outdir)):
        if not name.endswith(".m4a"):
            continue
        path = os.path.join(outdir, name)
        # segment muxer 不会给每个分段做 faststart（moov 仍在文件尾，浏览器得下完整段才出声），
        # 这里逐段重封装，把索引挪到文件头
        if not faststart.moov_first(path):
            faststart.remux(path)
        dur = probe(path)
        parts.append({"file": name, "start": round(t, 2), "dur": round(dur, 2),
                      "bytes": os.path.getsize(path)})
        t += dur
    return parts


def main():
    if not os.path.exists(LIB_JSON):
        print("先跑 tools/fetch_audio.py 生成 dist/library.json")
        return 1
    lib = json.load(open(LIB_JSON, encoding="utf-8"))
    total = 0
    for i, v in enumerate(lib, 1):
        bvid = v["bvid"]
        outdir = os.path.join(AUDIO_DIR, bvid)
        have = os.path.isdir(outdir) and any(f.endswith(".m4a") for f in os.listdir(outdir))
        if have and not REBUILD:
            parts = []
            t = 0.0
            for name in sorted(os.listdir(outdir)):
                if name.endswith(".m4a"):
                    dur = probe(os.path.join(outdir, name))
                    parts.append({"file": name, "start": round(t, 2), "dur": round(dur, 2),
                                  "bytes": os.path.getsize(os.path.join(outdir, name))})
                    t += dur
            v["parts"] = parts
            print("[%d/%d] %s 已切好 %d 段" % (i, len(lib), bvid, len(parts)), flush=True)
        else:
            try:
                v["parts"] = split(bvid)
                print("[%d/%d] %s → %d 段" % (i, len(lib), bvid, len(v["parts"])), flush=True)
            except Exception as e:
                print("[%d/%d] %s ✗ %s" % (i, len(lib), bvid, str(e)[:150]), flush=True)
                continue
        # 旧的整首文件不再使用
        old = os.path.join(AUDIO_DIR, bvid + ".m4a")
        if os.path.exists(old):
            os.remove(old)
        v.pop("file", None)
        v["bytes"] = sum(p["bytes"] for p in v["parts"])
        v["seconds"] = round(sum(p["dur"] for p in v["parts"]))
        total += v["bytes"]
        json.dump(lib, open(LIB_JSON, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("完成，总体积 %.1f MB" % (total / 1048576), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
