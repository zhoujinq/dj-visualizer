# -*- coding: utf-8 -*-
"""断点续播验收：记住上次听的是哪首歌、听到几分几秒，下次进页面自动接上。

用户要的是「关掉再打开，接着上次那儿听」，所以验的是行为，不是代码：
  1 没记录时：默认还是第一首、从头开始（不能因为新功能把老行为弄坏）
  2 播放中：记录里是「哪首歌 + 播到第几秒」
  3 刷新页面：默认选中的是上次那首，并且自动从上次的位置接着播（v2.4.1 起）
  4 暂停再按播放键：位置不丢、不是从头
  5 手动换歌：记录立刻换成新歌，不会把旧进度带过去
  6 播到头 / 刚开头：位置归零，但「是哪首歌」还记着（v2.2.2 起不再删记录）
  7 记录里的歌已经不在曲库里：回退第一首，不报错
  8 换了歌但没听满 3 秒就关页面：下次打开还是那首新歌（v2.2.2 新增）
浏览器不让页面自动出声时的「继续播放」按钮，见 tests/resume_auto_check.py。

用法：python tests/resume_check.py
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


def fresh(pg):
    """清掉断点记录后重新加载，模拟「第一次打开」"""
    pg.evaluate("localStorage.removeItem('dj.resume')")
    pg.reload(wait_until="domcontentloaded")
    pg.wait_for_function(READY, timeout=15000)
    pg.wait_for_timeout(500)


def fmt(t):
    """跟页面里的 fmt() 一样：m:ss（超过一小时 h:mm:ss）"""
    t = int(t)
    h, m, s = t // 3600, t % 3600 // 60, t % 60
    return ("%d:%02d:%02d" % (h, m, s)) if h else ("%d:%02d" % (m, s))


def state(pg):
    return pg.evaluate("""() => ({
        bvid: S.cur && S.cur.bvid,
        title: S.cur && S.cur.title,
        first: S.videos[0].bvid,
        nowSt: document.getElementById('nowSt').textContent,
        time: document.getElementById('time').textContent,
        seek: +document.getElementById('seek').value,
        paused: au.paused,
        cur: curTime(),
        dur: totalDur(),
        rs: localStorage.getItem('dj.resume'),
    })""")


with sync_playwright() as p:
    br = p.chromium.launch(channel="chrome",
                           args=["--autoplay-policy=no-user-gesture-required"])
    pg = br.new_page(viewport={"width": 1440, "height": 900})
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.on("console", lambda m: errs.append("console:" + m.text) if m.type == "error" else None)

    pg.goto(URL, wait_until="domcontentloaded")
    pg.wait_for_function(READY, timeout=15000)

    # ---- 1 没记录：老行为不变 ----
    fresh(pg)
    s = state(pg)
    chk("没有记录时默认选中第一首、进度在开头",
        s["bvid"] == s["first"] and s["seek"] == 0 and "按播放键开始" in s["nowSt"],
        "当前=%s seek=%d 提示=%r" % (s["title"], s["seek"], s["nowSt"]))

    # ---- 2 播放中记录「哪首 + 第几秒」 ----
    pg.evaluate("() => play(S.videos[1])")
    pg.wait_for_function("au.currentTime > 1", timeout=30000)
    pg.evaluate("seekTo(90)")
    pg.wait_for_timeout(2500)
    s = state(pg)
    rs = pg.evaluate("() => JSON.parse(localStorage.getItem('dj.resume') || 'null')")
    chk("播放中把「哪首歌 + 播到第几秒」写进记录",
        bool(rs) and rs.get("bvid") == s["bvid"] and 88 <= rs.get("t", 0) <= 96,
        "记录=%s 实际=%.1fs" % (rs, s["cur"]))

    # ---- 3 刷新：选回那首歌，并且自动从上次的秒数接着播（v2.4.1）----
    rs_before = pg.evaluate("() => JSON.parse(localStorage.getItem('dj.resume') || 'null')")
    want = rs_before["t"]
    pg.reload(wait_until="domcontentloaded")
    pg.wait_for_function(READY, timeout=15000)
    pg.wait_for_function("!au.paused && curTime() > 0.5", timeout=30000)
    pg.wait_for_timeout(800)
    s = state(pg)
    chk("刷新后默认选中的是上次那首歌（不是第一首）",
        s["bvid"] == rs_before["bvid"] and s["bvid"] != s["first"],
        "当前=%s 第一首=%s" % (s["title"], s["first"]))
    chk("刷新后自动从上次的位置接着播（不是从头）",
        want - 3 <= s["cur"] <= want + 15,
        "接着播到 %.1fs（上次 %ds）" % (s["cur"], want))
    chk("已经在放，续播按钮自动收起",
        pg.evaluate("() => document.getElementById('resumeBar').hidden") is True)
    pg.screenshot(path=os.path.join(SHOTS, "resume_restored.png"))

    # ---- 4 暂停再按播放键：位置不丢（v2.4.1 之前是「按播放键才接上」）----
    pg.click("#btnPlay")                       # 暂停
    pg.wait_for_timeout(500)
    s = state(pg)
    chk("按播放键暂停后位置没被重置",
        s["paused"] and abs(s["cur"] - want) < 20,
        "停在 %.1fs（上次 %ds）" % (s["cur"], want))
    pg.click("#btnPlay")                       # 继续
    pg.wait_for_function("!au.paused", timeout=15000)
    pg.wait_for_timeout(600)
    s = state(pg)
    chk("再按播放键接着放（不是从头）",
        want - 3 <= s["cur"] <= want + 30,
        "接着播到 %.1fs / 总 %.0fs（上次 %ds）" % (s["cur"], s["dur"], want))

    # ---- 5 手动换歌：记录立刻换成新歌 ----
    pg.evaluate("() => play(S.videos[0])")
    pg.wait_for_function("!au.paused && au.currentTime > 0.3", timeout=30000)
    pg.wait_for_timeout(700)
    stale = pg.evaluate("() => { const o = JSON.parse(localStorage.getItem('dj.resume') || 'null'); return o && o.bvid; }")
    chk("手动换歌后记录立刻换成新歌（旧进度不带过去）", stale == s["first"],
        "记录里的歌=%s（第一首=%s）" % (stale, s["first"]))
    pg.evaluate("seekTo(30)")
    pg.wait_for_timeout(2000)
    rs2 = pg.evaluate("() => JSON.parse(localStorage.getItem('dj.resume') || 'null')")
    chk("换歌后记录跟着换成新歌",
        bool(rs2) and rs2.get("bvid") == s["first"] and 28 <= rs2.get("t", 0) <= 36,
        "记录=%s" % rs2)

    # ---- 6 播到头 / 刚开头：位置归零，但歌还记着 ----
    pg.evaluate("seekTo(totalDur() - 2)")
    pg.wait_for_timeout(1200)
    pg.evaluate("saveResume(true)")
    rs_end = pg.evaluate("() => JSON.parse(localStorage.getItem('dj.resume') || 'null')")
    chk("播到结尾时位置归零、但歌还记着",
        bool(rs_end) and rs_end.get("bvid") == s["first"] and rs_end.get("t") == 0,
        "记录=%s" % rs_end)
    pg.evaluate("seekTo(1)")
    pg.wait_for_timeout(800)
    pg.evaluate("saveResume(true)")
    rs_beg = pg.evaluate("() => JSON.parse(localStorage.getItem('dj.resume') || 'null')")
    chk("刚开头 3 秒内不会把记录抹掉",
        bool(rs_beg) and rs_beg.get("bvid") == s["first"],
        "记录=%s" % rs_beg)

    # ---- 8 换了歌但没听满 3 秒就关页面：下次打开还是那首新歌 ----
    pg.evaluate("() => { localStorage.removeItem('dj.resume'); play(S.videos[2]); }")
    pg.wait_for_timeout(400)
    picked = pg.evaluate("() => S.cur.bvid")
    pg.reload(wait_until="domcontentloaded")
    pg.wait_for_function(READY, timeout=15000)
    pg.wait_for_timeout(600)
    s8 = state(pg)
    chk("换了歌没听满 3 秒就关页面，下次打开还是那首新歌",
        s8["bvid"] == picked and "上次听的是这首" in s8["nowSt"],
        "当前=%s 提示=%r" % (s8["title"], s8["nowSt"]))

    # ---- 7 记录里的歌不在曲库了 ----
    pg.evaluate("localStorage.setItem('dj.resume', JSON.stringify({bvid:'BV1NOTEXIST', t:120}))")
    pg.reload(wait_until="domcontentloaded")
    pg.wait_for_function(READY, timeout=15000)
    pg.wait_for_timeout(600)
    s = state(pg)
    chk("记录里的歌不在曲库时回退第一首", s["bvid"] == s["first"] and s["seek"] == 0,
        "当前=%s" % s["title"])

    chk("控制台无报错", not errs, "; ".join(errs[:3]))
    br.close()

bad = [r for r in results if not r["ok"]]
print("\n%d 项检查，失败 %d 项" % (len(results), len(bad)))
raise SystemExit(1 if bad else 0)
