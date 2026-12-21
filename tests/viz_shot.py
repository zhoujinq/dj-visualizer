# -*- coding: utf-8 -*-
"""三套主题截图（走本地 dist/audio，不需要 server.py，也不用联网）。

用法：python tests/viz_shot.py
产物：shots/gl_cyber.png / gl_serene.png / gl_rave.png
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from playwright.async_api import async_playwright

from static_check import BASE, Handler, local_library, serve


async def main():
    srv, port = serve()
    lib_path, _ = local_library(port, 1)
    orig = Handler.translate_path

    def patched(self, path):
        if path.split("?")[0] == "/library.js":
            return lib_path
        return orig(self, path)
    Handler.translate_path = patched

    errors = []
    async with async_playwright() as p:
        br = await p.chromium.launch(channel="chrome", args=[
            "--autoplay-policy=no-user-gesture-required", "--enable-webgl",
            "--ignore-gpu-blocklist"])
        pg = await br.new_page(viewport={"width": 1440, "height": 900})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("console", lambda m: errors.append(m.type + ": " + m.text)
              if m.type == "error" else None)
        await pg.goto("http://127.0.0.1:%d/" % port)
        await pg.wait_for_timeout(1500)
        st = await pg.evaluate("() => ({gl: useViz, n: (S.videos||[]).length})")
        print("WebGL=%s 曲库=%d" % (st["gl"], st["n"]))
        assert st["gl"], "WebGL 没启用（着色器编译失败？）"

        await pg.evaluate("play(S.videos[0])")
        for _ in range(80):
            await pg.wait_for_timeout(250)
            if await pg.evaluate("() => au.currentTime > 3"):
                break
        print("播放中 t=%.1fs" % await pg.evaluate("au.currentTime"))
        # 跳到 55% 处再截图：intro 段落音量小，柱体高度不代表实际观感
        await pg.evaluate("seekTo(totalDur() * 0.55)")
        await pg.wait_for_timeout(2500)

        os.makedirs(os.path.join(BASE, "shots"), exist_ok=True)
        for name in ("dj", "lofi", "classical"):
            await pg.evaluate("setTheme('%s', false)" % name)
            await pg.wait_for_timeout(2600 if name != "dj" else 1300)   # 视频/图片要时间加载
            shot = os.path.join(BASE, "shots", "gl_%s.png" % name)
            await pg.screenshot(path=shot)
            print("主题 %-8s → %s" % (name, shot))
        await br.close()

    srv.shutdown()
    real = [e for e in errors if "404" not in e]
    assert not real, "控制台报错：%s" % real[:3]
    print("无报错 ✓")


if __name__ == "__main__":
    asyncio.run(main())
