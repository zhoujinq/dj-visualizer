# -*- coding: utf-8 -*-
"""断点续播在「真实浏览器 profile + 整个浏览器重启」下到底存不存得住。

用法：python tests/resume_persist_check.py
前置：本地服务已在 http://127.0.0.1:8765/ 运行（tools/make_local.py 产物）
"""
import os
import shutil

from playwright.sync_api import sync_playwright

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UDD = os.path.join(BASE, "shots", "_rsprofile")
URL = "http://127.0.0.1:8765/"
READY = "window.LIBRARY && document.querySelectorAll('#list .it').length>0"
ARGS = ["--autoplay-policy=no-user-gesture-required"]

results = []


def chk(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("  ✓ " if ok else "  ✗ ") + name + ("  " + detail if detail else ""), flush=True)


def rec(pg):
    return pg.evaluate("() => JSON.parse(localStorage.getItem('dj.resume') || 'null')")


def open_ctx(p):
    return p.chromium.launch_persistent_context(UDD, channel="chrome", args=ARGS,
                                               viewport={"width": 1440, "height": 900})


shutil.rmtree(UDD, ignore_errors=True)

# ---------- 第一轮：播到一半，关掉整个浏览器 ----------
with sync_playwright() as p:
    ctx = open_ctx(p)
    pg = ctx.pages[0] if ctx.pages else ctx.new_page()
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(URL, wait_until="domcontentloaded")
    pg.wait_for_function(READY, timeout=20000)
    pg.evaluate("() => play(S.videos[1])")
    pg.wait_for_function("au.currentTime > 1", timeout=30000)
    pg.evaluate("seekTo(120)")
    pg.wait_for_timeout(2500)
    r1 = rec(pg)
    chk("第一次：播放中写进了记录", bool(r1) and 118 <= r1.get("t", 0) <= 135, "记录=%s" % r1)
    chk("第一次：控制台无报错", not errs, str(errs[:2]))
    ctx.close()          # ← 整个浏览器进程关掉（不是只关标签页）

# ---------- 第二轮：同一 profile 重新起 ----------
with sync_playwright() as p:
    ctx = open_ctx(p)
    pg = ctx.pages[0] if ctx.pages else ctx.new_page()
    pg.goto(URL, wait_until="domcontentloaded")
    pg.wait_for_function(READY, timeout=20000)
    pg.wait_for_function("!au.paused && curTime() > 0.5", timeout=30000)   # v2.4.1：进页面自动接着播
    pg.wait_for_timeout(900)
    r2 = rec(pg)
    cur_t = pg.evaluate("() => curTime()")
    cur = pg.evaluate("() => S.cur && S.cur.title")
    chk("重启浏览器后记录还在", bool(r2), "记录=%s" % r2)
    chk("重启后自动从上次的位置接着播（不是从头）",
        118 <= cur_t <= 145, "接着播到 %.1fs 当前=%s" % (cur_t, cur))

    # 换一首、没听满 3 秒就关浏览器 —— 下次打开必须是这首新歌
    pg.evaluate("() => play(S.videos[3])")
    pg.wait_for_timeout(400)
    picked = pg.evaluate("() => S.cur.bvid")
    ctx.close()

# ---------- 第三轮：重开，验证「换了歌也记得住」 ----------
with sync_playwright() as p:
    ctx = open_ctx(p)
    pg = ctx.pages[0] if ctx.pages else ctx.new_page()
    pg.goto(URL, wait_until="domcontentloaded")
    pg.wait_for_function(READY, timeout=20000)
    pg.wait_for_timeout(900)
    r3 = rec(pg)
    tip3 = pg.evaluate("() => document.getElementById('nowSt').textContent")
    cur3 = pg.evaluate("() => S.cur && S.cur.bvid")
    chk("换了歌没听满 3 秒就关浏览器，重开还是那首新歌",
        bool(r3) and r3.get("bvid") == picked and cur3 == picked and "上次听的是这首" in tip3,
        "记录=%s 当前=%s 提示=%r" % (r3, cur3, tip3))

    # 换个 host（localhost）就是另一个源 —— 记录读不到，用来说明「换了地址就没记忆」
    pg.goto("http://localhost:8765/", wait_until="domcontentloaded")
    pg.wait_for_function(READY, timeout=20000)
    pg.wait_for_timeout(700)
    chk("换成 localhost 就是另一个源（预期读不到记录）", rec(pg) is None)
    ctx.close()

shutil.rmtree(UDD, ignore_errors=True)

bad = [r for r in results if not r[1]]
print("\n%d 项检查，失败 %d 项" % (len(results), len(bad)), flush=True)
raise SystemExit(1 if bad else 0)
