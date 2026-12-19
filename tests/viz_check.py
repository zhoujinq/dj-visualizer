# -*- coding: utf-8 -*-
"""可视化渲染验证：WebGL 着色器能编译、三套主题都出画面、播放时画面真的在动。

用法：先 python server.py，再 python tests/viz_check.py
"""
import asyncio
import os
import sys

from playwright.async_api import async_playwright

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765/"

SAMPLE = """() => {
  const c = document.createElement('canvas');
  c.width = 160; c.height = 90;
  const x = c.getContext('2d');
  x.drawImage(cv, 0, 0, 160, 90);
  const d = x.getImageData(0, 0, 160, 90).data;
  let s = 0; for (let i = 0; i < d.length; i += 4) s += d[i] + d[i + 1] + d[i + 2];
  return s;
}"""


async def main():
    errors = []
    async with async_playwright() as p:
        br = await p.chromium.launch(channel="chrome", args=[
            "--autoplay-policy=no-user-gesture-required", "--enable-webgl",
            "--ignore-gpu-blocklist"])
        pg = await br.new_page(viewport={"width": 1440, "height": 900})
        pg.on("console", lambda m: errors.append(m.type + ": " + m.text)
              if m.type in ("error", "warning") else None)
        pg.on("pageerror", lambda e: errors.append(str(e)))
        await pg.goto(URL)
        await pg.wait_for_timeout(2500)

        gl = await pg.evaluate("() => ({gl: useGL, theme: S.theme, n: (S.videos||[]).length})")
        print("WebGL=%s 主题=%s 曲库=%d" % (gl["gl"], gl["theme"], gl["n"]))
        assert gl["gl"], "WebGL 渲染器没启用（着色器编译失败？）"

        await pg.evaluate("play(S.videos[0])")
        ok = False
        for _ in range(60):
            await pg.wait_for_timeout(500)
            t = await pg.evaluate("() => au.currentTime")
            if t > 3:
                ok = True
                break
        assert ok, "音频没播起来"
        print("播放中 t=%.1fs" % t)

        clip = {"x": 200, "y": 150, "width": 900, "height": 500}
        for name in ("cyber", "serene", "rave"):
            await pg.evaluate("setTheme('%s', false)" % name)
            await pg.wait_for_timeout(900)
            a = await pg.screenshot(clip=clip)
            await pg.wait_for_timeout(450)
            b = await pg.screenshot(clip=clip)
            shot = os.path.join(BASE, "shots", "gl_%s.png" % name)
            os.makedirs(os.path.dirname(shot), exist_ok=True)
            await pg.screenshot(path=shot)
            print("主题 %-7s 截图 %d → %d 字节 %s  %s" % (
                name, len(a), len(b), "在动" if a != b else "没动!", shot))
            assert a != b, "%s 主题画面静止" % name
            assert len(a) > 30000, "%s 主题画面近乎纯色（%d 字节）" % (name, len(a))

        await br.close()

    real = [e for e in errors if "favicon" not in e.lower()]
    assert not real, "控制台报错：%s" % real[:3]
    print("无报错 ✓")


if __name__ == "__main__":
    asyncio.run(main())
