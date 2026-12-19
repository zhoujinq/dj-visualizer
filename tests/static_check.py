# -*- coding: utf-8 -*-
"""静态模式端到端验证：分片播放 + IndexedDB 缓存 + 跨分片拖进度条。

用一个临时静态服务器模拟线上（index.html / library.js / viz.js + audio/<bvid>/pNNN.m4a），
把 library.js 里的 CDN 列表换成本地地址，其余逻辑与线上完全一致。

用法：python tests/static_check.py
"""
import asyncio
import functools
import http.server
import json
import os
import re
import shutil
import tempfile
import threading

from playwright.async_api import async_playwright

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(BASE, "static")
AUDIO = os.path.join(BASE, "dist", "audio")


class Handler(http.server.SimpleHTTPRequestHandler):
    def translate_path(self, path):
        path = path.split("?")[0].split("#")[0]
        if path in ("/", "/index.html"):
            return os.path.join(STATIC, "index.html")
        if path in ("/library.js", "/viz.js"):
            return os.path.join(STATIC, path[1:])
        if path.startswith("/audio/"):
            return os.path.join(AUDIO, path[len("/audio/"):].replace("/", os.sep))
        return os.path.join(STATIC, "nope")

    def log_message(self, *a):
        pass

    def do_GET(self):
        """支持 Range —— 流式播放要靠它拖进度（jsDelivr / Pages 都支持）"""
        rng = self.headers.get("Range")
        path = self.translate_path(self.path)
        if not rng or not os.path.isfile(path):
            return super().do_GET()
        m = re.match(r"bytes=(\d*)-(\d*)", rng)
        size = os.path.getsize(path)
        start = int(m.group(1)) if m.group(1) else 0
        end = min(int(m.group(2)) if m.group(2) else size - 1, size - 1)
        length = end - start + 1
        self.send_response(206)
        self.send_header("Content-Type", "audio/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        self.send_header("Content-Length", str(length))
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            self.wfile.write(f.read(length))

    def end_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        super().end_headers()


def serve():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


def local_library(port):
    """把 CDN 列表换成本地静态服务器"""
    src = open(os.path.join(STATIC, "library.js"), encoding="utf-8").read()
    blob = json.loads(src[src.index("{"):src.rindex("}") + 1])
    blob["bases"] = ["http://127.0.0.1:%d/audio/" % port]
    out = os.path.join(tempfile.gettempdir(), "djviz_lib_test.js")
    with open(out, "w", encoding="utf-8") as f:
        f.write("window.LIBRARY = " + json.dumps(blob, ensure_ascii=False) + ";\n")
    return out, blob


async def main():
    srv, port = serve()
    lib_path, lib = local_library(port)
    Handler.lib_override = lib_path
    nparts = sum(len(v["parts"]) for v in lib["videos"])
    print("曲库 %d 首 / %d 段" % (len(lib["videos"]), nparts))

    # 让 /library.js 走本地改写版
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

        await pg.goto("http://127.0.0.1:%d/" % port)
        await pg.wait_for_timeout(1500)
        st = await pg.evaluate("() => ({local: S.local, n: S.videos.length, gl: useGL})")
        print("本地服务模式=%s 曲库=%d WebGL=%s" % (st["local"], st["n"], st["gl"]))
        assert not st["local"], "应当走静态模式"
        assert st["n"] == 25, "曲库应为 25 首"
        assert st["gl"], "WebGL 渲染器没启用"

        # 1) 首播：点第一首，计时到真正出声
        await pg.evaluate("play(S.videos[0])")
        t0 = asyncio.get_event_loop().time()
        ok = False
        for _ in range(120):
            await pg.wait_for_timeout(250)
            if await pg.evaluate("() => au.currentTime > 0.5 && !au.paused"):
                ok = True
                break
        dt = asyncio.get_event_loop().time() - t0
        print("首播出声 %.1fs（首次下载该分片）" % dt)
        assert ok, "首播没出声"

        # 2) 拖进度条到 60%：应命中已缓存分片或下载新分片，几秒内恢复
        total = await pg.evaluate("totalDur()")
        target = total * 0.6
        await pg.evaluate("t => seekTo(t)", target)
        t0 = asyncio.get_event_loop().time()
        ok = False
        for _ in range(120):
            await pg.wait_for_timeout(250)
            cur = await pg.evaluate("() => ({t: curTime(), paused: au.paused, w: au.readyState})")
            if not cur["paused"] and abs(cur["t"] - target) < 6:
                ok = True
                break
        dt = asyncio.get_event_loop().time() - t0
        print("拖到 %.0fs（60%%）后恢复播放 %.1fs" % (target, dt))
        assert ok, "拖进度条后没能恢复播放"
        assert dt < 12, "拖进度条恢复太慢：%.1fs" % dt

        # 3) 连续切歌：不应弹「播放失败」
        for i in (1, 2):
            await pg.evaluate("i => play(S.videos[i])", i)
            await pg.wait_for_timeout(300)
        ok = False
        for _ in range(120):
            await pg.wait_for_timeout(250)
            if await pg.evaluate("() => au.currentTime > 0.5 && !au.paused"):
                ok = True
                break
        print("连续切歌后出声：%s" % ok)
        assert ok, "切歌后没出声"
        toast = await pg.evaluate("() => document.getElementById('toast').textContent")
        assert "失败" not in toast, "弹出了失败提示：%s" % toast

        # 4) 缓存：回头再放第一首，应当明显更快（走 IndexedDB）
        await pg.evaluate("play(S.videos[0])")
        t0 = asyncio.get_event_loop().time()
        for _ in range(120):
            await pg.wait_for_timeout(100)
            if await pg.evaluate("() => au.currentTime > 0.5 && !au.paused"):
                break
        dt2 = asyncio.get_event_loop().time() - t0
        print("二次播放同一首 %.1fs（走本地缓存）" % dt2)
        assert dt2 < 5, "缓存没生效：%.1fs" % dt2

        await pg.screenshot(path=os.path.join(BASE, "shots", "static_v02.png"))
        await br.close()

    srv.shutdown()
    real = [e for e in errors if "404" not in e]
    assert not real, "页面报错：%s" % real[:3]
    print("静态模式全部通过 ✓")


if __name__ == "__main__":
    asyncio.run(main())
