# -*- coding: utf-8 -*-
"""鼓点同步精度验证：用「鼓点时刻完全已知」的合成音频，实测动效触发误差。

为什么需要它：用户反馈「动效对不上鼓点」。肉眼无法量化，所以合成一段底鼓位置
精确已知的音轨（120 / 174 BPM），把页面检测到的触发时刻与真实鼓点逐一比对。

输出延迟用固定值桩掉：无头 Chrome 的 outputLatency 会乱跳（实测同一次会话里
先 250ms 后 50ms），不桩掉测的就不是补偿逻辑，而是噪声。

判定标准：命中率 ≥ 85%、检测与画面偏差均 ≤ ±40ms（人眼对音画同步的容忍阈值）、
估计 BPM 误差 ≤ 8%、延迟队列不积压。

用法：python tests/beat_check.py
产物：shots/beat_report.json
"""
import asyncio
import http.server
import json
import math
import os
import struct
import threading
import wave

from playwright.async_api import async_playwright

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(BASE, "static")
BEAT_DIR = os.path.join(BASE, "tests", "_beat")
SR = 48000
STUB_OUT = 0.030      # 桩掉的 outputLatency（秒）
STUB_BASE = 0.010     # 桩掉的 baseLatency（秒）
STUB_TOTAL = STUB_OUT + STUB_BASE


