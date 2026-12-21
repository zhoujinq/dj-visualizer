# -*- coding: utf-8 -*-
"""起音包络选型：低频窄带 RMS vs 全频谱 log 谱通量。

上一轮结论：40–160Hz 带通 + 21ms RMS 的包络会狂出假起音（间隔直方图全部
堆在不应期边界）。原因是 21ms 装不下一个 50Hz 周期（20ms），RMS 会跟着
波形相位抖。标准解法是用全频谱 log 谱通量 —— 底鼓的宽带瞬态在时频面上
是一个很尖的峰，比窄带能量可靠。

输出每个候选包络的：
  清晰度   = 自相关在节拍周期处的峰值 / 零延迟（>0.4 算有明确鼓点）
  间隔尖峰 = 相邻起音间隔直方图的峰（真四四拍应在 1 拍/半拍处成峰，
             而不是堆在不应期边界）
  起音密度 = 每秒起音数（饱和了就是噪声）

用法：python tests/beatenv.py [音轨数]
"""
import os
import subprocess
import sys

import numpy as np
from scipy.signal import butter, sosfilt

AUDIO = r"D:\私人资料\豆包工作的Agent文件夹\12-21周一 DJ听歌\audio"
SR = 48000
HOP = 480
N = int(sys.argv[1]) if len(sys.argv) > 1 else 8


def decode(path, start=40.0, dur=60.0):
    cmd = ["ffmpeg", "-v", "error", "-ss", str(start), "-t", str(dur),
           "-i", path, "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def env_band_rms(x, lo=40.0, hi=160.0):
    """旧方案：带通 + 21ms RMS。"""
    sos = butter(2, [lo, hi], btype="band", fs=SR, output="sos")
    y = sosfilt(sos, x)
    out = []
    for i in range(0, len(y) - 2048, HOP):
        seg = y[i + 1024:i + 2048]
        out.append(np.sqrt(np.mean(seg ** 2)))
    e = np.log1p(200.0 * np.array(out))
    return np.maximum(0, np.diff(e, prepend=e[0]))


def env_spec_flux(x, nfft=2048, fmax=8000.0, lowcut=0.0):
    """全频谱 log 谱通量：每帧取 log 幅度谱，对时间做正向差分后求和。

    lowcut > 0 时丢掉低频（底鼓能量大但时间分辨率差，会带进相位抖动）。
    """
    w = np.hanning(nfft)
    hz = SR / nfft
    b0 = max(1, int(lowcut / hz))
    b1 = min(nfft // 2, int(fmax / hz))
    out = []
    prev = None
    for i in range(0, len(x) - nfft, HOP):
        s = np.abs(np.fft.rfft(x[i:i + nfft] * w))[b0:b1]
        lg = np.log1p(1000.0 * s)
        out.append(0.0 if prev is None else float(np.maximum(0, lg - prev).sum()))
        prev = lg
    return np.array(out)


ENVS = {
    "bandRMS(旧)": env_band_rms,
    "specflux2048": lambda x: env_spec_flux(x, 2048),
    "specflux1024": lambda x: env_spec_flux(x, 1024),
    "specflux2048_>150Hz": lambda x: env_spec_flux(x, 2048, lowcut=150.0),
}


def clarity(env):
    x = env - env.mean()
    if x.std() < 1e-12:
        return 0.0, 0
    ac0 = np.dot(x, x)
    best, bl = 0.0, 0
    for lag in range(30, 101):                    # 60–200 BPM
        v = np.dot(x[lag:], x[:-lag]) / ac0
        if v > best:
            best, bl = v, lag
    return float(best), bl * 10


def onsets(env):
    a = 1 - np.exp(-0.01 / 0.5)
    avg, acc = np.zeros_like(env), 0.0
    for i, v in enumerate(env):
        acc += (v - acc) * a
        avg[i] = acc
    thr = avg * 1.9 + 0.02 * max(1e-9, env.std())
    on, last = [], -999
    for i in range(len(env)):
        if env[i] > thr[i] and i - last > 12:
            on.append(i)
            last = i
    return np.array(on)


tracks = []
for d in sorted(os.listdir(AUDIO)):
    p = os.path.join(AUDIO, d, "p000.m4a")
    if os.path.exists(p):
        tracks.append((d, p))
tracks = tracks[::max(1, len(tracks) // N)][:N]

decoded = [(n, decode(p)) for n, p in tracks]
decoded = [(n, x) for n, x in decoded if len(x) >= SR * 30]

for en, ef in ENVS.items():
    print("── %s ──" % en)
    cs, dens, spk = [], [], []
    for name, x in decoded:
        e = ef(x)
        c, per = clarity(e)
        on = onsets(e)
        cs.append(c)
        dens.append(len(on) / 60.0)
        if len(on) >= 8:
            d = np.diff(on) * 10
            hist, edges = np.histogram(d, bins=np.arange(150, 1300, 10))
            top = np.argsort(hist)[::-1][:2]
            pk = " ".join("%d:%d" % (edges[i], hist[i]) for i in top)
            # 尖峰落在不应期边界 = 饱和在噪声上；落在 1 拍/半拍 = 真有拍
            spk.append(1 if edges[top[0]] > 200 else 0)
        else:
            pk = "起音太少"
        print("   %-16s 清晰度 %.3f  周期 %4dms  起音 %.1f/s  间隔峰 %s"
              % (name, c, per, len(on) / 60.0, pk))
    print("   → 平均清晰度 %.3f  起音 %.1f/s  间隔峰正常 %d/%d\n"
          % (np.mean(cs), np.mean(dens), sum(spk), len(spk)))
