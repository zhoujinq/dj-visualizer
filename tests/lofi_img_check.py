# -*- coding: utf-8 -*-
"""lofi 主题背景（v2.2.2）：本地版用经典 lofi 女孩插画；探测不到图（线上就是这种情况）
就自动退回原来的循环视频。两种情况都要验，免得线上变成一片黑。

用法：python tests/lofi_img_check.py
前置：本地服务已在 http://127.0.0.1:8765/ 运行（tools/make_local.py 产物）
"""
import os

from playwright.sync_api import sync_playwright

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = "http://127.0.0.1:8765/"
SHOTS = os.path.join(BASE, "shots")
os.makedirs(SHOTS, exist_ok=True)
READY = "window.LIBRARY && document.querySelectorAll('#list .it').length>0"

results = []


def chk(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("  ✓ " if ok else "  ✗ ") + name + ("  " + detail if detail else ""), flush=True)


def layer(pg):
    return pg.evaluate("""() => {
        const bgl = document.getElementById('bgl'), bgv = document.getElementById('bgv');
        const cs = getComputedStyle(bgl);
        return {
            imgOn: bgl.classList.contains('on'),
            vidOn: bgv.classList.contains('on'),
            natW: bgl.naturalWidth, natH: bgl.naturalHeight,
            src: bgl.getAttribute('src'),
            fit: cs.objectFit, pos: cs.objectPosition,
            imgShown: cs.display !== 'none',
            vidPaused: bgv.paused,
            vidSrc: bgv.getAttribute('src'),
        };
    }""")


with sync_playwright() as p:
    br = p.chromium.launch(channel="chrome",
                           args=["--autoplay-policy=no-user-gesture-required"])

    # ---------- 本地版：有图 ----------
    pg = br.new_page(viewport={"width": 1440, "height": 900})
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(URL, wait_until="domcontentloaded")
    pg.wait_for_function(READY, timeout=20000)
    pg.evaluate("setTheme('lofi', true, true)")
    pg.wait_for_timeout(1800)
    s = layer(pg)
    chk("本地版 lofi 背景是插画，不是视频",
        s["imgOn"] and not s["vidOn"] and s["natW"] > 200,
        "图=%sx%s src=%s 视频层=%s" % (s["natW"], s["natH"], s["src"], s["vidOn"]))
    chk("插画等比完整显示（不裁人物）", s["fit"] == "contain", "object-fit=%s pos=%s" % (s["fit"], s["pos"]))
    pg.screenshot(path=os.path.join(SHOTS, "v22_lofi_img.png"))

    # 换到 DJ 主题：插画层必须收掉
    pg.evaluate("setTheme('dj', true, true)")
    pg.wait_for_timeout(500)
    s = layer(pg)
    chk("换到 DJ 主题后插画层收掉", not s["imgOn"] and not s["imgShown"], "imgOn=%s" % s["imgOn"])

    # 换回 lofi，再一键隐藏背景：图要藏起来，且不能把视频偷偷放起来
    pg.evaluate("setTheme('lofi', true, true)")
    pg.wait_for_timeout(1200)
    pg.evaluate("toggleBg()")
    pg.wait_for_timeout(300)
    s = layer(pg)
    chk("一键隐藏背景：插画藏起来，且不会把视频偷偷放起来",
        not s["imgShown"] and not s["vidOn"] and s["vidPaused"],
        "imgShown=%s vidOn=%s vidPaused=%s" % (s["imgShown"], s["vidOn"], s["vidPaused"]))
    pg.evaluate("toggleBg()")      # 恢复
    pg.wait_for_timeout(300)
    s = layer(pg)
    chk("再按一次背景回来", s["imgShown"] and s["imgOn"], "imgShown=%s" % s["imgShown"])
    chk("控制台无报错", not errs, "; ".join(errs[:3]))
    pg.close()

    # ---------- 线上情况：探测不到图，必须退回视频 ----------
    pg2 = br.new_page(viewport={"width": 1440, "height": 900})
    errs2 = []
    pg2.on("pageerror", lambda e: errs2.append(str(e)))
    pg2.route("**/lofi-girl.jpg", lambda r: r.abort())     # 模拟线上没有这张图
    pg2.goto(URL, wait_until="domcontentloaded")
    pg2.wait_for_function(READY, timeout=20000)
    pg2.evaluate("setTheme('lofi', true, true)")
    pg2.wait_for_timeout(2500)
    s2 = layer(pg2)
    chk("探测不到插画时自动退回循环视频（线上不会黑屏）",
        s2["vidOn"] and not s2["imgOn"] and bool(s2["vidSrc"]),
        "视频层=%s src=%s 插画层=%s" % (s2["vidOn"], s2["vidSrc"], s2["imgOn"]))
    vid = pg2.evaluate("""() => {
      const v = document.getElementById('bgv');
      return { dur: v.duration || 0, rate: v.playbackRate, w: v.videoWidth, h: v.videoHeight,
               src: (v.currentSrc || '').split('/').pop() };
    }""")
    chk("退回的视频是裁切后的安静版、原速播放",
        (vid["w"], vid["h"]) == (640, 720) and vid["src"] == "lofi_calm.mp4"
        and 5.5 <= vid["dur"] <= 9.5 and abs(vid["rate"] - 1) < 0.01,
        "%dx%d %s dur=%.2fs rate=%s" % (vid["w"], vid["h"], vid["src"], vid["dur"], vid["rate"]))
    chk("退回视频时控制台无报错", not errs2, "; ".join(errs2[:3]))
    pg2.close()

    br.close()

bad = [r for r in results if not r[1]]
print("\n%d 项检查，失败 %d 项" % (len(results), len(bad)), flush=True)
raise SystemExit(1 if bad else 0)
