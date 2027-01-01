# -*- coding: utf-8 -*-
"""无头浏览器验收：localStorage 写入失败时页面仍可用，以及 v4.3 lofi 背景的本机循环 / 退回逻辑。

完全离线：自己在本机起静态服务托管仓库根目录，外部网络请求一律拦掉。
截图写到环境变量 DJ_QA_DIR 指定的目录（默认系统临时目录下 dj-visualizer-qa），不进仓库。

用法：python tests/browser_storage_lofi_check.py
依赖：playwright + 本机 Chrome/Chromium（可用 CHROME 环境变量指定路径）
"""
import functools
import json
import http.server
import os
import sys
import tempfile
import threading

from playwright.sync_api import TimeoutError as PWTimeout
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


def quick_page(browser, url, init=None, local_disk=False):
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    ctx.route("**/*", lambda route: route.continue_()
              if route.request.url.startswith("http://127.0.0.1:") else route.abort())
    if local_disk:
        def local_library(route):
            with open(os.path.join(BASE, "library.js"), encoding="utf-8") as f:
                body = f.read()
            body += "\nwindow.LIBRARY.bases=['audio/'];\n"
            route.fulfill(status=200, content_type="application/javascript; charset=utf-8", body=body)
        ctx.route("**/library.js*", local_library)
        ctx.add_init_script(r"""
        (() => {
          const NativeAudio = window.Audio;
          window.diskProbes = [];
          window.Audio = function(src) {
            const audio = new NativeAudio();
            if (src !== undefined) audio.src = src;
            const desc = Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype, 'src');
            Object.defineProperty(audio, 'src', {
              configurable: true,
              get() { return desc.get.call(audio); },
              set(value) {
                const match = /^lofi-cafe\/recordings\//.test(String(value)) &&
                  decodeURIComponent(String(value)).match(/(\d+)\.(?:m4a|mp3)$/);
                if (!match) { desc.set.call(audio, value); return; }
                const k = Number(match[1]) - 1;
                window.diskProbes.push(k);
                const d = window.CAFE_DATA;
                const seconds = d.groups.pick[k].reduce((n, id) => n + d.tracks[id].ms, 0) / 1000;
                Object.defineProperty(audio, 'duration', {configurable: true, value: seconds});
                setTimeout(() => { if (audio.onloadedmetadata) audio.onloadedmetadata(); }, 0);
              }
            });
            return audio;
          };
        })();
        """)
    if init:
        ctx.add_init_script(init)
    pg = ctx.new_page()
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(url, wait_until="load")
    pg.wait_for_timeout(300)
    return ctx, pg, errs


def wait_until(pg, expression):
    try:
        pg.wait_for_function(expression, timeout=2000)
    except PWTimeout:
        pass


def check_radio_selection(browser, url):
    for mode in ("normal", "QuotaExceededError", "SecurityError"):
        ctx, pg, errs = quick_page(browser, url, "localStorage.setItem('dj.themeAuto','0');")
        try:
            for action, cat in (("button", "radio"), ("hash", "radio"), ("hash", "lofi")):
                pg.evaluate("""mode => {
                    history.replaceState(null, '', location.pathname);
                    setTheme('classical', false, false);
                    S.cat = '全部'; renderChans(); renderList();
                    S.themeAuto = false;
                    for (const id of ['chans', 'list']) {
                        const stale = document.createElement('div');
                        stale.className = 'stale-render';
                        document.getElementById(id).appendChild(stale);
                    }
                    if (mode !== 'normal' && !window.storageWasBlocked) {
                        window.storageWasBlocked = true;
                        const fail = () => { throw new DOMException('storage blocked', mode); };
                        if (mode === 'SecurityError')
                            Object.defineProperty(window, 'localStorage', {configurable: true, get: fail});
                        else
                            Storage.prototype.setItem = fail;
                    }
                }""", mode)
                before = len(errs)
                if action == "button":
                    pg.evaluate("document.getElementById('allRadio').click()")
                else:
                    pg.evaluate("cat => { location.hash = cat; }", cat)
                pg.wait_for_timeout(200)
                state = pg.evaluate("""() => ({
                    cat: S.cat, theme: S.theme, auto: S.themeAuto,
                    pressed: document.getElementById('allRadio').getAttribute('aria-pressed'),
                    stale: document.querySelectorAll('.stale-render').length,
                    active: [...document.querySelectorAll('#chans .chip.on')].map(e => e.textContent),
                    count: document.querySelectorAll('#list .it').length,
                    categoryOnly: [...document.querySelectorAll('#list .it')].every(e => {
                        const v = S.videos.find(v => v.bvid === e.dataset.bvid);
                        return v && (S.cat === 'radio' ? !!v.radio : v.cat === 'lofi');
                    }),
                    stored: (() => { try { return localStorage.getItem('dj.themeAuto'); }
                                     catch (e) { return 'blocked'; } })()
                })""")
                expected = {"normal": "1", "QuotaExceededError": "0", "SecurityError": "blocked"}[mode]
                ok = (state["cat"] == cat and state["theme"] == "lofi" and state["auto"] is True
                      and state["pressed"] == ("true" if cat == "radio" else "false")
                      and state["stale"] == 0 and state["count"] > 0 and state["categoryOnly"]
                      and len(state["active"]) == (1 if cat == "lofi" else 0)
                      and state["stored"] == expected and len(errs) == before)
                entry = "全部 CC0 电台按钮" if action == "button" else "#" + cat
                check("电台切换（%s，存储：%s）" % (entry, mode), ok,
                      "" if ok else json.dumps({"state": state, "errors": errs[before:]}, ensure_ascii=False))
        finally:
            ctx.close()


