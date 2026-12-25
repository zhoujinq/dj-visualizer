# -*- coding: utf-8 -*-
"""v2.4.1 验收：进页面自动接着播；浏览器不让自动出声时，卡片上留一颗「继续播放」按钮。

为什么要改：用户反馈「双击桌面快捷方式后无法记忆上一次播放位置」。实测记录本身是存得住的
（Edge 的 localStorage 里确实有那条记录），问题在于「记住了但没让人看见」—— 原来只有一行
灰色小字 + 一句 2.2 秒就消失的 toast。v2.4.1 起：进页面先直接试着从上次那一秒接着放，
被浏览器的自动播放策略拦下时，卡片上留一颗醒目的按钮。

验的是行为：
  A 被拦（document-user-activation-required）：按钮出现、写着上次位置、音频已定位但没出声、
    记录没被抹掉、点按钮后从上次位置接着播、开始放之后按钮收起
  B 允许自动出声：进页面直接从上次的秒数接着放，按钮不出现
  C 没有记录：不自动出声、没有按钮、还是默认第一首（老行为不变）

用法：python tests/resume_auto_check.py
前置：本地服务已在 http://127.0.0.1:8765/ 运行（tools/make_local.py 产物）
"""
import os

from playwright.sync_api import sync_playwright

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = "http://127.0.0.1:8765/"
SHOTS = os.path.join(BASE, "shots")
os.makedirs(SHOTS, exist_ok=True)

results = []


def chk(name, ok, detail=""):
    results.append({"name": name, "ok": bool(ok), "detail": detail})
    print(("  ✓ " if ok else "  ✗ ") + name + ("  " + detail if detail else ""), flush=True)


READY = "window.LIBRARY && document.querySelectorAll('#list .it').length>0"
# 无头 Chromium 默认放行自动播放（实测 navigator.userActivation 一开始就是 true，
# 命令行开关也压不住），所以直接把浏览器的策略原样模拟出来：
# 「还没有过用户手势」时 play() 一律以 NotAllowedError 拒绝，测试里点了再放行。
STUB = """
  (() => {
    const _play = HTMLMediaElement.prototype.play;
    window.__allowPlay = false;
    HTMLMediaElement.prototype.play = function () {
      if (!window.__allowPlay) {
        return Promise.reject(new DOMException(
          "play() failed because the user didn't interact with the document first",
          "NotAllowedError"));
      }
      return _play.call(this);
    };
  })();
"""
STATE = """() => ({
    bvid: S.cur && S.cur.bvid,
    title: S.cur && S.cur.title,
    first: S.videos[0].bvid,
    nowSt: document.getElementById('nowSt').textContent,
    barHidden: document.getElementById('resumeBar').hidden,
    barText: document.getElementById('resumeBar').textContent,
    paused: au.paused,
    cur: curTime(),
    rec: JSON.parse(localStorage.getItem('dj.resume') || 'null'),
})"""


def seed(pg, idx=1, t=122):
    """造一条「上次听到第 t 秒」的记录，然后重载页面"""
    pg.evaluate("([i, t]) => localStorage.setItem('dj.resume', JSON.stringify("
                "{bvid: S.videos[i].bvid, t: t, ts: Date.now()}))", [idx, t])
    pg.reload(wait_until="domcontentloaded")
    pg.wait_for_function(READY, timeout=15000)


