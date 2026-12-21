# -*- coding: utf-8 -*-
"""判别：到底是检测器不行，还是这些音轨本身就没有稳定鼓点？

两个客观量：
  pulse clarity = 自相关在节拍周期处的峰值 / 自相关零延迟值。
      有明确鼓点的电子乐通常 > 0.4；人声/氛围/纯音乐接近 0。
  IOI 直方图：相邻起音间隔的分布。真有四四拍底鼓的曲子，
      间隔会在 1 拍 / 半拍处形成尖峰。

用法：python tests/beatdiag.py [音轨数]
"""
import os
import subprocess
import sys

import numpy as np
from scipy.signal import butter, sosfilt

AUDIO = r"D:\私人资料\豆包工作的Agent文件夹\12-21周一 DJ听歌\audio"
SR = 48000
HOP = 480
WIN = 2048
N = int(sys.argv[1]) if len(sys.argv) > 1 else 8


def decode(path, start=40.0, dur=60.0):
    cmd = ["ffmpeg", "-v", "error", "-ss", str(start), "-t", str(dur),
           "-i", path, "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def env_band(x, lo=40.0, hi=160.0):
    sos = butter(2, [lo, hi], btype="band", fs=SR, output="sos")
    y = sosfilt(sos, x)
    out = []
    for i in range(0, len(y) - WIN, HOP):
        seg = y[i + WIN - 1024:i + WIN]
        out.append(np.sqrt(np.mean(seg ** 2)))
    e = np.log1p(200.0 * np.array(out))
    return np.maximum(0, np.diff(e, prepend=e[0]))


def clarity(env):
    """自相关峰 / 零延迟。返回 (清晰度, 最佳周期ms, 峰值BPM)。"""
    x = env - env.mean()
    n = len(x)
    if x.std() < 1e-9:
        return 0.0, 0, 0
    ac0 = np.dot(x, x)
    best, bl = 0.0, 0
    for lag in range(30, 201):                 # 300ms ~ 200BPM
        v = np.dot(x[lag:], x[:-lag]) / ac0
        if v > best:
            best, bl = v, lag
    return float(best), bl * 10, 6000 / bl


def ioi_hist(env):
    """自适应阈值取起音，给出间隔直方图的尖峰位置。"""
    a = 1 - np.exp(-0.01 / 0.5)
    avg, acc = np.zeros_like(env), 0.0
    for i, v in enumerate(env):
        acc += (v - acc) * a
        avg[i] = acc
    thr = avg * 1.9 + 0.02
    on, last = [], -999
    for i in range(len(env)):
        if env[i] > thr[i] and i - last > 12:
            on.append(i)
            last = i
    if len(on) < 8:
        return None
    d = np.diff(on) * 10                          # ms
    hist, edges = np.histogram(d, bins=np.arange(150, 1300, 10))
    top = np.argsort(hist)[::-1][:3]
    return {"n": len(on), "peaks": [(int(edges[i]), int(hist[i])) for i in top],
            "median": float(np.median(d))}


tracks = []
for d in sorted(os.listdir(AUDIO)):
    p = os.path.join(AUDIO, d, "p000.m4a")
    if os.path.exists(p):
        tracks.append((d, p))
tracks = tracks[::max(1, len(tracks) // N)][:N]

print("%-16s %-8s %-10s %-8s %s" % ("音轨", "清晰度", "最佳周期", "峰值BPM", "起音间隔尖峰(ms:个数)"))
for name, path in tracks:
    x = decode(path)
    if len(x) < SR * 30:
        continue
    e = env_band(x)
    c, per, bpm = clarity(e)
    h = ioi_hist(e)
    pk = "  ".join("%d:%d" % p for p in h["peaks"]) if h else "起音太少"
    flag = "  ← 有明确鼓点" if c > 0.4 else ("  ← 弱" if c > 0.25 else "  ← 基本没拍")
    print("%-16s %-8.3f %-10d %-8.1f %s%s" % (name, c, per, bpm, pk, flag))
