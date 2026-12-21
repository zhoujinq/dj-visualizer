# -*- coding: utf-8 -*-
"""UI 回归验证：分类筛选、点分类自动切主题、lofi 慢放、加歌入口已删除。

用法：python tests/ui_check.py
产物：shots/ui_lofi.png、shots/ui_classical.png
"""
import asyncio
import http.server
import os
import threading

from playwright.async_api import async_playwright

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(BASE, "static")
IMG = os.path.join(BASE, "dist", "img")
MEDIA = os.path.join(BASE, "dist", "media")


class Handler(http.server.SimpleHTTPRequestHandler):
    def translate_path(self, path):
        path = path.split("?")[0].split("#")[0]
        if path in ("/", "/index.html"):
            return os.path.join(STATIC, "index.html")
        if path in ("/library.js", "/viz.js"):
            return os.path.join(STATIC, path[1:])
        if path.startswith("/img/"):
            return os.path.join(IMG, path[len("/img/"):].replace("/", os.sep))
        if path.startswith("/media/"):
            return os.path.join(MEDIA, path[len("/media/"):].replace("/", os.sep))
        return os.path.join(STATIC, "nope")

    def log_message(self, *a):
        pass

    def handle_error(self, request, client_address):
        pass


def serve():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


CLICK_CHIP = """(n) => {
    const b = Array.from(document.querySelectorAll('#chans .chip'))
        .find(x => x.textContent.trim().startsWith(n + ' '));
    if (!b) throw new Error('找不到分类 chip: ' + n);
    b.click();
}"""


async def main():
    srv, port = serve()
    errors = []
    async with async_playwright() as p:
        br = await p.chromium.launch(channel="chrome", args=[
            "--autoplay-policy=no-user-gesture-required", "--enable-webgl",
            "--ignore-gpu-blocklist"])
        pg = await br.new_page(viewport={"width": 1440, "height": 900})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        await pg.goto("http://127.0.0.1:%d/" % port)
        await pg.wait_for_timeout(1500)

        # 1) 加歌入口必须已经删干净，无效的「刷新曲库」按钮也要藏掉
        gone = await pg.evaluate("""() => ({
            addBox: document.getElementById('add') === null,
            addInput: document.getElementById('addUrl') === null,
            addBtn: document.getElementById('addBtn') === null,
            addFn: typeof addVideo === 'undefined',
            refreshHidden: getComputedStyle(document.getElementById('btnRefresh')).display === 'none',
        })""")
        print("加歌入口已删除：%s" % gone)
        assert all(gone.values()), "加歌入口或无效按钮没删干净：%s" % gone

        # 2) 逐个点分类 chip：列表条数必须等于 chip 上的数字，主题必须跟着切
        chips = await pg.evaluate("""() => Array.from(document.querySelectorAll('#chans .chip'))
            .map(b => b.textContent.trim())""")
        print("分类 chip：%s" % chips)
        for label in chips:
            name, want = label.rsplit(" ", 1)
            want = int(want)
            await pg.evaluate(CLICK_CHIP, name)
            await pg.wait_for_timeout(350)
            got = await pg.evaluate("() => document.querySelectorAll('#list .it').length")
            theme = await pg.evaluate("() => S.theme")
            print("  点「%s」→ 列表 %d 首（应 %d） 主题=%s" % (name, got, want, theme))
            assert got == want, "分类「%s」筛出 %d 首，应为 %d 首" % (name, got, want)
            if name in ("DJ", "lofi", "古典"):
                want_theme = {"DJ": "dj", "lofi": "lofi", "古典": "classical"}[name]
                assert theme == want_theme, "点「%s」后主题是 %s，应为 %s" % (name, theme, want_theme)

        # 3) lofi：背景视频要真的在播，且是慢放版（≈15s，原速版是 7.5s）
        await pg.evaluate(CLICK_CHIP, "lofi")
        await pg.wait_for_timeout(2500)
        v = await pg.evaluate("""() => {
            const b = document.getElementById('bgv');
            return {dur: b.duration, playing: !b.paused, rate: b.playbackRate,
                    on: b.classList.contains('on'), cur: b.currentTime};
        }""")
        print("lofi 背景视频：时长 %.1fs 播放中=%s 倍速=%.2f" % (v["dur"], v["playing"], v["rate"]))
        assert v["on"] and v["playing"], "lofi 背景视频没在播"
        assert 13.0 <= v["dur"] <= 17.0, "lofi 循环片时长 %.1fs，不是慢放版（应约 15s）" % v["dur"]
        await pg.screenshot(path=os.path.join(BASE, "shots", "ui_lofi.png"))

        # 4) 古典：9 张轮播图要真的加载出来
        await pg.evaluate(CLICK_CHIP, "古典")
        await pg.wait_for_timeout(2500)
        imgs = await pg.evaluate("""() => Array.from(document.querySelectorAll('#bgi img'))
            .map(i => ({src: i.getAttribute('src'), ok: i.complete && i.naturalWidth > 0}))""")
        loaded = sum(1 for i in imgs if i["ok"])
        print("古典轮播图：%d 张，已加载 %d 张" % (len(imgs), loaded))
        assert len(imgs) == 9, "古典轮播图应为 9 张，实际 %d" % len(imgs)
        assert loaded >= 2, "古典轮播图没加载出来：%s" % imgs
        await pg.screenshot(path=os.path.join(BASE, "shots", "ui_classical.png"))

        await br.close()
    srv.shutdown()

    real = [e for e in errors if "404" not in e]
    assert not real, "页面报错：%s" % real[:3]
    print("UI 回归通过 ✓")


if __name__ == "__main__":
    asyncio.run(main())
