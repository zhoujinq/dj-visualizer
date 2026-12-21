# -*- coding: utf-8 -*-
"""最终节拍算法的离线验证 —— 与将要移植到 static/index.html 的逻辑逐行对应。

三个决定（都来自前两轮实测）：
  1) 起音包络用「全频谱 dB 谱通量」，不用低频窄带 RMS。
     窄带 21ms RMS 装不下一个 50Hz 周期，会跟着波形相位抖出假起音。
  2) 加「清晰度门控」：自相关峰值/零延迟 < 0.35 就判定这首没稳定鼓点
     （古典、lofi、纯人声），不给网格 —— 硬套网格正是「对不上鼓点」的来源。
  3) 加「速度连续性」：已经锁住时，新周期只允许在 ±12% 内漂移，
     否则维持原值。DJ 混音的速度是渐变的，argmax 乱跳是纯粹的估计噪声。

指标：
  锁定率   = 60 秒里网格处于锁定状态的时间占比
  吻合率   = 真实起音落在网格 ±15% 周期内的比例
  发拍有效 = 网格拍点附近确实有起音的比例
  漂移     = 网格发拍时刻与最近起音的偏差中位数（ms），越小越「踩在鼓上」

用法：python tests/beatfinal.py [音轨数]
"""
import os
import subprocess
import sys

import numpy as np

AUDIO = r"D:\私人资料\豆包工作的Agent文件夹\12-21周一 DJ听歌\audio"
SR = 48000
HOP = 480                     # 10ms
NFFT = 2048
ENV_MS = 10.0
ENV_LEN = 800                 # 8 秒
BPM_MIN, BPM_MAX = 60, 200
CLARITY_MIN = 0.35            # 低于它就不给网格
DRIFT_MAX = 0.12              # 锁定后速度允许的相对漂移
LAG_MIN = int(6000 / BPM_MAX)          # 30
LAG_MAX = int(6000 / BPM_MIN) + 1      # 101


