# -*- coding: utf-8 -*-
"""缓冲复现测试：真实 CDN + 全新浏览器（IndexedDB 空）下播放一首未缓存的歌，
统计 waiting 次数、累计卡顿时长、缓冲余量曲线，定位「缓冲中…」根因。

用法：python tests/stall_check.py [秒数=150]
产物：shots/stall_report.json
"""
import asyncio
import functools
import http.server
import json
import os
import sys
import threading

from playwright.async_api import async_playwright

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SECS = int(sys.argv[1]) if len(sys.argv) > 1 else 150

# 只托管 static/（页面），音频仍走 library.js 里配的真实 CDN
handler = functools.partial(http.server.SimpleHTTPRequestHandler,
                            directory=os.path.join(BASE, "static"))


class Quiet(http.server.ThreadingHTTPServer):
    def finish_request(self, request, client_address):
        try:
            super().finish_request(request, client_address)
        except Exception:
            pass


def serve():
    srv = Quiet(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


async def main():
    srv, port = serve()
    url = "http://127.0.0.1:%d/index.html" % port
    errors = []
    async with async_playwright() as p:
        br = await p.chromium.launch(channel="chrome", args=[
            "--autoplay-policy=no-user-gesture-required", "--enable-webgl",
            "--ignore-gpu-blocklist"])
        ctx = await br.new_context(viewport={"width": 1440, "height": 900})
        pg = await ctx.new_page()
        pg.on("pageerror", lambda e: errors.append(str(e)))
        await pg.goto(url)
        await pg.wait_for_timeout(2000)

        # 探针：记录 waiting/playing 事件与缓冲余量
        await pg.evaluate("""() => {
          window.__probe = {wait: 0, stallMs: 0, samples: [], cdn: [], t0: performance.now()};
          let st = 0;
          au.addEventListener('waiting', () => { window.__probe.wait++; st = performance.now(); });
          au.addEventListener('playing', () => {
            if (st) { window.__probe.stallMs += performance.now() - st; st = 0; }
          });
          setInterval(() => {
            const b = bufferAhead();
            window.__probe.samples.push([Math.round(performance.now() - window.__probe.t0),
                                        +au.currentTime.toFixed(1), +b.toFixed(1)]);
          }, 500);
        }""")

        # 选一首未缓存的歌（全新 context，IndexedDB 是空的），直接点播放
        await pg.evaluate("() => { const v = S.videos[0]; play(v); }")
        # 等到真正出声
        ok = False
        for _ in range(60):
            await pg.wait_for_timeout(500)
            if await pg.evaluate("() => au.currentTime > 0.3 && !au.paused"):
                ok = True
                break
        assert ok, "15 秒内没出声（起播就失败）"
        print("起播 OK，开始监控 %d 秒…" % SECS, flush=True)
        await pg.wait_for_timeout(SECS * 1000)

        rep = await pg.evaluate("""() => {
          const s = window.__probe.samples;
          const buf = s.map(x => x[2]).filter(x => x > 0);
          const low = buf.filter(x => x < 6).length;
          return {
            waiting: window.__probe.wait, stallMs: Math.round(window.__probe.stallMs),
            samples: s.length, minBuf: buf.length ? Math.min(...buf) : -1,
            medBuf: buf.length ? buf.slice().sort((a,b)=>a-b)[buf.length>>1] : -1,
            lowRatio: buf.length ? +(low / buf.length).toFixed(3) : 0,
            played: +au.currentTime.toFixed(1), cdnIdx: cdnIdx, cdn: CDN[cdnIdx],
            cachedParts: DL.done, msg: document.getElementById('msg').textContent,
            head: s.slice(0, 8), tail: s.slice(-6),
          };
        }""")
        rep["errors"] = errors
        os.makedirs(os.path.join(BASE, "shots"), exist_ok=True)
        with open(os.path.join(BASE, "shots", "stall_report.json"), "w", encoding="utf-8") as f:
            json.dump(rep, f, ensure_ascii=False, indent=1)
        print(json.dumps(rep, ensure_ascii=False, indent=1))
        await br.close()
    srv.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
