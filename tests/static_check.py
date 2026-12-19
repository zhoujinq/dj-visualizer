# -*- coding: utf-8 -*-
"""静态模式验证：不装任何东西，直接打开网页就能听歌、画面随音乐跳。

用法：
  python tests/static_check.py                     # 验证本地 file:// 的 static/index.html
  python tests/static_check.py https://.../        # 验证线上站点
"""
import asyncio
import os
import sys

from playwright.async_api import async_playwright

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX = "file:///" + os.path.join(BASE, "static", "index.html").replace("\\", "/")

# 画布中线一行像素的亮度校验和，用来判断画面是不是真的在动
SAMPLE = """() => {
  const d = cv.getContext('2d').getImageData(0, Math.floor(H / 2), W, 1).data;
  let s = 0; for (let i = 0; i < d.length; i += 4) s += d[i] + d[i + 1] + d[i + 2];
  return s;
}"""


async def main():
    url = sys.argv[1] if len(sys.argv) > 1 else INDEX
    errors, bad = [], []
    async with async_playwright() as p:
        br = await p.chromium.launch(
            channel="chrome", args=["--autoplay-policy=no-user-gesture-required"])
        pg = await br.new_page(viewport={"width": 1440, "height": 900})
        pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("response", lambda r: bad.append(r.url) if r.status >= 400 else None)
        await pg.goto(url)
        await pg.wait_for_timeout(2500)

        info = await pg.evaluate("""() => ({
            local: S.local, base: S.base, n: (S.videos || []).length,
            offline: document.body.innerText.includes('服务未响应')})""")
        print("打开 %s" % url)
        print("模式=%s 曲库=%d base=%s" % ("本地服务" if info["local"] else "静态",
                                       info["n"], info["base"]))
        assert not info["offline"], "页面仍显示『服务未响应』"
        assert info["n"] > 0, "曲库为空"

        await pg.evaluate("play(S.videos[0])")
        st = None
        best = 0.0
        for _ in range(60):
            await pg.wait_for_timeout(500)
            st = await pg.evaluate("""() => ({t: au.currentTime, paused: au.paused, src: au.src,
                e: A.freq ? Array.from(A.freq).reduce((a, b) => a + b, 0) / A.freq.length : 0})""")
            best = max(best, st["e"])
            if st["t"] > 3 and best > 1:
                break
        assert st and st["t"] > 1.5, "音频没有开始播放：%s" % st
        assert best > 1, "分析器没有数据（画面不会跳）：energy=%.2f" % best
        print("播放 OK  t=%.1fs  频谱均值峰值=%.1f  src=%s" % (st["t"], best, st["src"]))

        a = await pg.evaluate(SAMPLE)
        await pg.wait_for_timeout(700)
        b = await pg.evaluate(SAMPLE)
        assert a != b, "画布没有变化，画面没跟着音乐动"
        print("画面在动 OK")

        for name in ("serene", "rave", "cyber"):
            await pg.evaluate("setTheme('%s', false)" % name)
            await pg.wait_for_timeout(600)
            print("主题 %s OK" % name)

        shot = os.path.join(BASE, "shots", "static.png")
        os.makedirs(os.path.dirname(shot), exist_ok=True)
        await pg.screenshot(path=shot)
        await br.close()

    real = [e for e in errors if "favicon" not in e.lower()]
    real_urls = [u for u in bad if not u.endswith("/favicon.ico")]
    assert not real_urls, "有资源加载失败：%s" % real_urls[:3]
    assert not real, "控制台报错：%s" % real[:3]
    print("无失败请求、无控制台报错 ✓  截图 %s" % shot)


if __name__ == "__main__":
    asyncio.run(main())