def check_cafe_storage(browser, url):
    # 第一组始终可读；移除第一组会触发保存，从而检查内存中实际保留了哪些 ID
    cases = [
        (None, []),
        ("[]", []),
        ('["cafe-pick-02","cafe-pick-04"]', ["cafe-pick-02", "cafe-pick-04"]),
        ("{}", []),
        ('{"0":"cafe-pick-02"}', []),
        ("3", []),
        ("null", []),
        ("true", []),
        ("false", []),
        ('"abc"', []),
        ("{bad", []),
        ('["cafe-pick-02",3,null,true,{},["cafe-pick-03"]]', ["cafe-pick-02"]),
    ]
    for stored, kept in cases:
        init = None if stored is None else "localStorage.setItem('dj.cafe.diskOff',%s);" % json.dumps(stored)
        ctx, pg, errs = quick_page(browser, url, init, local_disk=True)
        label = "未保存" if stored is None else stored
        try:
            wait_until(pg, """() => document.getElementById('cafeDialog') &&
                !document.getElementById('cfBindSet').disabled && S.videos.some(v => v.cafe)""")
            state = pg.evaluate("""() => {
                const ready = !!window.CafeDesk && !!document.getElementById('cafeDialog');
                if (!ready) return {ready: false};
                CafeDesk.openGroup('pick', 0);
                const opened = document.getElementById('cafeDialog').open;
                const loaded = CafeDesk.playableSets('pick').map(v => v.bvid);
                const probes = window.diskProbes.slice();
                window.confirm = () => true;
                document.getElementById('cfBindSet').click();
                return {ready: true, opened, loaded, probes};
            }""")
            if state.get("ready"):
                wait_until(pg, """() => {
                    try {
                        const a = JSON.parse(localStorage.getItem('dj.cafe.diskOff'));
                        return Array.isArray(a) && a.includes('cafe-pick-01');
                    } catch (e) { return false; }
                }""")
            saved = pg.evaluate("localStorage.getItem('dj.cafe.diskOff')")
            try:
                saved_value = json.loads(saved)
            except (TypeError, ValueError):
                saved_value = None
            ids = ["cafe-pick-%02d" % i for i in range(1, 5)]
            ok = (state.get("ready") and state.get("opened")
                  and state.get("loaded") == [i for i in ids if i not in kept]
                  and state.get("probes") == [i for i, name in enumerate(ids) if name not in kept]
                  and saved_value == kept + ["cafe-pick-01"] and not errs)
            backups = pg.evaluate("""() => Object.keys(localStorage)
                .filter(k => k.startsWith('dj.cafe.diskOff.unreadable.'))
                .map(k => localStorage.getItem(k))""")
            original = json.loads(stored) if stored not in (None, "{bad") else None
            unreadable = stored is not None and not isinstance(original, list)
            ok = ok and backups == ([stored] if unreadable else [])
            check("Lofi Cafe 硬盘录音记录（%s）" % label, ok,
                  "" if ok else json.dumps({"state": state, "saved": saved, "backups": backups, "errors": errs}, ensure_ascii=False))
        finally:
            ctx.close()

    ctx, pg, errs = quick_page(
        browser, url,
        "Object.defineProperty(window,'localStorage',{get(){throw new DOMException('blocked','SecurityError')}});",
        local_disk=True)
    try:
        wait_until(pg, """() => !!document.getElementById('cafeDialog') &&
            !document.getElementById('cfBindSet').disabled""")
        state = pg.evaluate("""() => {
            if (!window.CafeDesk || !document.getElementById('cafeDialog')) return {ready:false};
            CafeDesk.openGroup('pick', 0);
            return {ready:true, opened:document.getElementById('cafeDialog').open,
                    loaded:CafeDesk.playableSets('pick').length};
        }""")
        ok = state.get("ready") and state.get("opened") and state.get("loaded") == 4 and not errs
        check("Lofi Cafe 存储被禁时仍能打开面板", ok, "" if ok else str((state, errs)))
    finally:
        ctx.close()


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
            # 6) 电台切换与 Lofi Cafe 的存储异常
            check_radio_selection(browser, url)
            check_cafe_storage(browser, url)
            browser.close()
    finally:
        srv.shutdown()
        live_srv.shutdown()

    passed = sum(1 for _, ok in results if ok)
    print("\n%d/%d 通过，截图目录：%s" % (passed, len(results), QA_DIR))
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
