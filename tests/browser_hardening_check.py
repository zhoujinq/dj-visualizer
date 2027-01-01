# -*- coding: utf-8 -*-
"""v4.2.1 无头浏览器验收：页面加载、损坏的本地存储、组合键、桌面/移动端布局。

完全离线：自己在本机起静态服务托管仓库根目录，外部网络请求一律拦掉。
截图写到环境变量 DJ_QA_DIR 指定的目录（默认系统临时目录下 dj-visualizer-qa），不进仓库。

用法：python tests/browser_hardening_check.py
依赖：playwright + 本机 Chrome/Chromium（可用 CHROME 环境变量指定路径）
"""
import functools
import json
import http.server
import os
import sys
import tempfile
import threading

from playwright.sync_api import sync_playwright

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
QA_DIR = os.environ.get("DJ_QA_DIR") or os.path.join(tempfile.gettempdir(), "dj-visualizer-qa")
CHROME = os.environ.get("CHROME") or ("/usr/bin/google-chrome" if os.path.exists("/usr/bin/google-chrome") else None)

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(("PASS " if ok else "FAIL ") + name + ("  " + str(detail) if detail else ""))


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def start_server():
    handler = functools.partial(Quiet, directory=BASE)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, "http://127.0.0.1:%d/" % srv.server_address[1]


def open_page(browser, url, viewport, init=None, mobile=False):
    ctx = browser.new_context(viewport=viewport, is_mobile=mobile, has_touch=mobile)
    # 离线：只放行本机
    ctx.route("**/*", lambda route: route.continue_()
              if route.request.url.startswith("http://127.0.0.1:") else route.abort())
    if init:
        ctx.add_init_script("try{" + init + "}catch(e){}")
    pg = ctx.new_page()
    errs = []
    pg.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
    pg.on("console", lambda m: errs.append("console.error: " + m.text + " " + (m.location or {}).get("url", ""))
              if m.type == "error" else None)
    pg.on("response", lambda r: errs.append("http %d %s" % (r.status, r.url)) if r.status >= 400 else None)
    pg.goto(url, wait_until="load")
    pg.wait_for_timeout(2500)
    return ctx, pg, errs


def real_errors(errs):
    # 静态服务没有 /api/library，页面探测本地服务时的 404 是预期行为
    # 被测试拦掉的外部请求（CDN 音频等）是离线测试自己造成的，不算页面错误
    # v4.3 起 lofi 主题会探测本机的 media/lofigirl-live-loop.mp4（有版权，不进仓库），
    # 仓库检出里没有这个文件，404 是预期行为，页面会退回书桌看书循环
    return [e for e in errs if "/api/library" not in e and "ERR_FAILED" not in e
            and "lofigirl-live-loop.mp4" not in e]


def items(pg):
    return pg.evaluate("document.querySelectorAll('#list .it').length")


