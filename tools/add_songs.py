# -*- coding: utf-8 -*-
"""按 curate.json 入库：下载 → 转码 → 切分 → 写回 dist/library.json。

与旧流程（fetch_audio.py + split_audio.py）的区别：
  - 分类（dj / lofi / classical）与清洗后的标题来自 curate.json，不再从 B 站标题正则猜
  - 码率按分类取值（DJ 64k / lofi 48k / 古典 48k），控制仓库体积
  - 已经切好分片的歌不会重切，只补 cat / title 字段
  - 播放量来自 cache/meta.json（tools/fetch_meta.py 抓的实时值），缺了就留 0

用法：
  python tools/add_songs.py                # 处理 curate.json 全部
  python tools/add_songs.py --only BV1...  # 只处理指定的 bvid
"""
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bili  # noqa: E402
import faststart  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(BASE, "dist")
AUDIO_DIR = os.path.join(DIST, "audio")
LIB_JSON = os.path.join(DIST, "library.json")
CURATE = os.path.join(BASE, "curate.json")
SEG_SEC = 480          # 8 分钟一段


def probe(path):
    p = subprocess.run([bili.ffmpeg_bin(), "-hide_banner", "-i", path],
                       capture_output=True, text=True, timeout=180)
    for line in (p.stderr or "").splitlines():
        if "Duration:" in line:
            hms = line.split("Duration:")[1].split(",")[0].strip()
            h, m, s = hms.split(":")
            return int(h) * 3600 + int(m) * 60 + float(s)
    return 0.0


def scan_parts(bvid):
    """已存在的分片 → parts 列表（不重切）。"""
    outdir = os.path.join(AUDIO_DIR, bvid)
    if not os.path.isdir(outdir):
        return None
    names = sorted(f for f in os.listdir(outdir) if f.endswith(".m4a"))
    if not names:
        return None
    parts, t = [], 0.0
    for name in names:
        path = os.path.join(outdir, name)
        if not faststart.moov_first(path):
            faststart.remux(path)
        dur = probe(path)
        parts.append({"file": name, "start": round(t, 2), "dur": round(dur, 2),
                      "bytes": os.path.getsize(path)})
        t += dur
    return parts


def split(bvid, bitrate):
    src = bili.ensure_audio(bvid)
    outdir = os.path.join(AUDIO_DIR, bvid)
    os.makedirs(outdir, exist_ok=True)
    for f in os.listdir(outdir):
        os.remove(os.path.join(outdir, f))
    pattern = os.path.join(outdir, "p%03d.m4a")
    cmd = [bili.ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y", "-i", src,
           "-vn", "-c:a", "aac", "-b:a", bitrate, "-ar", "44100", "-ac", "2",
           "-f", "segment", "-segment_time", str(SEG_SEC), "-reset_timestamps", "1",
           "-movflags", "+faststart", pattern]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=7200)
    if p.returncode != 0:
        raise RuntimeError((p.stderr or "")[:300])
    return scan_parts(bvid)


def main():
    only = None
    if "--only" in sys.argv:
        only = set(sys.argv[sys.argv.index("--only") + 1:])

    cur = json.load(open(CURATE, encoding="utf-8"))
    songs = cur["songs"]
    rates = cur.get("bitrate") or {}
    lib = json.load(open(LIB_JSON, encoding="utf-8")) if os.path.exists(LIB_JSON) else []
    by_id = {v["bvid"]: v for v in lib}

    # 播放量 / 原标题 / UP 主：fetch_meta.py 抓的快照。缺了就退回 library.json 里已有的值。
    meta_path = os.path.join(BASE, "cache", "meta.json")
    meta = json.load(open(meta_path, encoding="utf-8")) if os.path.exists(meta_path) else {}

    failed = []
    for i, (bvid, meta_row) in enumerate(songs.items(), 1):
        if only and bvid not in only:
            continue
        cat, title = meta_row["cat"], meta_row["title"]
        if len(title) > 20:
            print("  ! 标题超过 20 字，已截断：%s" % title)
            title = title[:20]
        v = by_id.get(bvid)
        if v is None:
            v = {"bvid": bvid}
            by_id[bvid] = v
            lib.append(v)
        m = meta.get(bvid) or {}
        if m.get("title"):
            v["raw_title"] = m["title"]
        elif not v.get("raw_title"):
            try:
                info = bili.video_info(bvid)
                v["raw_title"] = info.get("title") or bvid
                v["cid"] = info.get("cid")
            except Exception as e:
                print("  ! 取标题失败 %s：%s" % (bvid, str(e)[:80]))
                v.setdefault("raw_title", bvid)
        v["title"] = title
        v["cat"] = cat
        v["play"] = int(m.get("view") or v.get("play") or 0)
        v["owner"] = m.get("owner") or v.get("owner") or ""

        t0 = time.time()
        try:
            parts = scan_parts(bvid)
            if parts:
                print("[%d/%d] %s 已切好 %d 段（%s）" % (i, len(songs), bvid, len(parts), title), flush=True)
            else:
                br = rates.get(cat, "64k")
                parts = split(bvid, br)
                print("[%d/%d] %s → %d 段 @%s（%s，%.0fs）" % (
                    i, len(songs), bvid, len(parts), br, title, time.time() - t0), flush=True)
        except Exception as e:
            print("[%d/%d] %s ✗ %s" % (i, len(songs), bvid, str(e)[:200]), flush=True)
            failed.append(bvid)
            continue

        v["parts"] = parts
        v["kbps"] = int("".join(c for c in rates.get(cat, "64k") if c.isdigit()))
        v["bytes"] = sum(p["bytes"] for p in parts)
        v["seconds"] = round(sum(p["dur"] for p in parts))
        v.pop("file", None)
        v.pop("channel", None)          # 不再细分小类
        json.dump(lib, open(LIB_JSON, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    # 顺序：播放量从高到低（热度最高的排最上面）；前端 visible() 会再排一次，这里只是保持一致
    lib.sort(key=lambda v: (-int(v.get("play") or 0), v.get("title", "")))
    json.dump(lib, open(LIB_JSON, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    total = sum(v.get("bytes", 0) for v in lib)
    print("完成：%d 首，%d 段，%.1f MB%s" % (
        len(lib), sum(len(v.get("parts", [])) for v in lib), total / 1048576,
        ("，失败 %d 首：%s" % (len(failed), ",".join(failed))) if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
