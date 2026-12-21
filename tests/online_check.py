# -*- coding: utf-8 -*-
"""线上验证：真实网络下，GitHub Pages 站点能否播、拖进度、切歌。

用法：python tests/online_check.py [url]
"""
import asyncio
import os
import sys

from playwright.async_api import async_playwright

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = sys.argv[1] if len(sys.argv) > 1 else "https://zhoujinq.github.io/dj-visualizer/"


async def main():
    # 素材可达性：lofi 循环视频 + 9 张古典轮播图
    import urllib.request
    for rel in ["media/lofi_loop.mp4"] + ["img/alps_%02d.jpg" % i for i in range(1, 10)]:
        url = URL.rstrip("/") + "/" + rel
        req = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(req, timeout=30) as resp:
            assert resp.status == 200, "%s 不可达（%s）" % (rel, resp.status)
            assert int(resp.headers.get("Content-Length", "0")) > 10000, "%s 体积异常" % rel
    print("素材可达：lofi 循环视频 + 9 张轮播图 ✓")

    errors = []
    async with async_playwright() as p:
        br = await p.chromium.launch(channel="chrome", args=[
            "--autoplay-policy=no-user-gesture-required", "--enable-webgl",
            "--ignore-gpu-blocklist"])
        pg = await br.new_page(viewport={"width": 1440, "height": 900})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        # 关键：library.js 是 <script src="library.js"> 子资源，CDN 缓存它比 Pages 部署慢得多。
        # 只给页面 URL 加 ?v= 穿透不了子资源（v1.1.0 发布后第一次跑就栽在这：远端文件已对，
        # 页面却仍拿到 v1.0.1 的曲库）。这里直接拦请求改写成带时间戳的地址。
        import time as _t
        stamp = int(_t.time())
        await pg.route("**/library.js", lambda route: route.continue_(
            url=route.request.url.split("?")[0] + "?v=%d" % stamp))
        await pg.goto(URL + "?v=%d" % stamp)
        await pg.wait_for_timeout(2500)

        st = await pg.evaluate("""() => ({
            n: S.videos.length, gl: useViz, parts: S.videos[0].parts.length,
            cats: Array.from(new Set(S.videos.map(v => v.cat))).sort(),
            maxTitle: Math.max(...S.videos.map(v => [...v.title].length)),
            uniqTitle: new Set(S.videos.map(v => v.title)).size,
            minPlay: Math.min(...S.videos.map(v => v.play || 0)),
            theme: S.theme, slides: (LIBRARY.slides || []).length, lofi: !!LIBRARY.lofi,
            gate: document.getElementById('gate') === null,
            preselected: !!S.cur && document.querySelectorAll('#list .it.cur').length === 1,
            silent: au.paused && !au.src,
            vol: +document.getElementById('vol').value, volume: au.volume,
        })""")
        print("曲库 %d 首 / 首曲 %d 段 / WebGL=%s / 分类=%s / 最长标题=%d 字 / 轮播图=%d / lofi视频=%s"
              % (st["n"], st["parts"], st["gl"], st["cats"], st["maxTitle"], st["slides"], st["lofi"]))
        assert st["n"] >= 33, "线上曲库不足 33 首（实际 %d）" % st["n"]
        assert set(st["cats"]) == {"dj", "lofi", "classical"}, "分类不是 DJ/lofi/古典：%s" % st["cats"]
        assert st["maxTitle"] <= 20, "有标题超过 20 字：%d" % st["maxTitle"]
        assert st["slides"] == 9, "古典轮播图应为 9 张（实际 %d）" % st["slides"]
        assert st["lofi"], "lofi 循环视频地址缺失"
        assert st["gl"], "线上 WebGL 没启用"
        # v1.1.0：标题不许重名（18 首「金融DJ电台」曾全部同名），播放量不许缺失
        print("  线上标题：%d 首 / 唯一 %d 个 / 最低播放量 %d"
              % (st["n"], st["uniqTitle"], st["minPlay"]))
        assert st["uniqTitle"] == st["n"], "线上有重名标题：%d 首只有 %d 个不同名字" % (
            st["n"], st["uniqTitle"])
        assert st["minPlay"] > 0, "线上有歌缺播放量（最低 %d）" % st["minPlay"]
        # v1.0.2：进页面不许有遮罩卡人，默认选好第一首但不出声，音量拉满
        print("  线上开场：遮罩已删=%s 预选第一首=%s 未自动出声=%s 音量=%d/%s"
              % (st["gate"], st["preselected"], st["silent"], st["vol"], st["volume"]))
        assert st["gate"], "线上还在用开场遮罩卡用户"
        assert st["preselected"], "线上没有默认选中第一首"
        assert st["silent"], "线上进页面就自动出声了"
        assert st["vol"] == 100 and st["volume"] == 1, "线上音量默认不是 100%"

        # 分类筛选必须真的能用（v1.0.0 就是栽在这里：chip 存显示名、歌曲存 id，永远筛不出东西）
        chips = await pg.evaluate("""() => Array.from(document.querySelectorAll('#chans .chip'))
            .map(b => b.textContent.trim())""")
        for label in chips:
            name, want = label.rsplit(" ", 1)
            want = int(want)
            await pg.evaluate("""(n) => {
                const b = Array.from(document.querySelectorAll('#chans .chip'))
                    .find(x => x.textContent.trim().startsWith(n + ' '));
                b.click();
            }""", name)
            await pg.wait_for_timeout(300)
            got = await pg.evaluate("() => document.querySelectorAll('#list .it').length")
            theme = await pg.evaluate("() => S.theme")
            print("  线上点「%s」→ 列表 %d 首（应 %d） 主题=%s" % (name, got, want, theme))
            assert got == want, "线上分类「%s」筛出 %d 首，应为 %d 首" % (name, got, want)
            if name in ("DJ", "lofi", "古典"):
                want_theme = {"DJ": "dj", "lofi": "lofi", "古典": "classical"}[name]
                assert theme == want_theme, "线上点「%s」后主题是 %s，应为 %s" % (name, theme, want_theme)
        # 加歌入口必须不存在
        gone = await pg.evaluate("""() => document.getElementById('add') === null &&
            typeof addVideo === 'undefined'""")
        assert gone, "线上还留着加歌入口"

        # 回到「全部」再测播放
        await pg.evaluate("""() => {
            const b = Array.from(document.querySelectorAll('#chans .chip'))
                .find(x => x.textContent.trim().startsWith('全部 '));
            b.click();
        }""")
        await pg.wait_for_timeout(200)

        t0 = asyncio.get_event_loop().time()
        await pg.evaluate("play(S.videos[0])")
        ok = False
        for _ in range(240):                      # 真实网络，给足 60s
            await pg.wait_for_timeout(250)
            if await pg.evaluate("() => au.currentTime > 0.5 && !au.paused"):
                ok = True
                break
        dt = asyncio.get_event_loop().time() - t0
        print("首播出声 %.1fs" % dt)
        assert ok, "线上首播没出声"

        total = await pg.evaluate("totalDur()")
        target = total * 0.55
        t0 = asyncio.get_event_loop().time()
        await pg.evaluate("t => seekTo(t)", target)
        ok = False
        for _ in range(240):
            await pg.wait_for_timeout(250)
            cur = await pg.evaluate("() => ({t: curTime(), paused: au.paused})")
            if not cur["paused"] and abs(cur["t"] - target) < 6:
                ok = True
                break
        dt = asyncio.get_event_loop().time() - t0
        print("拖到 %.0fs 后恢复 %.1fs" % (target, dt))
        assert ok, "线上拖进度没恢复"

        await pg.evaluate("play(S.videos[1])")
        ok = False
        for _ in range(240):
            await pg.wait_for_timeout(250)
            if await pg.evaluate("() => au.currentTime > 0.5 && !au.paused"):
                ok = True
                break
        print("切歌出声：%s" % ok)
        assert ok, "线上切歌没出声"

        await pg.screenshot(path=os.path.join(BASE, "shots", "online_v02.png"))
        await br.close()

    real = [e for e in errors if "404" not in e]
    assert not real, "页面报错：%s" % real[:3]
    print("线上验证通过 ✓")


if __name__ == "__main__":
    asyncio.run(main())
