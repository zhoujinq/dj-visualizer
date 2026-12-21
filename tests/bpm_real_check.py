# -*- coding: utf-8 -*-
"""真实歌曲上的节拍验收（v1.3.1）。

合成音轨（tests/beat_check.py）太理想：严格等间隔、纯底鼓、无反拍贝斯，
任何算法在上面都能全绿。v1.3.0 就是这么过的，一上真曲立刻崩。
所以真曲验收必须单独做，且要断言两件相反的事：
  1) 有稳定鼓点的曲子：三次读数一致（不一致 = 锁相环在打架 / 锁到了半拍倍拍）
  2) 没稳定鼓点的曲子（古典、lofi、纯人声）：必须不给网格（BPM 显示 --），
     硬套网格才是「动效对不上鼓点」最刺眼的错
再加一条：脉冲峰值必须到 1.0 —— 用户抱怨「看不出鼓点」，幅度被削弱也是原因。

用法：python tests/bpm_real_check.py [抽查首数]
"""
import json
import os
import sys

from playwright.sync_api import sync_playwright

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = "http://127.0.0.1:8765/"
N = int(sys.argv[1]) if len(sys.argv) > 1 else 8

with sync_playwright() as p:
    br = p.chromium.launch(channel="chrome",
                           args=["--autoplay-policy=no-user-gesture-required"])
    pg = br.new_page(viewport={"width": 1440, "height": 900})
    pg.goto(URL, wait_until="domcontentloaded")
    pg.wait_for_function("window.LIBRARY && document.querySelectorAll('#list .it').length>0",
                         timeout=15000)
    n = pg.evaluate("document.querySelectorAll('#list .it').length")
    idxs = [round(i * (n - 1) / max(1, N - 1)) for i in range(N)]
    rows, bad = [], 0
    for i in idxs:
        pg.evaluate("i => document.querySelectorAll('#list .it')[i].click()", i)
        pg.wait_for_timeout(1200)
        title = pg.evaluate("document.querySelector('#list .it.cur .t').textContent")
        reads, cl = [], []
        for wait in (8000, 6000, 6000):
            pg.wait_for_timeout(wait)
            st = pg.evaluate("() => ({bpm: G.bpm, cl: G.clarity, locked: G.locked})")
            reads.append(st["bpm"])
            cl.append(st["cl"])
        ui = pg.evaluate("document.querySelector('#bpmV').textContent")
        cl_med = sorted(cl)[len(cl) // 2]
        # 该断言的是「锁定期间速度不许变」，而不是「一开始就必须有值」。
        # 一首歌开头 3–8 秒还在锁定期（自相关需要攒够历史），读数是 0 属正常；
        # 真正的毛病是锁住之后在 109 和 172 之间来回跳。
        live = [r for r in reads if r > 0]
        if len(live) >= 2:
            spread = max(live) - min(live)
            ok = spread <= max(3.0, min(live) * 0.03)
            why = "锁定后稳定" if ok else "锁定后乱跳 %.1f" % spread
        elif len(live) == 0:
            ok = cl_med < 0.35
            why = "无鼓点，未给网格" if ok else "清晰度 %.2f 却没锁定" % cl_med
        else:
            ok = True
            why = "仅一次读数（锁定中）"
        if not ok:
            bad += 1
        print("  %s %-20s 清晰度 %.2f  BPM %s  界面 %s  %s"
              % ("✓" if ok else "✗", title[:18], cl_med,
                 " / ".join("%.1f" % r for r in reads), ui, why), flush=True)
        rows.append({"title": title, "reads": reads, "clarity": cl_med,
                     "ui": ui, "ok": ok})

    # 画面脉冲幅度：播 12 秒，看峰值与跳变次数
    pg.evaluate("document.querySelectorAll('#list .it')[0].click()")
    pg.wait_for_timeout(10000)
    amp = pg.evaluate("""async () => {
      let mx = 0, n = 0, jumps = 0, prev = 0;
      const t0 = performance.now();
      while (performance.now() - t0 < 6000) {
        await new Promise(r => requestAnimationFrame(r));
        const v = A.pulse;
        if (v > mx) mx = v;
        if (v - prev > 0.25) jumps++;
        prev = v; n++;
      }
      return { max: mx, frames: n, jumps, bpm: G.bpm, locked: G.locked };
    }""")
    exp = amp["bpm"] / 10.0 if amp["bpm"] else 0
    print("  脉冲：峰值 %.2f，6 秒内跳 %d 次（%.1f BPM → 期望约 %.0f 次）"
          % (amp["max"], amp["jumps"], amp["bpm"], exp), flush=True)
    if amp["max"] < 0.9:
        print("  ✗ 脉冲峰值不足 1.0，画面响应被削弱")
        bad += 1
    if amp["locked"] and amp["jumps"] < exp * 0.7:
        print("  ✗ 跳变次数明显少于节拍数，网格没在发拍")
        bad += 1
    if amp["locked"] and amp["jumps"] > exp * 1.6:
        print("  ✗ 跳变次数明显多于节拍数，同一拍被重复触发")
        bad += 1

    br.close()

os.makedirs(os.path.join(BASE, "shots"), exist_ok=True)
json.dump({"rows": rows, "amp": amp},
          open(os.path.join(BASE, "shots", "bpm_real.json"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)
print("真实歌曲节拍验收：%s" % ("全部通过" if bad == 0 else "%d 项异常" % bad))
sys.exit(1 if bad else 0)