def decode(path, start=40.0, dur=60.0):
    cmd = ["ffmpeg", "-v", "error", "-ss", str(start), "-t", str(dur),
           "-i", path, "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def db_flux(x):
    """浏览器可复现的起音包络：AnalyserNode 给 dB，逐 bin 正向差分求和。

    浏览器侧：getFloatFrequencyData → 每个 bin 的 dB → max(0, dB-dBprev) 求和。
    零延迟平滑（smoothingTimeConstant=0）。这里用 Hann 窗近似 Blackman 窗，
    窗形只影响整体幅度，不影响通量的时间结构。
    """
    w = np.hanning(NFFT)
    nb = NFFT // 2
    b1 = min(nb, int(8000 / (SR / NFFT)))
    out, prev = [], None
    for i in range(0, len(x) - NFFT, HOP):
        m = np.abs(np.fft.rfft(x[i:i + NFFT] * w))[:b1]
        db = np.maximum(-70.0, 20.0 * np.log10(np.maximum(m, 1e-12)))
        out.append(0.0 if prev is None else float(np.maximum(0.0, db - prev).sum()))
        prev = db
    return np.array(out)


def onsets_online(env):
    """和浏览器 analyse() 同一套自适应阈值。返回起音所在的格号。"""
    a = 1 - np.exp(-0.01 / 0.5)
    avg, acc, on, last = np.zeros_like(env), 0.0, [], -999
    thr = np.zeros_like(env)
    for i, v in enumerate(env):
        acc += (v - acc) * a
        avg[i] = acc
        thr[i] = avg[i] * 1.9 + 6.0          # 6.0 ≈ dB 通量的底噪门限
    for i in range(len(env)):
        if env[i] > thr[i] and i - last > 12:
            on.append(i)
            last = i
    return np.array(on)


def estimate(env, n, cur_period=None):
    """自相关测速 + 先验 + 清晰度 + 连续性约束。返回 (period_ms, clarity)。"""
    x = env[:n] - env[:n].mean()
    ac0 = float(np.dot(x, x)) / n          # 必须和 ac[lag] 一样按 (n-lag) 归一，否则比值恒为 1/n
    if ac0 < 1e-9:
        return 0.0, 0.0
    ac = np.zeros(LAG_MAX + 8)
    for lag in range(LAG_MIN - 1, LAG_MAX + 8):
        ac[lag] = np.dot(x[lag:], x[:-lag]) / (n - lag)
    cl = ac[LAG_MIN:LAG_MAX + 1].max() / ac0 if ac0 else 0.0
    best, bl = -1e9, 0
    for lag in range(LAG_MIN, LAG_MAX + 1):
        bpm = 6000.0 / lag
        s = ac[lag] * np.exp(-0.5 * np.log2(bpm / 125.0) ** 2 / 0.36)
        if cur_period:                       # 连续性：偏离当前速度越远罚得越重
            r = (lag * ENV_MS) / cur_period
            s *= np.exp(-0.5 * (np.log2(r) / DRIFT_MAX) ** 2)
        if s > best:
            best, bl = s, lag
    if not bl or best <= 0:
        return 0.0, cl
    y0, y1, y2 = ac[bl - 1], ac[bl], ac[bl + 1]
    den = y0 - 2 * y1 + y2
    off = 0.5 * (y0 - y2) / den if den != 0 else 0.0
    return (bl + max(-0.5, min(0.5, off))) * ENV_MS, cl


def phase_of(env, n, P):
    cands = max(2, round(P))
    best, bp = -1e9, 0.0
    for c in range(cands):
        phi = c * P / cands
        idx = np.round(phi + np.arange(0, n - 1 - phi, P)).astype(int)
        idx = idx[idx < n]
        s = np.maximum.reduce([env[idx], env[np.maximum(idx - 1, 0)],
                               env[np.minimum(idx + 1, n - 1)]]).sum()
        if s > best:
            best, bp = s, phi
    return bp


def simulate(env):
    """逐格推进，复现浏览器的在线行为。返回指标。"""
    on = set(onsets_online(env).tolist())
    period, phi, anchor, locked = 0.0, 0.0, -1e9, False
    next_est = 0
    grid_beats, on_list = [], sorted(on)
    locked_n = 0
    bpms = []
    for i in range(len(env)):
        if i >= next_est and i >= 320:
            next_est = i + 20                       # 每 200ms 重测
            P, cl = estimate(env[i - ENV_LEN + 1:i + 1] if i >= ENV_LEN else env[:i + 1],
                             min(i + 1, ENV_LEN), period if locked else None)
            if cl >= CLARITY_MIN and P > 0:
                base = max(0, i - ENV_LEN + 1)
                win = env[base:i + 1]
                # phase_of 返回的是窗口内下标，必须加回窗口起点才是绝对时间
                ph = (base + phase_of(win, len(win), P / ENV_MS)) * ENV_MS
                if not locked:
                    period, phi, locked = P, ph, True
                    anchor = ph
                else:
                    g = ph + round((anchor - ph) / period) * period
                    err = g - anchor
                    anchor = g if abs(err) > period * 0.5 else anchor + err * 0.35
                    period += (P - period) * 0.35
                    phi = ph
                bpms.append(60000.0 / period)
            elif cl < CLARITY_MIN * 0.8:            # 明确没拍：解锁
                locked = False
        if locked:
            locked_n += 1
            while anchor + period <= (i + 1) * ENV_MS:
                anchor += period
                grid_beats.append(anchor)
            if (i + 1) * ENV_MS - anchor > period * 4:
                locked = False
        # 起音对表：真实起音离网格 ≤15% 周期时，把网格朝它拽一半。
        # 浏览器 analyse() 里是同一套逻辑 —— 网格负责「规律」，起音负责「不漂」。
        if i in on and locked:
            t = i * ENV_MS
            near_g = anchor + round((t - anchor) / period) * period
            err = t - near_g
            if abs(err) <= period * 0.15:
                anchor += err * 0.5
    total = len(env)
    if not grid_beats or len(on_list) < 4:
        return {"locked": locked_n / total, "hit": 0.0, "fill": 0.0, "chance": 0.0,
                "bpm": 0.0, "drift": 0.0, "driftChance": 0.0,
                "beats": len(grid_beats), "onsets": len(on_list)}
    on_ms = np.array(on_list) * ENV_MS
    gb = np.array(grid_beats)
    near = np.abs(gb[:, None] - on_ms[None, :]).min(axis=1)
    fill = float((near <= max(20.0, period * 0.15)).mean())
    # 对照组：同样的拍子整体平移半拍。漂移若不显著小于对照，说明网格只是
    # 「离某个起音不远」，并没有真的踩在鼓上 —— 这是唯一能防自欺的指标。
    shifted = gb + period / 2
    near_s = np.abs(shifted[:, None] - on_ms[None, :]).min(axis=1)
    return {"locked": locked_n / total, "hit": 0.0, "fill": fill,
            "chance": float((near_s <= max(20.0, period * 0.15)).mean()),
            "bpm": float(np.median(bpms)) if bpms else 0.0,
            "drift": float(np.median(near)), "driftChance": float(np.median(near_s)),
            "beats": len(gb), "onsets": len(on_list)}


tracks = []
for d in sorted(os.listdir(AUDIO)):
    p = os.path.join(AUDIO, d, "p000.m4a")
    if os.path.exists(p):
        tracks.append((d, p))
N = int(sys.argv[1]) if len(sys.argv) > 1 else 10
tracks = tracks[::max(1, len(tracks) // N)][:N]

print("%-16s %-7s %-7s %-8s %-10s %-7s %-9s %s" %
      ("音轨", "锁定率", "BPM", "发拍有效", "有效(对照)", "漂移ms", "漂移(对照)", "拍数/起音"))
rs = []
for name, path in tracks:
    x = decode(path)
    if len(x) < SR * 30:
        continue
    r = simulate(db_flux(x))
    rs.append(r)
    print("%-16s %-7.2f %-7.1f %-8.2f %-10.2f %-7.0f %-9.0f %d/%d"
          % (name, r["locked"], r["bpm"], r["fill"], r["chance"],
             r["drift"], r["driftChance"], r["beats"], r["onsets"]))

print("\n汇总：锁定率 %.2f  发拍有效 %.2f（对照 %.2f）  漂移 %.0fms（对照 %.0fms）"
      % (np.mean([r["locked"] for r in rs]),
         np.mean([r["fill"] for r in rs]), np.mean([r["chance"] for r in rs]),
         np.mean([r["drift"] for r in rs]), np.mean([r["driftChance"] for r in rs])))