with sync_playwright() as p:
    # ---------- A. 自动播放被拦 ----------
    print("A. 浏览器不让页面自动出声")
    br = p.chromium.launch(channel="chrome",
                           args=["--autoplay-policy=document-user-activation-required"])
    pg = br.new_page(viewport={"width": 1440, "height": 900})
    pg.add_init_script(STUB)
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.on("console", lambda m: errs.append("console:" + m.text) if m.type == "error" else None)
    pg.goto(URL, wait_until="domcontentloaded")
    pg.wait_for_function(READY, timeout=15000)
    seed(pg)
    pg.wait_for_timeout(3000)          # 等自动续播走完「定位 → 被拦」这条路
    s = pg.evaluate(STATE)
    chk("被拦时卡片上出现「继续播放」按钮",
        (not s["barHidden"]) and "继续播放" in s["barText"],
        "按钮=%r hidden=%s" % (s["barText"], s["barHidden"]))
    chk("按钮上写着上次听到的位置", "2:02" in s["barText"], "按钮=%r" % s["barText"])
    chk("卡片副标题也写着「上次听到 2:02」，没被总时长盖掉",
        "上次听到" in s["nowSt"] and "2:02" in s["nowSt"], "副标题=%r" % s["nowSt"])
    chk("音频已经定位到上次那一秒，只是没出声",
        s["paused"] and abs(s["cur"] - 122) < 2,
        "paused=%s cur=%.1f" % (s["paused"], s["cur"]))
    chk("记录里的位置没被抹掉", bool(s["rec"]) and s["rec"]["t"] == 122, "记录=%s" % s["rec"])
    pg.screenshot(path=os.path.join(SHOTS, "resume_bar_blocked.png"))

    # 被拦期间关页面：不能把「上次听到 122 秒」抹成 0
    pg.evaluate("() => window.dispatchEvent(new Event('pagehide'))")
    rec = pg.evaluate("() => JSON.parse(localStorage.getItem('dj.resume') || 'null')")
    chk("被拦期间关页面，记录里的位置仍然保住",
        bool(rec) and rec["t"] == 122, "记录=%s" % rec)

    pg.evaluate("() => { window.__allowPlay = true; }")   # 相当于「用户点了一下，浏览器放行」
    pg.click("#resumeBar")             # 真实点击
    pg.wait_for_function("!au.paused && curTime() > 0.5", timeout=30000)
    pg.wait_for_timeout(1000)
    s = pg.evaluate(STATE)
    chk("点按钮后从上次的位置接着播（不是从头）",
        120 <= s["cur"] <= 136, "接着播到 %.1fs" % s["cur"])
    chk("开始放之后按钮自动收起", s["barHidden"], "hidden=%s" % s["barHidden"])
    chk("A 段控制台无报错", not errs, "; ".join(errs[:3]))
    br.close()

    # ---------- A2. 被拦之后按的是大播放键 ----------
    # v2.5.0 修的 bug：play() 一进来就把 resumeAt 清了，自动续播被拦、音频没装上时，
    # 用户按大播放键会从头播 —— 看着就是「没记住上次的位置」。
    print("A2. 自动续播被拦之后，用户按的是大播放键（不是那颗小按钮）")
    br = p.chromium.launch(channel="chrome",
                           args=["--autoplay-policy=document-user-activation-required"])
    pg = br.new_page(viewport={"width": 1440, "height": 900})
    pg.add_init_script(STUB)
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(URL, wait_until="domcontentloaded")
    pg.wait_for_function(READY, timeout=15000)
    seed(pg)
    pg.wait_for_timeout(3000)
    pg.evaluate("() => { window.__allowPlay = true; }")
    pg.click("#btnPlay")
    pg.wait_for_function("!au.paused && curTime() > 0.5", timeout=30000)
    pg.wait_for_timeout(1000)
    s = pg.evaluate(STATE)
    chk("按大播放键也是从上次的位置接着播（不是从头）",
        120 <= s["cur"] <= 136, "接着播到 %.1fs" % s["cur"])
    chk("A2 段控制台无报错", not errs, "; ".join(errs[:3]))
    br.close()

    # ---------- B. 允许自动出声 ----------
    print("B. 浏览器允许页面自动出声")
    br = p.chromium.launch(channel="chrome",
                           args=["--autoplay-policy=no-user-gesture-required"])
    pg = br.new_page(viewport={"width": 1440, "height": 900})
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(URL, wait_until="domcontentloaded")
    pg.wait_for_function(READY, timeout=15000)
    seed(pg)
    pg.wait_for_function("!au.paused && curTime() > 0.5", timeout=30000)
    pg.wait_for_timeout(900)
    s = pg.evaluate(STATE)
    chk("进页面直接从上次的秒数接着放（不用点任何东西）",
        120 <= s["cur"] <= 136, "接着播到 %.1fs" % s["cur"])
    chk("已经在放，按钮不出现", s["barHidden"], "hidden=%s" % s["barHidden"])
    chk("B 段控制台无报错", not errs, "; ".join(errs[:3]))
    br.close()

    # ---------- C. 没有记录 ----------
    print("C. 没有记录（老行为不能变）")
    br = p.chromium.launch(channel="chrome",
                           args=["--autoplay-policy=no-user-gesture-required"])
    pg = br.new_page(viewport={"width": 1440, "height": 900})
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(URL, wait_until="domcontentloaded")
    pg.wait_for_function(READY, timeout=15000)
    pg.evaluate("localStorage.removeItem('dj.resume')")
    pg.reload(wait_until="domcontentloaded")
    pg.wait_for_function(READY, timeout=15000)
    pg.wait_for_timeout(1500)
    s = pg.evaluate(STATE)
    chk("没有记录时不自动出声、也没有按钮",
        s["paused"] and s["barHidden"], "paused=%s hidden=%s" % (s["paused"], s["barHidden"]))
    chk("没有记录时还是默认第一首", s["bvid"] == s["first"], "当前=%s" % s["title"])
    chk("C 段控制台无报错", not errs, "; ".join(errs[:3]))
    br.close()

bad = [r for r in results if not r["ok"]]
print("\n%d 项检查，失败 %d 项" % (len(results), len(bad)))
raise SystemExit(1 if bad else 0)
