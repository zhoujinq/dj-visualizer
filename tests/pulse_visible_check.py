# -*- coding: utf-8 -*-
"""「一眼看得出来鼓点」的客观验收。

前面三套测试都在验证「拍子发得准不准」，但用户抱怨的是「看不出来」。
准 ≠ 看得见：脉冲幅度太小、或者只调制了画面里很小的一块，
数值上全对，肉眼照样看不出鼓点。

做法：播到网格锁定，然后
  1) 等到脉冲峰值（A.pulse > 0.9）截一帧；
  2) 等到脉冲谷值（A.pulse < 0.08）截一帧；
  3) 比两帧的像素差：整屏平均差 + 唱片区域平均差。
判定：整屏平均差 ≥ 6/255 且唱片区域 ≥ 12/255，才算「看得出来」。
这个门限按人眼对闪烁的感知定：低于它就是「动了一下但没注意到」。

用法：python tests/pulse_visible_check.py
"""
import io
import json
import os
import sys

from PIL import Image, ImageChops, ImageStat
from playwright.sync_api import sync_playwright

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = "http://127.0.0.1:8765/"
SHOTS = os.path.join(BASE, "shots")

MIN_FULL = 6.0      # 整屏平均像素差（0–255）
MIN_DISC = 12.0     # 唱片区域平均像素差

with sync_playwright() as p:
    br = p.chromium.launch(channel="chrome",
                           args=["--autoplay-policy=no-user-gesture-required"])
    pg = br.new_page(viewport={"width": 1440, "height": 900})
    pg.goto(URL, wait_until="domcontentloaded")
    pg.wait_for_function("window.LIBRARY && document.querySelectorAll('#list .it').length>0",
                         timeout=15000)
    # 找一首真有鼓点的曲子：清晰度门限会挡掉古典/lofi/纯人声，
    # 拿没鼓点的曲子去量「鼓点看不看得出来」是量不出来的。
    n = pg.evaluate("document.querySelectorAll('#list .it').length")
    bpm = 0
    for i in range(min(n, 14)):
        pg.evaluate("i => document.querySelectorAll('#list .it')[i].click()", i)
        pg.wait_for_timeout(800)
        if pg.evaluate("au.paused"):
            pg.evaluate("document.querySelector('#btnPlay').onclick()")
        try:
            pg.wait_for_function("G.locked && G.bpm > 0", timeout=14000)
        except Exception:
            continue
        bpm = pg.evaluate("G.bpm")
        title = pg.evaluate("document.querySelector('#list .it.cur .t').textContent")
        print("  已锁定：%s（%.1f BPM）" % (title[:22], bpm))
        break
    if not bpm:
        print("  ✗ 前 14 首里没有一首能锁定，鼓点网格整体没生效")
        sys.exit(1)

    def grab(cond, timeout=8000):
        pg.wait_for_function("() => %s" % cond, timeout=timeout)
        return Image.open(io.BytesIO(pg.screenshot())).convert("RGB")

    # 收起曲库面板：量的是画面本身，别把面板的 hover 变化算进去
    if pg.evaluate("document.querySelector('#lib').classList.contains('open')"):
        pg.evaluate("document.querySelector('#btnLib').onclick()")
        pg.wait_for_timeout(700)

    hi = grab("A.pulse > 0.9")
    lo = grab("A.pulse < 0.08")
    # 界面本身（按钮 hover、时间数字）也会变，裁掉四周只留画面中心
    W, H = hi.size
    box = (int(W * 0.12), int(H * 0.08), int(W * 0.88), int(H * 0.86))
    hi_c, lo_c = hi.crop(box), lo.crop(box)
    diff = ImageChops.difference(hi_c, lo_c)
    full = sum(ImageStat.Stat(diff).mean) / 3.0

    # 曲线区域：v2.0 的频响曲线横贯画面，纵向占 0.20H–0.77H（上方是标题卡，下方是播放条）
    cb = (int(W * 0.08), int(H * 0.20), int(W * 0.92), int(H * 0.77))
    disc = sum(ImageStat.Stat(ImageChops.difference(hi.crop(cb), lo.crop(cb))).mean) / 3.0

    hi.save(os.path.join(SHOTS, "pulse_high.png"))
    lo.save(os.path.join(SHOTS, "pulse_low.png"))
    diff.save(os.path.join(SHOTS, "pulse_diff.png"))
    print("  整屏平均像素差 %.1f（门限 %.1f）" % (full, MIN_FULL))
    print("  曲线区域像素差 %.1f（门限 %.1f）" % (disc, MIN_DISC))
    ok = full >= MIN_FULL and disc >= MIN_DISC
    if not ok:
        print("  ✗ 脉冲幅度不足以让人一眼看出鼓点")
    else:
        print("  ✓ 脉冲峰值帧与谷值帧差异明显，鼓点看得出来")
    br.close()

json.dump({"bpm": bpm, "full": full, "disc": disc, "ok": ok},
          open(os.path.join(SHOTS, "pulse_visible.json"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)
sys.exit(0 if ok else 1)
