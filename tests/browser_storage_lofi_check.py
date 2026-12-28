# -*- coding: utf-8 -*-
"""无头浏览器验收：localStorage 写入失败时页面仍可用，以及 v4.3 lofi 背景的本机循环 / 退回逻辑。

完全离线：自己在本机起静态服务托管仓库根目录，外部网络请求一律拦掉。
截图写到环境变量 DJ_QA_DIR 指定的目录（默认系统临时目录下 dj-visualizer-qa），不进仓库。

用法：python tests/browser_storage_lofi_check.py
依赖：playwright + 本机 Chrome/Chromium（可用 CHROME 环境变量指定路径）
"""
import functools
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
    serve_live = False

    def log_message(self, *a):
        pass

    def translate_path(self, path):
        # 模拟本机放了直播间循环：用仓库里的书桌循环顶替这个文件名，不往仓库写文件
        if self.serve_live and path.split("?")[0] == "/media/lofigirl-live-loop.mp4":
            return os.path.join(BASE, "media", "lofi-girl-study.mp4")
        return super().translate_path(path)


def start_server(serve_live=False):
    handler = type("H", (Quiet,), {"serve_live": serve_live})
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(handler, directory=BASE))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, "http://127.0.0.1:%d/" % srv.server_address[1]


BLOCK_WRITES = "Storage.prototype.setItem = function () { throw new DOMException('quota', 'QuotaExceededError'); };"


def open_page(browser, url, init=None, nobg=False):
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    ctx.route("**/*", lambda route: route.continue_()
              if route.request.url.startswith("http://127.0.0.1:") else route.abort())
    if nobg:
        ctx.add_init_script("try{localStorage.setItem('dj.nobg','1')}catch(e){}")
    if init:
        ctx.add_init_script(init)
    pg = ctx.new_page()
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(url, wait_until="load")
    pg.wait_for_timeout(2200)
    return ctx, pg, errs


def animated(pg):
    a = pg.evaluate("document.getElementById('cv').toDataURL()")
    pg.wait_for_timeout(700)
    return a != pg.evaluate("document.getElementById('cv').toDataURL()")


def bg_src(pg):
    return pg.evaluate("(document.getElementById('bgv').getAttribute('src') || '')")


def main():
    os.makedirs(QA_DIR, exist_ok=True)
    srv, url = start_server()
    live_srv, live_url = start_server(serve_live=True)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=CHROME) if CHROME else p.chromium.launch()

            # 1) 启动时 localStorage 写不进去（配额满 / 被禁）
            ctx, pg, errs = open_page(browser, url, BLOCK_WRITES)
            check("存储写不进去时启动无脚本错误", not errs, errs)
            check("存储写不进去时动画循环仍在跑", animated(pg))
            check("存储写不进去时桌面曲库仍默认展开",
                  pg.evaluate("document.getElementById('lib').classList.contains('open')"))
            fx_before = pg.evaluate("document.body.classList.contains('fx')")
            pg.keyboard.press("r")
            pg.wait_for_timeout(200)
            check("存储写不进去时切换播放模式，按钮高亮跟着变",
                  pg.evaluate("S.mode") == "one" and
                  pg.evaluate("[...document.querySelectorAll('#modes .bt.on')].map(b => b.dataset.mode).join()") == "one")
            try:
                pg.evaluate("toggleFx()")
            except Exception as e:
                errs.append("toggleFx: " + str(e).splitlines()[0])
            pg.wait_for_timeout(200)
            pg.wait_for_timeout(200)
            fx_after = pg.evaluate("document.body.classList.contains('fx')")
            fx_label = pg.evaluate("document.getElementById('btnFx').textContent")
            check("存储写不进去时仍能关闭微动效",
                  fx_before is True and fx_after is False and fx_label == "关闭",
                  "before=%s after=%s label=%s" % (fx_before, fx_after, fx_label))
            try:
                pg.evaluate("toggleBg()")
            except Exception as e:
                errs.append("toggleBg: " + str(e).splitlines()[0])
            pg.wait_for_timeout(200)
            check("存储写不进去时隐藏背景，按钮状态同步",
                  pg.evaluate("document.body.classList.contains('nobg') && document.getElementById('btnBg').classList.contains('on')"))
            check("存储写不进去时操作过程无脚本错误", not errs, errs)
            pg.screenshot(path=os.path.join(QA_DIR, "r36-storage-blocked.png"))
            ctx.close()

            # 2) 上次隐藏了背景，且存储写不进去：恢复隐藏状态时不能中断启动
            ctx, pg, errs = open_page(browser, url, BLOCK_WRITES, nobg=True)
            check("恢复隐藏背景且存储写不进去时无脚本错误", not errs, errs)
            ctx.close()

            # 3) 正常情况下偏好仍会写入
            ctx, pg, errs = open_page(browser, url)
            pg.keyboard.press("r")
            pg.wait_for_timeout(200)
            check("存储正常时播放模式仍会记住", pg.evaluate("localStorage.getItem('dj.mode')") == "one")
            ctx.close()

            # 4) v4.3：没有本机直播间循环时，lofi 退回书桌看书循环
            ctx, pg, errs = open_page(browser, url)
            pg.keyboard.press("2")
            pg.wait_for_timeout(1500)
            src = bg_src(pg)
            check("没有本机直播间循环时 lofi 退回书桌看书循环", src.endswith("media/lofi-girl-study.mp4"), src)
            check("退回后背景视频处于显示状态", pg.evaluate("document.getElementById('bgv').classList.contains('on')"))
            ctx.close()

            # 5) v4.3：本机有直播间循环时优先播放它
            ctx, pg, errs = open_page(browser, live_url)
            pg.keyboard.press("2")
            pg.wait_for_timeout(1500)
            src = bg_src(pg)
            check("本机有直播间循环时 lofi 优先播放它", src.endswith("media/lofigirl-live-loop.mp4"), src)
            ctx.close()
            browser.close()
    finally:
        srv.shutdown()
        live_srv.shutdown()

    passed = sum(1 for _, ok in results if ok)
    print("\n%d/%d 通过，截图目录：%s" % (passed, len(results), QA_DIR))
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
