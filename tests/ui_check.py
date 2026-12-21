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

        # 2) 标题必须有辨识度：不能有两首同名（18 首「金融DJ电台」曾全部重名）
        titles = await pg.evaluate("() => S.videos.map(v => v.title)")
        dupes = sorted({t for t in titles if titles.count(t) > 1})
        print("标题 %d 个，去重后 %d 个" % (len(titles), len(set(titles))))
        assert not dupes, "有重名标题，列表里分不清是哪首：%s" % dupes

        # 3) 播放量：每首都要有值，列表按播放量从高到低排，最高那首标「最热」
        plays = await pg.evaluate("() => S.videos.map(v => v.play || 0)")
        print("播放量：最高 %d / 最低 %d / 缺值 %d 个"
              % (max(plays), min(plays), sum(1 for p in plays if p <= 0)))
        assert min(plays) > 0, "有歌没有播放量：%s" % [
            v for v in await pg.evaluate("() => S.videos.map(v => [v.bvid, v.play])")
            if not v[1]]
        order = await pg.evaluate("""() => Array.from(document.querySelectorAll('#list .it .m'))
            .map(e => e.textContent)""")
        plays_ui = await pg.evaluate("""() => visible().map(v => v.play)""")
        assert plays_ui == sorted(plays_ui, reverse=True), "列表没按播放量倒序：%s" % plays_ui
        assert order and all("播放" in m for m in order), "列表里没显示播放量：%s" % order[:3]
        assert sum(1 for m in order if "最热" in m) == 1, "「最热」标记应恰好 1 个：%s" % order[:3]

        # 4) 逐个点分类 chip：列表条数必须等于 chip 上的数字，主题必须跟着切
        chips = await pg.evaluate("""() => Array.from(document.querySelectorAll('#chans .chip'))
            .map(b => b.textContent.trim())""")
        # 每个 chip 都必须完整露在侧栏里（曾因横向滚动 + 隐藏滚动条，最后一个被截断看不见）
        clipped = await pg.evaluate("""() => {
            const box = document.getElementById('chans').getBoundingClientRect();
            return Array.from(document.querySelectorAll('#chans .chip'))
                .filter(b => b.getBoundingClientRect().right > box.right + 1)
                .map(b => b.textContent.trim());
        }""")
        assert not clipped, "有分类 chip 被截断看不见：%s" % clipped
        print("分类 chip：%s（全部完整可见）" % chips)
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

        # 5) lofi：背景视频要真的在播，且是慢放版（≈15s，原速版是 7.5s）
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

        # 6) 古典：9 张轮播图要真的加载出来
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