def main():
    os.makedirs(QA_DIR, exist_ok=True)
    srv, url = start_server()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=CHROME) if CHROME else p.chromium.launch()

            # 1) 桌面 / 移动端正常加载
            for name, vp, mobile in (("desktop", {"width": 1440, "height": 900}, False),
                                     ("mobile", {"width": 390, "height": 844}, True)):
                ctx, pg, errs = open_page(browser, url, vp, mobile=mobile)
                n = items(pg)
                check(name + " 曲库渲染出歌曲", n > 0, "items=%d" % n)
                sw = pg.evaluate("document.documentElement.scrollWidth")
                check(name + " 无横向溢出", sw <= vp["width"], "scrollWidth=%d" % sw)
                bad = real_errors(errs)
                check(name + " 无页面脚本错误", not bad, bad)
                pg.screenshot(path=os.path.join(QA_DIR, "v421-%s.png" % name))
                ctx.close()

            # 2) 收藏存储损坏：页面仍要能起来
            for label, init in (("坏 JSON", "localStorage.setItem('dj.favs','{bad')"),
                                ("不是数组", "localStorage.setItem('dj.favs','{\"a\":1}')"),
                                ("混入非字符串", "localStorage.setItem('dj.favs','[1,null,\"BV1PW1gB2EFZ\"]')")):
                ctx, pg, errs = open_page(browser, url, {"width": 1280, "height": 800}, init)
                n = items(pg)
                bad = [e for e in errs if e.startswith("pageerror")]
                check("收藏存储损坏（%s）页面仍渲染曲库" % label, n > 0 and not bad, "items=%d %s" % (n, bad))
                if label == "坏 JSON":
                    pg.screenshot(path=os.path.join(QA_DIR, "v421-bad-favs.png"))
                # 点一次收藏，确认还能正常写入
                pg.evaluate("document.querySelector('#list .it .fav').click()")
                fav = pg.evaluate("localStorage.getItem('dj.favs')")
                try:
                    arr = json.loads(fav)
                except Exception:
                    arr = None
                # 写入后必须是合法的字符串数组；原本已收藏的第一首被点掉也算正常
                ok = isinstance(arr, list) and all(isinstance(x, str) for x in arr)
                if label != "混入非字符串":
                    ok = ok and len(arr) == 1
                check("收藏存储损坏（%s）后仍可正常写入收藏" % label, ok, fav)
                backups = pg.evaluate("""() => Object.keys(localStorage)
                    .filter(k => k.startsWith('dj.favs.unreadable.'))
                    .map(k => localStorage.getItem(k))""")
                original = {"坏 JSON": ["{bad"], "不是数组": ['{"a":1}'], "混入非字符串": []}[label]
                check("收藏存储（%s）原文保留情况正确" % label, backups == original, backups)
                ctx.close()

            # 3) 组合键不触发站内快捷键
            ctx, pg, errs = open_page(browser, url, {"width": 1280, "height": 800})
            pg.keyboard.press("Control+r")
            pg.wait_for_timeout(200)
            check("Ctrl+R 不切换到单曲循环", pg.evaluate("localStorage.getItem('dj.mode')") != "one",
                  pg.evaluate("localStorage.getItem('dj.mode')"))
            pg.keyboard.press("Control+s")
            pg.wait_for_timeout(200)
            check("Ctrl+S 不切换到随机播放", pg.evaluate("localStorage.getItem('dj.mode')") != "shuffle",
                  pg.evaluate("localStorage.getItem('dj.mode')"))
            pg.keyboard.press("r")
            pg.wait_for_timeout(200)
            check("单按 R 仍切换到单曲循环", pg.evaluate("localStorage.getItem('dj.mode')") == "one")
            ctx.close()

            # 4) 主题切换与窄屏曲库抽屉
            ctx, pg, errs = open_page(browser, url, {"width": 390, "height": 844}, mobile=True)
            pg.keyboard.press("2")
            pg.wait_for_timeout(1200)
            check("按 2 切到 lofi 主题", pg.evaluate("localStorage.getItem('dj.theme')") == "lofi")
            pg.screenshot(path=os.path.join(QA_DIR, "v421-mobile-lofi.png"))
            pg.keyboard.press("3")
            pg.wait_for_timeout(1200)
            check("按 3 切到古典主题", pg.evaluate("localStorage.getItem('dj.theme')") == "classical")
            pg.screenshot(path=os.path.join(QA_DIR, "v421-mobile-classical.png"))
            pg.click("#btnLib")
            pg.wait_for_timeout(600)
            check("窄屏打开曲库抽屉", pg.evaluate("document.getElementById('lib').classList.contains('open')"))
            sw = pg.evaluate("document.documentElement.scrollWidth")
            check("窄屏打开曲库后无横向溢出", sw <= 390, "scrollWidth=%d" % sw)
            pg.screenshot(path=os.path.join(QA_DIR, "v421-mobile-library.png"))
            bad = real_errors(errs)
            check("主题切换与抽屉过程无脚本错误", not bad, bad)
            ctx.close()
            browser.close()
    finally:
        srv.shutdown()

    passed = sum(1 for _, ok in results if ok)
    print("\n%d/%d 通过，截图目录：%s" % (passed, len(results), QA_DIR))
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
