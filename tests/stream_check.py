# -*- coding: utf-8 -*-
"""v2.3.0 线上分发验证：借播客平台的做法 —— 进页面预热 + 没缓存就 Range 流式起播。

本地起一个静态站（index.html / library.js / viz.js 复制到临时目录），
音频仍然从真实的 jsDelivr 拉，所以测的是真网络、真 CDN。

用法：python tests/stream_check.py
"""
import asyncio
import os
import shutil
import subprocess
import sys
import time

from playwright.async_api import async_playwright

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = os.path.join(BASE, "shots", "_streamtest")
PORT = 8797
URL = "http://127.0.0.1:%d/" % PORT


def start_server():
    if os.path.isdir(TMP):
        shutil.rmtree(TMP)
    os.makedirs(TMP, exist_ok=True)
    for src, dst in [("static/index.html", "index.html"),
                     ("static/library.js", "library.js"),
                     ("static/viz.js", "viz.js")]:
        shutil.copyfile(os.path.join(BASE, src), os.path.join(TMP, dst))
    p = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT), "--bind", "127.0.0.1",
                          "--directory", TMP], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    return p


async def wait_play(pg, limit=240):
    """等到真的出声（currentTime > 0.5 且没暂停），返回耗时秒数"""
    t0 = asyncio.get_event_loop().time()
    for _ in range(limit):
        await pg.wait_for_timeout(100)
        if await pg.evaluate("() => au.currentTime > 0.5 && !au.paused"):
            return asyncio.get_event_loop().time() - t0
    return -1


async def seek_and_wait(pg, target, limit=240):
    """拖到整首的 target 秒，等到真的在那个位置播起来，返回耗时秒数"""
    t0 = asyncio.get_event_loop().time()
    await pg.evaluate("t => seekTo(t)", target)
    for _ in range(limit):
        await pg.wait_for_timeout(100)
        cur = await pg.evaluate("() => ({t: curTime(), paused: au.paused})")
        if not cur["paused"] and abs(cur["t"] - target) < 6:
            return asyncio.get_event_loop().time() - t0
    return -1