def kick_track(bpm, seconds, out_path):
    """合成一条只有底鼓的音轨（55Hz 正弦 + 指数衰减），返回每个鼓点的真实时刻。"""
    hits = []
    period = 60.0 / bpm
    t = 0.25
    while t < seconds - 0.3:
        hits.append(t)
        t += period
    n = int(SR * seconds)
    buf = [0.0] * n
    for h in hits:
        i0 = int(h * SR)
        for k in range(int(0.22 * SR)):
            if i0 + k >= n:
                break
            tt = k / SR
            env = math.exp(-tt * 22.0)
            # 55Hz 基频 + 起音下扫，接近真实底鼓的瞬态
            ph = 2 * math.pi * (55 * tt + 40 * (1 - math.exp(-tt * 40)) / 40)
            buf[i0 + k] += 0.85 * env * math.sin(ph)
    with wave.open(out_path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(b"".join(
            struct.pack("<h", max(-32767, min(32767, int(v * 32767)))) for v in buf))
    return hits


class Handler(http.server.SimpleHTTPRequestHandler):
    def translate_path(self, path):
        p = path.split("?")[0].split("#")[0]
        if p in ("/", "/index.html"):
            return os.path.join(STATIC, "index.html")
        if p in ("/library.js", "/viz.js"):
            return os.path.join(STATIC, p[1:])
        if p.startswith("/beat/"):
            return os.path.join(BEAT_DIR, p[len("/beat/"):])
        return os.path.join(STATIC, "nope")

    def log_message(self, *a):
        pass

    def handle_error(self, request, client_address):
        pass


def serve():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


# 探针：每帧记下音频时钟、是否检测到鼓点、pulse 当前值、队列长度。
# ctx 精度高（128 帧一个渲染块 ≈ 2.7ms），media 用于对齐到音频文件时间轴。
INSTALL_PROBE = """async ([u, outLat, baseLat]) => {
    window.__f = [];
    const orig = analyse;
    window.analyse = function (now) {
      const r = orig(now);
      window.__f.push({ ctx: A.ctx.currentTime, media: au.currentTime,
                        beat: r.beat, grid: r.grid, pulse: r.pulse, down: r.down,
                        bpm: r.bpm, q: A.queue.length });
      return r;
    };
    au.src = u;
    initAudio();
    Object.defineProperty(A.ctx, 'outputLatency', { get: () => outLat, configurable: true });
    Object.defineProperty(A.ctx, 'baseLatency',  { get: () => baseLat, configurable: true });
    await A.ctx.resume();
    await au.play();
}"""


async def run_case(pg, port, bpm, out_lat=STUB_OUT, base_lat=STUB_BASE):
    total = out_lat + base_lat
    hits = kick_track(bpm, 12.0, os.path.join(BEAT_DIR, "k%d.wav" % bpm))
    await pg.goto("http://127.0.0.1:%d/" % port)
    await pg.wait_for_timeout(800)
    await pg.evaluate(INSTALL_PROBE, ["/beat/k%d.wav" % bpm, out_lat, base_lat])
    await pg.wait_for_timeout(11000)
    frames = await pg.evaluate("() => window.__f")
    bpm_est = await pg.evaluate("() => G.bpm")
    lat = await pg.evaluate("() => A.lat")
    ui_bpm = await pg.evaluate("() => document.querySelector('#bpmV').textContent")
    await pg.evaluate("() => au.pause()")

    blank = {"bpm": bpm, "truth": len(hits), "hit": 0, "missed": len(hits),
             "avg_ms": 0, "worst_ms": 0, "bpm_est": 0, "latency_ms": 0,
             "visual_hits": 0, "visual_avg_ms": 0, "visual_worst_ms": 0, "queue_max": 0,
             "grid_beats": 0, "ui_bpm": "", "extra_fires": 0}
    if not frames:
        print("  %d BPM：没有采到任何帧" % bpm)
        return blank

    # media = ctx + offset（播放期间恒定）→ 用各帧的中位数求 offset，
    # 再把 ctx 时间换算回音频文件时间轴，避开 au.currentTime 的粗粒度抖动。
    offs = sorted(f["media"] - f["ctx"] for f in frames)
    off = offs[len(offs) // 2]
    for f in frames:
        f["t"] = f["ctx"] + off

    det = sorted(f["t"] for f in frames if f["beat"])
    grid = sorted(f["t"] for f in frames if f["grid"])
    # 画面真正点亮：pulse 相对上一帧明显跳升（延迟队列到点触发）
    fires = []
    for i in range(1, len(frames)):
        if frames[i]["pulse"] - frames[i - 1]["pulse"] > 0.2:
            fires.append(frames[i]["t"])
    queue_max = max(f["q"] for f in frames)
    pmax = max(f["pulse"] for f in frames)
    pmin = min(f["pulse"] for f in frames)

    def match(times, targets):
        if not times:
            return []
        out = []
        for h in targets:
            best = min(times, key=lambda g: abs(g - h))
            if abs(best - h) < 0.12:
                out.append(best - h)
        return out

    errs = match(det, hits)                              # 被动检测时刻 vs 真实鼓点
    vis = match(fires, [h + total for h in hits])        # 画面点亮 vs 声音到耳朵
    # 多余的点亮：不在任何真实鼓点附近的（网格不该自己瞎跳）
    all_targets = [h + total for h in hits]
    extra = sum(1 for f in fires
                if min(abs(f - t) for t in all_targets) > 0.12)

    # 网格需要 3.2 秒包络历史才能锁相（自相关样本不够会锁错周期），
    # 所以只统计「锁定之后」那段时间里它该发多少拍 —— 这才是它真实的命中率。
    if grid:
        t_lock = grid[0]
        expect_grid = sum(1 for h in hits if h >= t_lock - 0.06)
    else:
        expect_grid = len(hits)

    missed = len(hits) - len(errs)
    avg = sum(errs) / len(errs) if errs else 0
    worst = max((abs(e) for e in errs), default=0)
    vavg = sum(vis) / len(vis) if vis else 0
    vworst = max((abs(e) for e in vis), default=0)
    print("  %d BPM / 延迟 %.0fms：真实 %d 拍，被动命中 %d（漏 %d），检测偏差 %+.0fms"
          % (bpm, total * 1000, len(hits), len(errs), missed, avg * 1000))
    print("       网格发拍 %d 次（锁定后应发 %d 拍），测得 %.1f BPM（界面显示 %s），"
          "点亮 %d 次，多余 %d 次"
          % (len(grid), expect_grid, bpm_est or 0, ui_bpm, len(vis), extra))
    print("       画面相对「声音到耳朵」偏差 %+.0fms（最大 %.0fms）；"
          "补偿 %.0fms，队列峰值 %d，pulse %.2f~%.2f"
          % (vavg * 1000, vworst * 1000, lat or 0, queue_max, pmin, pmax))
    return {"bpm": bpm, "stub_latency_ms": round(total * 1000), "truth": len(hits),
            "hit": len(errs), "missed": missed,
            "avg_ms": round(avg * 1000, 1), "worst_ms": round(worst * 1000, 1),
            "bpm_est": round(bpm_est or 0, 1), "latency_ms": round(lat or 0, 1),
            "visual_hits": len(vis), "visual_avg_ms": round(vavg * 1000, 1),
            "visual_worst_ms": round(vworst * 1000, 1), "queue_max": queue_max,
            "frames": len(frames), "pulse_max": round(pmax, 3),
            "grid_beats": len(grid), "expect_grid": expect_grid,
            "ui_bpm": ui_bpm, "extra_fires": extra}


async def main():
    os.makedirs(BEAT_DIR, exist_ok=True)
    os.makedirs(os.path.join(BASE, "shots"), exist_ok=True)
    srv, port = serve()
    errors = []
    report = []
    async with async_playwright() as p:
        br = await p.chromium.launch(channel="chrome", args=[
            "--autoplay-policy=no-user-gesture-required", "--enable-webgl",
            "--ignore-gpu-blocklist"])
        pg = await br.new_page(viewport={"width": 1280, "height": 800})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        print("鼓点同步精度实测：")
        # 有线（40ms）、蓝牙（200ms）两种输出延迟都要对得上
        for bpm, out_lat in ((120, STUB_OUT), (174, STUB_OUT), (128, 0.190)):
            report.append(await run_case(pg, port, bpm, out_lat, STUB_BASE))
        await br.close()
    srv.shutdown()

    ok = True
    for r in report:
        rate = r["hit"] / max(1, r["truth"])
        if rate < 0.85:
            print("  ✗ %d BPM 命中率 %.0f%%，低于 85%%" % (r["bpm"], rate * 100)); ok = False
        if abs(r["avg_ms"]) > 40:
            print("  ✗ %d BPM 检测偏差 %.0fms，超过 ±40ms" % (r["bpm"], r["avg_ms"])); ok = False
        # v1.3.0：速度由自相关测，不再是「间隔中位数」，精度要求从 8% 收紧到 3%
        if not r["bpm_est"]:
            print("  ✗ %d BPM 没测出速度" % r["bpm"]); ok = False
        elif abs(r["bpm_est"] - r["bpm"]) > r["bpm"] * 0.03:
            print("  ✗ %d BPM 被测成 %.1f（误差超过 3%%）" % (r["bpm"], r["bpm_est"])); ok = False
        # 界面读数必须跟着更新，用户就是靠它验证速度对不对的
        if r["ui_bpm"] in ("", "--") or abs(int(r["ui_bpm"]) - r["bpm"]) > r["bpm"] * 0.03:
            print("  ✗ %d BPM 界面读数是 %r，没跟上" % (r["bpm"], r["ui_bpm"])); ok = False
        # 网格必须真的在发拍：锁定之后该发的拍数不能少，且不能凭空多跳
        if r["grid_beats"] < r["expect_grid"] * 0.9:
            print("  ✗ %d BPM 网格锁定后只发了 %d/%d 拍"
                  % (r["bpm"], r["grid_beats"], r["expect_grid"])); ok = False
        if r["extra_fires"] > max(1, r["truth"] * 0.1):
            print("  ✗ %d BPM 网格凭空多跳了 %d 次"
                  % (r["bpm"], r["extra_fires"])); ok = False
        # 画面点亮必须落在「声音到耳朵」±40ms 内 —— 这才是用户真正看到的同步
        if r["visual_hits"] < r["truth"] * 0.85:
            print("  ✗ %d BPM 画面只点亮 %d/%d 次，延迟队列没生效"
                  % (r["bpm"], r["visual_hits"], r["truth"])); ok = False
        if abs(r["visual_avg_ms"]) > 40:
            print("  ✗ %d BPM 画面偏差 %.0fms，超过 ±40ms"
                  % (r["bpm"], r["visual_avg_ms"])); ok = False
        if r["queue_max"] > 3:
            print("  ✗ %d BPM 延迟队列积压到 %d，拍子会越拖越晚"
                  % (r["bpm"], r["queue_max"])); ok = False
    real = [e for e in errors if "404" not in e]
    if real:
        print("  ✗ 页面报错：%s" % real[:3]); ok = False

    with open(os.path.join(BASE, "shots", "beat_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    assert ok, "鼓点同步没达标，见上面输出"
    print("鼓点同步达标 ✓")


if __name__ == "__main__":
    asyncio.run(main())
