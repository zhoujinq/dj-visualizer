# -*- coding: utf-8 -*-
"""批量下载指定 BV 的音频并转码成适合托管的体积。

输出：
  dist/audio/<bvid>.m4a      64kbps AAC
  dist/library.json          曲库元数据（供 build_library.py 内联进前端）
已存在的文件会跳过，可重复运行；加 --rebuild 则用本地缓存重新转码（不重新下载）。

码率默认 64k：GitHub REST API 单次请求体有上限（约 50MB，base64 后），
96k 时最长的那首会超限，所以统一压到 64k —— 最长一首约 30MB，
仓库总量也更小，Pages 加载更快。
"""
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bili  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(BASE, "dist")
AUDIO_DIR = os.path.join(DIST, "audio")
LIB_JSON = os.path.join(DIST, "library.json")
BITRATE = os.environ.get("DJ_BITRATE", "64k")
REBUILD = "--rebuild" in sys.argv
# GitHub REST API 单次请求体约 50MB 上限，base64 膨胀 1.33 倍 → 单文件压在 30MB 内最稳
TARGET_BYTES = int(os.environ.get("DJ_TARGET_MB", "30")) * 1024 * 1024


def load_bvids():
    with open(bili.CONFIG_PATH, "r", encoding="utf-8") as f:
        raw = json.load(f).get("bvids") or []
    seen, out = set(), []
    for b in raw:
        if b not in seen:
            seen.add(b)
            out.append(b)
    return out


def pick_bitrate(seconds):
    """按时长反推码率，保证单文件不超过 TARGET_BYTES。"""
    base = int(str(BITRATE).rstrip("k") or 64)
    if not seconds:
        return "%dk" % base
    need = int(TARGET_BYTES * 8 / seconds / 1000)  # kbps
    return "%dk" % max(32, min(base, need))


def transcode(src, dst, bitrate=None):
    cmd = [bili.ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y", "-i", src,
           "-vn", "-c:a", "aac", "-b:a", bitrate or BITRATE, "-ar", "44100", "-ac", "2",
           "-movflags", "+faststart", dst]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    if p.returncode != 0:
        raise RuntimeError((p.stderr or "")[:200])


def main():
    os.makedirs(AUDIO_DIR, exist_ok=True)
    bvids = load_bvids()
    print("目标 %d 首" % len(bvids), flush=True)
    lib = {}
    if os.path.exists(LIB_JSON):
        lib = {v["bvid"]: v for v in json.load(open(LIB_JSON, encoding="utf-8"))}

    for i, bvid in enumerate(bvids, 1):
        out = os.path.join(AUDIO_DIR, bvid + ".m4a")
        try:
            old = lib.get(bvid) or {}
            # --rebuild 时元数据直接复用上次的，避免重跑 24 次 B 站接口触发风控
            if REBUILD and old.get("title") and old.get("file"):
                meta = {"bvid": bvid, "title": old["title"],
                        "channel": old.get("channel") or bili.parse_channel(old["title"]),
                        "seconds": int(old.get("seconds") or 0)}
            else:
                info = bili.video_info(bvid)
                meta = {
                    "bvid": bvid,
                    "title": info["title"],
                    "channel": bili.parse_channel(info["title"]),
                    "seconds": int(info["duration"] or 0),
                }
            if os.path.exists(out) and os.path.getsize(out) > 10240 and not REBUILD:
                meta["file"] = bvid + ".m4a"
                meta["bytes"] = os.path.getsize(out)
                lib[bvid] = meta
                print("[%d/%d] %s 已存在 %.1fMB" % (i, len(bvids), meta["title"],
                                                  meta["bytes"] / 1048576), flush=True)
                continue
            print("[%d/%d] %s %s…" % (i, len(bvids), meta["title"],
                                      "重新转码" if REBUILD else "下载中"), flush=True)
            src = bili.ensure_audio(bvid)
            br = pick_bitrate(meta["seconds"])
            transcode(src, out, br)
            meta["file"] = bvid + ".m4a"
            meta["bytes"] = os.path.getsize(out)
            meta["kbps"] = int(br.rstrip("k"))
            lib[bvid] = meta
            print("        → %.1fMB %s (%.0f 分)" % (meta["bytes"] / 1048576, br,
                                               meta["seconds"] / 60), flush=True)
        except Exception as e:
            print("        ✗ 失败: %s" % str(e)[:120], flush=True)
        # 每首写一次，避免中途断掉全丢
        json.dump(list(lib.values()), open(LIB_JSON, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
        time.sleep(2)

    ok = [v for v in lib.values() if v.get("file")]
    total = sum(v.get("bytes", 0) for v in ok)
    print("完成 %d/%d 首，总体积 %.1f MB" % (len(ok), len(bvids), total / 1048576), flush=True)


if __name__ == "__main__":
    main()