async def main():
    srv = start_server()
    errors = []
    try:
        async with async_playwright() as p:
            br = await p.chromium.launch(channel="chrome", args=[
                "--autoplay-policy=no-user-gesture-required"])
            pg = await br.new_page(viewport={"width": 1440, "height": 900})
            pg.on("pageerror", lambda e: errors.append(str(e)))
            await pg.goto(URL)
            await pg.wait_for_timeout(2000)

            n = await pg.evaluate("() => S.videos.length")
            assert n >= 33, "曲库没加载出来（%d 首）" % n
            assert await pg.evaluate("() => !LOCAL_FS && !S.local"), "这个测试要在「在线音源」模式下跑"

            # ---------- 1. 进页面预热：预选那首的第一段在后台搬回家 ----------
            key0 = await pg.evaluate("() => S.cur.bvid + '/' + S.cur.parts[0].file")
            warm = False
            for _ in range(200):
                warm = await pg.evaluate("k => IDB.has(k)", key0)
                if warm:
                    break
                await pg.wait_for_timeout(250)
            print("进页面预热：预选那首的第一段已缓存=%s" % warm)
            assert warm, "进页面没有预热预选那首的第一段"

            # ---------- 2. 首播：命中缓存 → 本地 blob，应该秒开 ----------
            await pg.evaluate("() => play(S.cur)")
            dt = await wait_play(pg)
            st = await pg.evaluate("() => ({src: au.src, stream: streamKey})")
            print("首播出声 %.2fs  %s" % (dt, "blob（命中缓存）" if st["src"].startswith("blob:") else "走了网络"))
            assert dt > 0, "首播没出声"
            assert st["src"].startswith("blob:"), "预热之后首播还在走网络"
            assert not st["stream"], "预热之后首播不该是流式"
            assert dt < 1.5, "命中缓存的首播还超过 1.5 秒（%.2fs）" % dt

            # ---------- 3. 换一首没缓存的：Range 流式起播 ----------
            key5 = await pg.evaluate("() => S.videos[5].bvid + '/' + S.videos[5].parts[0].file")
            assert not await pg.evaluate("k => IDB.has(k)", key5), "第 6 首不该已经缓存"
            await pg.evaluate("() => play(S.videos[5])")
            dt2 = await wait_play(pg)
            st = await pg.evaluate("() => ({src: au.src, stream: streamKey})")
            print("未缓存的歌首播 %.2fs  流式=%s  src=%s" % (dt2, bool(st["stream"]), st["src"][:70]))
            assert dt2 > 0, "流式首播没出声"
            assert st["stream"], "没缓存的分片没有走流式（streamKey 为空）"
            assert st["src"].startswith("http"), "流式时 au.src 应该是 CDN 地址，实际 %s" % st["src"][:60]

            # ---------- 4. 跨源流式下频谱必须有数据（否则可视化会瞎） ----------
            await pg.wait_for_timeout(1200)
            peak = await pg.evaluate("""() => {
                const a = A.freq; if (!a || !a.length) return -1;
                let m = 0; for (let i = 0; i < a.length; i++) if (a[i] > m) m = a[i];
                return m;
            }""")
            print("频谱峰值 %s（>0 说明跨源流式下 AnalyserNode 正常）" % peak)
            assert peak > 0, "跨源流式下频谱全是 0 —— 可视化会瞎（CORS 没生效？）"

            # ---------- 5. 拖进度：Range 直接跳字节，不用等整段下完 ----------
            # 第一次拖到冷分片：受 CDN 首访限制（实测冷分片 jsDelivr 1.1–1.6s），只报数 + 兜底上限
            total = await pg.evaluate("() => totalDur()")
            target = total * 0.55
            dt3 = await seek_and_wait(pg, target)
            print("拖到 %.0fs（冷分片）后恢复 %.2fs" % (target, dt3))
            assert dt3 > 0, "流式拖进度没恢复"
            assert dt3 < 12.0, "冷分片拖进度超过 12 秒（%.2fs）" % dt3
            # 同一分片里再拖一次（这次分片已经在浏览器/CDN 热了）：Range 跳字节应该很快
            warm = await pg.evaluate("""() => {
                const p = S.cur.parts[partIdx];
                return p.start + p.dur * 0.8;
            }""")
            dt4 = await seek_and_wait(pg, warm)
            print("同一分片再拖到 %.0fs（热）恢复 %.2fs" % (warm, dt4))
            assert 0 < dt4 < 2.5, "热分片拖进度超过 2.5 秒（%.2fs）" % dt4

            # ---------- 6. 预取照常把整段搬进 IndexedDB（第二次听/离线听还是 blob） ----------
            cur_key = await pg.evaluate("() => S.cur.bvid + '/' + S.cur.parts[partIdx].file")
            got5 = False
            for _ in range(200):
                got5 = await pg.evaluate("k => IDB.has(k)", cur_key)
                if got5:
                    break
                await pg.wait_for_timeout(250)
            print("后台预取：正在播的这一段已搬回家=%s（累计缓存 %d 段）"
                  % (got5, await pg.evaluate("() => dlDone")))
            assert got5, "流式之后后台预取没把正在播的这一段搬进 IndexedDB"

            # ---------- 7. 流式兜底：卡住 2.5s 且这段已搬回家 → 换回 blob，位置不丢 ----------
            # 换回第一首（分片多），跳到预取窗口之外、肯定没缓存的分片走流式
            far = await pg.evaluate("""() => {
                const v = S.videos[0];
                const i = Math.min(v.parts.length - 1, 12);
                return {i, key: v.bvid + '/' + v.parts[i].file, n: v.parts.length};
            }""")
            await pg.evaluate("() => play(S.videos[0])")
            await pg.wait_for_timeout(600)
            await pg.evaluate("i => loadPart(i, 0)", far["i"])
            await pg.wait_for_timeout(400)
            before = await pg.evaluate("() => ({t: curTime(), src: au.src, stream: streamKey})")
            print("跳到第 %d/%d 段（未缓存）：%s  位置 %.1fs"
                  % (far["i"], far["n"], "流式" if before["src"].startswith("http") else "blob", before["t"]))
            assert before["src"].startswith("http") and before["stream"], \
                "这一步要先处于流式状态（实际 %s）" % before["src"][:50]
            await pg.evaluate("k => downloadPart(k, null)", far["key"])   # 模拟后台预取追上了
            await pg.evaluate("() => armStreamGuard()")
            await pg.wait_for_timeout(4000)
            after = await pg.evaluate("() => ({t: curTime(), src: au.src, stream: streamKey, paused: au.paused})")
            print("兜底换源：%s → %s  位置 %.1fs → %.1fs  仍在播=%s"
                  % ("流式" if before["src"].startswith("http") else "blob",
                     "流式" if after["src"].startswith("http") else "blob",
                     before["t"], after["t"], not after["paused"]))
            assert after["src"].startswith("blob:"), "兜底没有换回本地 blob"
            assert not after["stream"], "兜底后 streamKey 应该清空"
            assert not after["paused"], "兜底换源后停了"
            assert after["t"] > before["t"], "兜底换源后进度倒退/丢了（%.1f → %.1f）" % (before["t"], after["t"])

            # ---------- 8. 悬停预加载：鼠标停在另一首上，它的第一段先搬回家 ----------
            key = await pg.evaluate("""() => {
                const v = S.videos[9];
                return v.bvid + '/' + v.parts[0].file;
            }""")
            had = await pg.evaluate("k => IDB.has(k)", key)
            await pg.evaluate("""() => {
                const el = document.querySelectorAll('#list .it')[9];
                el.dispatchEvent(new MouseEvent('mouseenter', {bubbles: true}));
            }""")
            got = False
            for _ in range(160):
                got = await pg.evaluate("k => IDB.has(k)", key)
                if got:
                    break
                await pg.wait_for_timeout(250)
            print("悬停预加载：之前已缓存=%s → 之后已缓存=%s" % (had, got))
            assert got, "悬停没有触发第一段预加载"

            # ---------- 9. 缓存命中：重新载入一段已经搬回家的分片，应该走 blob 不碰网络 ----------
            cached = await pg.evaluate("""async () => {
                const v = S.cur;
                for (let i = 0; i < v.parts.length; i++) {
                    const k = v.bvid + '/' + v.parts[i].file;
                    if (await IDB.has(k)) return {i, k};
                }
                return null;
            }""")
            assert cached, "应该至少有一段在缓存里"
            await pg.evaluate("i => loadPart(i, 0)", cached["i"])
            await pg.wait_for_timeout(1200)
            again = await pg.evaluate("() => ({src: au.src, stream: streamKey, part: partIdx})")
            print("重听已缓存的第 %d 段：%s" % (cached["i"], "blob（命中缓存）" if again["src"].startswith("blob:") else "又走网络了"))
            assert again["src"].startswith("blob:"), "已缓存的分片重听没命中 IndexedDB 缓存"
            assert not again["stream"], "命中缓存时不该是流式"

            await pg.screenshot(path=os.path.join(BASE, "shots", "v23_stream.png"))
            await br.close()
    finally:
        srv.terminate()

    real = [e for e in errors if "404" not in e]
    assert not real, "页面报错：%s" % real[:3]
    print("v2.3.0 线上分发验证通过 ✓")


if __name__ == "__main__":
    asyncio.run(main())
