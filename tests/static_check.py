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
import time

from playwright.async_api import async_playwright

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(BASE, "static")
AUDIO = os.path.join(BASE, "dist", "audio")
IMG = os.path.join(BASE, "dist", "img")        # 古典主题轮播图
MEDIA = os.path.join(BASE, "dist", "media")    # lofi 主题循环视频


class Bucket:
    """全局共享带宽令牌桶：家里宽带是整户共享的，
    后台整段下载和浏览器流式缓冲抢的是同一条 77KB/s 管道（jsDelivr 实测值）。"""
    lock = threading.Lock()
    tokens = 65536.0
    last = time.time()
    RATE = 0.0          # 0 = 不限速
    BURST = 65536.0

    @classmethod
    def take(cls, n):
        if not cls.RATE:
            return
        with cls.lock:
            now = time.time()
            cls.tokens = min(cls.BURST, cls.tokens + (now - cls.last) * cls.RATE)
            cls.last = now
            while cls.tokens < n:
                time.sleep(0.05)
                now = time.time()
                cls.tokens = min(cls.BURST, cls.tokens + (now - cls.last) * cls.RATE)
                cls.last = now
            cls.tokens -= n


class Handler(http.server.SimpleHTTPRequestHandler):
    RATE = 0          # 0 = 不限速；>0 = 整户共享限速（字节/秒）
    STALL = False     # True = 下一次音频请求发到 STALL_AT 字节后卡死（模拟 CDN 断流）
    STALL_AT = 60000
    STALL_HITS = 0

    def translate_path(self, path):
        path = path.split("?")[0].split("#")[0]
        if path in ("/", "/index.html"):
            return os.path.join(STATIC, "index.html")
        if path in ("/library.js", "/viz.js"):
            return os.path.join(STATIC, path[1:])
        if path.startswith("/audio/"):
            return os.path.join(AUDIO, path[len("/audio/"):].replace("/", os.sep))
        if path.startswith("/img/"):
            return os.path.join(IMG, path[len("/img/"):].replace("/", os.sep))
        if path.startswith("/media/"):
            return os.path.join(MEDIA, path[len("/media/"):].replace("/", os.sep))
        return os.path.join(STATIC, "nope")

    def log_message(self, *a):
        pass

    def handle_error(self, request, client_address):
        pass          # 浏览器中止连接是常态（调度器让路 / 页面关闭），别刷屏

    def do_GET(self):
        """支持 Range —— 流式播放要靠它拖进度（jsDelivr / Pages 都支持）"""
        rng = self.headers.get("Range")
        path = self.translate_path(self.path)
        if not rng or not os.path.isfile(path):
            return super().do_GET()
        # 模拟「线路发到一半卡死」：只对下一次音频请求生效
        stall = Handler.STALL
        if stall and self.path.startswith("/audio/"):
            Handler.STALL = False
            Handler.STALL_HITS += 1
        m = re.match(r"bytes=(\d*)-(\d*)", rng)
        size = os.path.getsize(path)
        start = int(m.group(1)) if m.group(1) else 0
        end = min(int(m.group(2)) if m.group(2) else size - 1, size - 1)
        length = end - start + 1
        self.send_response(206)
        self.send_header("Content-Type", "video/mp4" if path.endswith(".mp4") else "audio/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        self.send_header("Content-Length", str(length))
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            if not Bucket.RATE:
                self.wfile.write(f.read(length))
                return
            # 共享带宽限速：模拟真实慢网，后台下载和流式缓冲会抢同一条管道
            sent, chunk = 0, 8192
            while sent < length:
                buf = f.read(min(chunk, length - sent))
                if not buf:
                    break
                if stall and sent >= Handler.STALL_AT:
                    time.sleep(90)       # 线路卡死：连接还开着，但一个字节都不再发
                    return
                Bucket.take(len(buf))
                try:
                    self.wfile.write(buf)
                except Exception:
                    return          # 浏览器中止了这条连接（调度器让路 / 页面关闭），正常
                sent += len(buf)

    def end_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        super().end_headers()


def serve():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


def local_library(port, n=1):
    """把 CDN 列表换成本地静态服务器（n 条线路，用来验证换线重试）"""
    src = open(os.path.join(STATIC, "library.js"), encoding="utf-8").read()
    blob = json.loads(src[src.index("{"):src.rindex("}") + 1])
    blob["bases"] = ["http://127.0.0.1:%d/audio/" % port] * n
    out = os.path.join(tempfile.gettempdir(), "djviz_lib_test.js")
    with open(out, "w", encoding="utf-8") as f:
        f.write("window.LIBRARY = " + json.dumps(blob, ensure_ascii=False) + ";\n")
    return out, blob


async def slow_compare(br):
    """慢网（每个连接 77KB/s，线上实测值）下连续播放 40 秒。
    对比 v0.1 行为（后台下载不让路、不限速）与 v0.2.3（让路 + 限速），
    统计 waiting 次数、「缓冲中」提示累计秒数、播放头实际推进秒数。"""
    out = {}
    for label, no_yield in (("v0.1 行为", True), ("v0.2.3", False)):
        Bucket.RATE = 77 * 1024
        srv, port = serve()
        ctx = await br.new_context(viewport={"width": 1440, "height": 900})
        pg = await ctx.new_page()
        await pg.goto("http://127.0.0.1:%d/" % port)
        await pg.wait_for_timeout(1200)
        await pg.evaluate("() => { DL.noYield = %s; }" % ("true" if no_yield else "false"))
        await pg.evaluate("""() => {
            window.__w = 0; window.__stall = 0; window.__t0 = 0;
            au.addEventListener('waiting', () => window.__w++);
            setInterval(() => { if (document.getElementById('msg').textContent.indexOf('缓冲') >= 0) window.__stall++; }, 250);
        }""")
        await pg.evaluate("play(S.videos[3])")
        for _ in range(120):                      # 等真正出声
            await pg.wait_for_timeout(250)
            if await pg.evaluate("() => au.currentTime > 0.5 && !au.paused"):
                break
        t_start = await pg.evaluate("() => au.currentTime")
        await pg.wait_for_timeout(40000)          # 连续播 40 秒
        r = await pg.evaluate("""() => ({
            w: window.__w, stall: window.__stall * 0.25,
            adv: au.currentTime - %f, paused: au.paused, cached: DL.done })""" % t_start)
        out[label] = r
        print("  %-8s waiting=%2d 次  缓冲提示=%5.1fs  40 秒内播放头推进=%5.1fs  已缓存=%d 段" %
              (label, r["w"], r["stall"], r["adv"], r["cached"]))
        await ctx.close()
        srv.shutdown()
    Bucket.RATE = 0
    return out


async def watchdog_check(br):
    """线路发到一半卡死时，看门狗应在 4 秒后换线续播，而不是像 v0.1 那样挂一分多钟。"""
    Bucket.RATE = 77 * 1024
    Handler.STALL = True
    Handler.STALL_HITS = 0
    srv, port = serve()
    ctx = await br.new_context(viewport={"width": 1440, "height": 900})
    pg = await ctx.new_page()
    await pg.goto("http://127.0.0.1:%d/" % port)
    await pg.wait_for_timeout(1200)
    await pg.evaluate("play(S.videos[5])")
    for _ in range(120):
        await pg.wait_for_timeout(250)
        if await pg.evaluate("() => au.currentTime > 0.5 && !au.paused"):
            break
    base = await pg.evaluate("au.currentTime")
    stall_at, recover, last, t_begin = None, None, base, time.time()
    while time.time() - t_begin < 45 and recover is None:
        cur = await pg.evaluate("au.currentTime")
        if cur > last + 0.02:                     # 播放头在动
            if stall_at is not None:
                recover = time.time() - stall_at
            last = cur
        elif stall_at is None:
            stall_at = time.time()
        await pg.wait_for_timeout(200)
    msg = await pg.evaluate("document.getElementById('msg').textContent")
    hits = Handler.STALL_HITS
    await ctx.close()
    srv.shutdown()
    Handler.STALL = False
    Bucket.RATE = 0
    print("  卡死命中 %d 次；恢复播放：%s（提示：%s）" %
          (hits, "%.1fs" % recover if recover else "一直没恢复", msg or "无"))
    assert hits >= 1, "服务器没触发卡死场景，测试无效"
    assert recover is not None, "线路卡死后一直没恢复播放"
    assert recover < 12, "卡死后恢复太慢：%.1fs" % recover
    return recover


async def main():
    srv, port = serve()
    lib_path, lib = local_library(port, 2)
    Handler.lib_override = lib_path
    nparts = sum(len(v["parts"]) for v in lib["videos"])
    expect_n = len(lib["videos"])
    print("曲库 %d 首 / %d 段" % (expect_n, nparts))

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
        st = await pg.evaluate("() => ({local: S.local, n: S.videos.length, gl: useViz})")
        print("本地服务模式=%s 曲库=%d WebGL=%s" % (st["local"], st["n"], st["gl"]))
        assert not st["local"], "应当走静态模式"
        assert st["n"] == expect_n, "曲库应为 %d 首，实际 %d" % (expect_n, st["n"])
        assert st["gl"], "WebGL 渲染器没启用"

        # 0) 用户真实入口：进页面不许有开场遮罩，第一首已选好但不动，按左下角播放键才出声
        pre = await pg.evaluate("""() => ({
            gate: document.getElementById('gate') === null,
            preselected: !!S.cur,
            curInList: document.querySelectorAll('#list .it.cur').length,
            nowTitle: document.getElementById('nowTi').textContent,
            paused: au.paused,
            noSrc: !au.src,
            ctx: A.ctx === null,
            vol: +document.getElementById('vol').value,
            volume: au.volume,
        })""")
        print("进页面：遮罩已删=%s 预选=%s 列表高亮=%d 音量=%d/%s 未自动播=%s"
              % (pre["gate"], pre["preselected"], pre["curInList"], pre["vol"],
                 pre["volume"], pre["paused"]))
        assert pre["gate"], "开场遮罩还在"
        assert pre["preselected"] and pre["curInList"] == 1, "没有默认选中第一首"
        assert pre["paused"] and pre["noSrc"], "进页面不该自动出声"
        assert pre["ctx"], "用户还没点过任何东西，不该提前创建 AudioContext"
        assert pre["vol"] == 100 and pre["volume"] == 1, "音量默认应为 100%"

        await pg.click("#btnPlay")
        ok = False
        for _ in range(120):
            await pg.wait_for_timeout(250)
            if await pg.evaluate("() => au.currentTime > 0.5 && !au.paused"):
                ok = True
                break
        assert ok, "点播放键没出声（toggle 在 au.src 为空时没走 play()）"
        print("点左下角播放键 → 出声 ✓")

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

        # 5) 慢网对比：证明「后台下载让路 + 限速」确实治好了播着播着就卡
        print("慢网（77KB/s）连续播放 40 秒对比：")
        cmp = await slow_compare(br)
        old, new = cmp["v0.1 行为"], cmp["v0.2.3"]
        assert new["adv"] > 30, "慢网下 40 秒只推进了 %.1fs，播放被拖住了" % new["adv"]
        assert new["stall"] <= 3, "「缓冲中」提示累计 %.1fs，仍然太卡" % new["stall"]
        assert new["w"] <= old["w"] + 2, "让路后 waiting 次数没有改善（%d → %d）" % (old["w"], new["w"])
        assert new["adv"] >= old["adv"] - 2, "让路后播放推进反而变少（%.1f → %.1f）" % (old["adv"], new["adv"])

        # 6) 线路卡死：看门狗必须 4 秒左右自动换线续播
        print("线路卡死自愈：")
        await watchdog_check(br)
        await br.close()

    srv.shutdown()
    real = [e for e in errors if "404" not in e]
    assert not real, "页面报错：%s" % real[:3]
    print("静态模式全部通过 ✓")


if __name__ == "__main__":
    asyncio.run(main())
