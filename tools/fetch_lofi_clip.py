# -*- coding: utf-8 -*-
"""从 B 站视频抓一段可无缝循环的短片（默认 4 秒），用于 lofi 主题背景。

做法：
  1. 用 playurl 的 DASH 视频流（避开整段下载几百 MB 的 durl mp4）
  2. 先下完整条视频流到 cache/，再抽低分辨率灰度帧
  3. 在「两帧几乎一样」的帧对里挑间隔 3~8 秒的一对 → 循环接缝最不跳
  4. 截出片段，并把结尾 0.5 秒与开头做交叉淡入 → 首尾真正无缝
输出：dist/media/lofi_loop.mp4（H.264，无音轨，faststart）

用法：python tools/fetch_lofi_clip.py BV17RAgeoExn [--max 8]
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bili  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(BASE, "cache")
OUT_DIR = os.path.join(BASE, "dist", "media")
OUT = os.path.join(OUT_DIR, "lofi_loop.mp4")
W, H = 1280, 720
FPS = 12          # 背景循环不需要高帧率，12fps 体积小、够顺
MIN_S, MAX_S = 3.0, 8.0


def video_stream_url(bvid, cid, want_id=64):
    """拿 DASH 视频流（want_id: 64=720p / 32=480p / 80=1080p），返回 (url, id)。"""
    key = bili._wbi_key()
    params = bili.wbi_sign({"bvid": bvid, "cid": cid, "fnval": 16, "fourk": 1, "qn": 80,
                            "fnver": 0, "platform": "pc", "gaia_source": "pre-load",
                            "web_location": "1550101"}, key)
    j = bili.session().get("https://api.bilibili.com/x/player/playurl", params=params,
                           timeout=20).json()
    if j.get("code") != 0:
        raise RuntimeError("playurl 失败：%s" % j.get("message"))
    vids = ((j.get("data") or {}).get("dash") or {}).get("video") or []
    if not vids:
        raise RuntimeError("没有 DASH 视频流（该视频可能只有 durl）")
    pick = None
    for v in vids:
        if v.get("id") == want_id:
            pick = v
            break
    if pick is None:
        pick = sorted(vids, key=lambda v: -(v.get("bandwidth") or 0))[-1]
    return pick.get("baseUrl"), pick.get("id")


def download(url, dst):
    import requests
    headers = {"Referer": "https://www.bilibili.com/", "User-Agent": bili.UA}
    with bili.session().get(url, headers=headers, stream=True, timeout=60) as r:
        r.raise_for_status()
        got = 0
        with open(dst, "wb") as f:
            for chunk in r.iter_content(chunk_size=1 << 20):
                if chunk:
                    f.write(chunk)
                    got += len(chunk)
    return got


def gray_frames(path, fps=4, w=48, h=27):
    """抽灰度帧，返回 (时间戳, 像素列表)。"""
    cmd = [bili.ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-i", path,
           "-vf", "fps=%d,scale=%d:%d,format=gray" % (fps, w, h),
           "-f", "rawvideo", "-"]
    p = subprocess.run(cmd, capture_output=True, timeout=1800)
    raw = p.stdout
    n = len(raw) // (w * h)
    out = []
    for i in range(n):
        out.append((i / float(fps), raw[i * w * h:(i + 1) * w * h]))
    return out


def mse(a, b):
    s = 0
    for x, y in zip(a, b):
        d = x - y
        s += d * d
    return s / float(len(a))


def find_loop(frames, min_s, max_s):
    """找一对待接缝帧：间隔在 [min_s,max_s] 且画面最接近。"""
    best = None
    for i in range(len(frames)):
        ti, fi = frames[i]
        for j in range(i + 1, len(frames)):
            tj, fj = frames[j]
            gap = tj - ti
            if gap < min_s:
                continue
            if gap > max_s:
                break
            d = mse(fi, fj)
            if best is None or d < best[0]:
                best = (d, ti, tj)
    return best


def main():
    bvid = sys.argv[1] if len(sys.argv) > 1 else "BV17RAgeoExn"
    os.makedirs(CACHE, exist_ok=True)
    os.makedirs(OUT_DIR, exist_ok=True)
    ff = bili.ffmpeg_bin()
    if not ff:
        raise SystemExit("没有 ffmpeg")

    info = bili.video_info(bvid)
    src = os.path.join(CACHE, "%s.v%s.m4s" % (bvid, 64))
    if not os.path.exists(src):
        # 缓存里可能有别的清晰度的同一条视频流（之前下过 id=16），直接复用，别重新下
        cands = sorted(f for f in os.listdir(CACHE)
                       if f.startswith(bvid + ".v") and f.endswith(".m4s"))
        if cands:
            src = os.path.join(CACHE, cands[0])
            print("复用缓存视频流 %s" % cands[0], flush=True)
    if not os.path.exists(src):
        url, qid = video_stream_url(bvid, info["cid"])
        src = os.path.join(CACHE, "%s.v%s.m4s" % (bvid, qid))
        n = download(url, src)
        print("视频流下载完成 %.1f MB（id=%s）" % (n / 1048576, qid), flush=True)
    else:
        print("视频流命中缓存", flush=True)

    # 只看开头 3 分钟找循环点（Lofi 类视频开头通常就是循环动画）
    probe_cmd = [ff, "-hide_banner", "-loglevel", "error", "-t", "180", "-i", src,
                 "-vf", "fps=4,scale=48:27,format=gray", "-f", "rawvideo", "-"]
    raw = subprocess.run(probe_cmd, capture_output=True, timeout=900).stdout
    w, h = 48, 27
    frames = [(i / 4.0, raw[i * w * h:(i + 1) * w * h]) for i in range(len(raw) // (w * h))]
    if len(frames) < 40:
        raise SystemExit("取到的帧太少（%d），换个视频或放宽条件" % len(frames))
    best = find_loop(frames, MIN_S, MAX_S)
    if not best:
        raise SystemExit("没找到合适的循环点")
    d, t0, t1 = best
    print("循环点：%.2fs → %.2fs（时长 %.2fs，接缝差异 %.2f）" % (t0, t1, t1 - t0, d), flush=True)

    xf = 0.5   # 接缝交叉淡化时长
    dur = (t1 - t0) + xf
    # 主体：t0 → t1；尾巴：t1 → t1+xf 与 开头 t0 → t0+xf 交叉 → 接回起点无缝
    fc = (
        "[0:v]trim=start=%f:duration=%f,setpts=PTS-STARTPTS,scale=%d:%d,fps=%d,format=yuv420p[main];"
        "[0:v]trim=start=%f:duration=%f,setpts=PTS-STARTPTS,scale=%d:%d,fps=%d,format=yuv420p[tail];"
        "[main][tail]xfade=transition=fade:duration=%f:offset=%f[v]"
        % (t0, t1 - t0, W, H, FPS, t1, xf, W, H, FPS, xf, (t1 - t0) - xf)
    )
    cmd = [ff, "-hide_banner", "-loglevel", "error", "-y", "-i", src,
           "-filter_complex", fc, "-map", "[v]", "-an",
           "-c:v", "libx264", "-preset", "slow", "-crf", "26", "-pix_fmt", "yuv420p",
           "-movflags", "+faststart", OUT]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    if p.returncode != 0:
        raise SystemExit("切片失败：%s" % (p.stderr or "")[:400])
    print("输出 %s  %.2f MB  循环时长 %.2fs" % (OUT, os.path.getsize(OUT) / 1048576, dur))
    return 0


if __name__ == "__main__":
    sys.exit(main())
