# -*- coding: utf-8 -*-
"""v2.6.0 验收：整首频谱图地图 + 播放头 + 点图跳播 + 曲库缩略图 + 三态画法切换 + 曲库投稿时间。

做法：在仓库里临时开一个 _maptest 目录，放 index.html / viz.js 的副本，
外加一份把 bases 指到 ../dist/audio/ 的 library.js —— 这样走的就是
「本地文件」这条路径（LOCAL_FS），不依赖网络，也和用户本地听歌文件夹的代码路径一致。
测完在 finally 里把 _maptest 删掉。
"""
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request

from playwright.async_api import async_playwright

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TDIR = os.path.join(BASE, "_maptest")
PORT = 8798
URL = "http://127.0.0.1:%d/_maptest/index.html" % PORT
SHOTS = os.path.join(BASE, "shots")

fails = []


def ok(cond, label, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + label + (("  " + extra) if extra else ""))
    if not cond:
        fails.append(label)


def setup():
    if os.path.isdir(TDIR):
        shutil.rmtree(TDIR)
    os.makedirs(TDIR)
    shutil.copy2(os.path.join(BASE, "static", "index.html"), os.path.join(TDIR, "index.html"))
    shutil.copy2(os.path.join(BASE, "static", "viz.js"), os.path.join(TDIR, "viz.js"))
    # 曲库必须和 dist/audio 里的分片对得上：dist/audio 是 120 秒一套的本地分片，
    # 所以这里用 dist/library.json（make_local.py 的来源）生成，而不是 static/library.js（线上 480 秒那套）。
    vids = json.load(open(os.path.join(BASE, "dist", "library.json"), encoding="utf-8"))
    items = []
    for v in vids:
        if not v.get("parts"):
            continue
        items.append({
            "bvid": v["bvid"], "title": v["title"], "cat": v.get("cat", "dj"),
            "seconds": v["seconds"], "bytes": v.get("bytes", 0),
            "play": int(v.get("play") or 0), "pubdate": int(v.get("pubdate") or 0),
            "parts": [{"file": p["file"], "start": p["start"], "dur": p["dur"]} for p in v["parts"]],
        })
    items.sort(key=lambda x: (-x["play"], x["title"]))
    blob = {"bases": ["../dist/audio/"], "videos": items, "slides": [], "lofi": "media/lofi_calm.mp4"}
    with open(os.path.join(TDIR, "library.js"), "w", encoding="utf-8") as f:
        f.write("window.LIBRARY = " + json.dumps(blob, ensure_ascii=False, indent=1) + ";\n")
    # 抽查第一首的分片文件确实在磁盘上
    p0 = items[0]["parts"][0]["file"]
    fp = os.path.join(BASE, "dist", "audio", items[0]["bvid"], p0)
    assert os.path.exists(fp), "分片文件不存在: " + fp
    print("测试曲库：%d 首，第一首 %s / %d 片，%s 存在" % (len(items), items[0]["bvid"], len(items[0]["parts"]), p0))


async def main():
    setup()
    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT), "--bind", "127.0.0.1"],
                           cwd=BASE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(80):
            try:
                urllib.request.urlopen(URL, timeout=1)
                break
            except Exception:
                time.sleep(0.25)
        async with async_playwright() as p:
            br = await p.chromium.launch(channel="chrome",
                                         args=["--autoplay-policy=no-user-gesture-required",
                                               "--enable-precise-memory-info"])
            pg = await br.new_page(viewport={"width": 1440, "height": 900})
            errs = []
            pg.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
            pg.on("console", lambda m: errs.append(m.type + ": " + m.text) if m.type == "error" else None)
            t0 = time.time()
            await pg.goto(URL, wait_until="domcontentloaded")
            await pg.wait_for_function("document.querySelectorAll('#list .it').length > 3", timeout=20000)
            print("页面就绪 %.1fs" % (time.time() - t0))

            # ---------- 1. 默认画法 ----------
            st = await pg.evaluate("() => ({style: S.vizStyle, chip: document.getElementById('btnStyle').textContent, "
                                   "cur: S.cur && S.cur.bvid, sec: S.cur && S.cur.seconds, parts: S.cur && S.cur.parts.length, "
                                   "localfs: LOCAL_FS, viz: VIZ.info().style})")
            print("初始状态:", json.dumps(st, ensure_ascii=False))
            ok(st["style"] == "map", "默认画法是地图")
            ok(st["chip"] == "地图", "芯片文案是「地图」", st["chip"])
            ok(st["localfs"] is True, "走的是本地文件路径（LOCAL_FS）")

            # ---------- 1b. 曲库行显示 B 站投稿时间 ----------
            pd = await pg.evaluate("""() => {
              const out = [];
              document.querySelectorAll('#list .it').forEach((el, i) => {
                if (i > 5) return;
                const m = el.querySelector('.m');
                const mm = m.textContent.match(/(\\d{4}-\\d{2}-\\d{2}) 投稿/);
                out.push({meta: m.textContent.replace(/\\s+/g, ' ').trim(), date: mm ? mm[1] : null,
                          overflow: m.scrollWidth > m.clientWidth + 1});
              });
              return out;
            }""")
            for r in pd[:3]:
                print("    行：%s" % r["meta"])
            ok(all(r["date"] for r in pd), "前 6 行都显示了投稿时间（YYYY-MM-DD 投稿）",
               "缺 %d 行" % sum(1 for r in pd if not r["date"]))
            ok(not any(r["overflow"] for r in pd), "投稿时间没把 meta 行撑爆（无横向溢出）")

            # ---------- 2. 地图算出来 ----------
            t1 = time.time()
            await pg.wait_for_function(
                "(() => { const m = S.cur && MAP.get(S.cur.bvid); return !!(m && m.ready); })()", timeout=180000)
            dt = time.time() - t1
            m = await pg.evaluate("""() => {
              const m = MAP.get(S.cur.bvid);
              const c = m.cols; let nz = 0, sum = 0;
              const hist = new Array(8).fill(0);
              for (let i = 0; i < c.length; i++) { const v = c[i]; if (v) nz++; sum += v; hist[v >> 5]++; }
              // 各频段（低/中/高）平均亮度，看是不是全被压在哪一段
              const band = [0, 0, 0], cnt = [0, 0, 0];
              for (let col = 0; col < m.nCols; col++) for (let b = 0; b < m.nB; b++) {
                const k = b < 16 ? 0 : (b < 48 ? 1 : 2); band[k] += c[col * m.nB + b]; cnt[k]++;
              }
              return {done: m.done, ready: m.ready, err: m.err, nCols: m.nCols, nB: m.nB, bytes: c.length,
                      nonzero: nz, mean: +(sum / c.length).toFixed(1),
                      hist: hist.map((x) => +(x / c.length * 100).toFixed(1)),
                      low: +(band[0] / cnt[0]).toFixed(1), mid: +(band[1] / cnt[1]).toFixed(1), high: +(band[2] / cnt[2]).toFixed(1),
                      heapMB: performance.memory ? Math.round(performance.memory.usedJSHeapSize / 1048576) : -1};
            }""")
            print("地图算完用时 %.1fs（歌曲 %d 秒 / %d 片）" % (dt, st["sec"], st["parts"]))
            print("  地图数据:", json.dumps(m, ensure_ascii=False))
            ok(m["ready"] and m["done"] == m["nCols"], "整首都算完了")
            ok(m["err"] is None, "没有报错", str(m["err"]))
            ok(m["nonzero"] > m["bytes"] * 0.2, "不是一片黑（非零占比 > 20%）", "%.1f%%" % (m["nonzero"] / m["bytes"] * 100))
            ok(m["mean"] > 12 and m["mean"] < 200, "平均亮度在合理区间", "mean=%.1f" % m["mean"])
            ok(m["low"] > m["high"], "低频比高频亮（符合音乐的实际能量分布）", "低%.0f 中%.0f 高%.0f" % (m["low"], m["mid"], m["high"]))

            # ---------- 3. 画布真的画出来了 ----------
            # 先把播放头挪到最后（整张都是「已播」态）再量，否则量到的是未播压暗态
            await pg.evaluate("() => { mapScrub = S.cur.seconds; }")
            await pg.wait_for_timeout(300)
            cv = await pg.evaluate("""() => {
              const c = document.getElementById('cv');
              const g = c.getContext('2d');
              const inf = VIZ.info();
              const lay = inf.lay;
              const img = g.getImageData(lay.x0, lay.yTop, lay.cw, lay.ch).data;
              let lit = 0, bright = 0;
              for (let i = 0; i < img.length; i += 4) {
                const v = img[i] + img[i + 1] + img[i + 2];
                if (v > 60) lit++;
                if (v > 500) bright++;
              }
              const n = img.length / 4;
              return {W: inf.W, H: inf.H, PX: inf.PX, lay, ramp: inf.ramp,
                      litPct: +(lit / n * 100).toFixed(1), brightPct: +(bright / n * 100).toFixed(1),
                      off: c.classList.contains('off')};
            }""")
            print("  画布:", json.dumps(cv, ensure_ascii=False))
            ok(not cv["off"], "画布是显示状态")
            ok(cv["litPct"] > 25, "地图区域有内容（亮像素占比 > 25%）", "%.1f%%" % cv["litPct"])
            ok(cv["brightPct"] > 0.5, "有高亮点（不是一片灰）", "%.1f%%" % cv["brightPct"])
            ok(cv["ramp"] == 10, "色阶是 10 级")
            ok(cv["lay"]["x1"] <= cv["W"] - 20, "右边给频率刻度留了 ≥20px（字不会被画布边缘切掉）",
               "x1=%d W=%d" % (cv["lay"]["x1"], cv["W"]))

            # ---------- 4. 播放头 ----------
            await pg.evaluate("() => { mapScrub = 0; }")
            await pg.wait_for_timeout(200)
            h0 = await pg.evaluate("""() => {
              const c = document.getElementById('cv'), g = c.getContext('2d'), lay = VIZ.info().lay;
              // 播放头在最左边：x0 这一列应该是最亮的白线
              const d = g.getImageData(lay.x0, lay.yTop, 1, lay.ch).data;
              let white = 0; for (let i = 0; i < d.length; i += 4) if (d[i] > 230 && d[i+1] > 225) white++;
              return white;
            }""")
            await pg.evaluate("() => { mapScrub = S.cur.seconds * 0.5; }")
            await pg.wait_for_timeout(250)
            h1 = await pg.evaluate("""() => {
              const c = document.getElementById('cv'), g = c.getContext('2d'), lay = VIZ.info().lay;
              const x = lay.x0 + Math.round(lay.cw * 0.5);
              const d = g.getImageData(x, lay.yTop, 1, lay.ch).data;
              let white = 0; for (let i = 0; i < d.length; i += 4) if (d[i] > 230 && d[i+1] > 225) white++;
              // 已播一半应该比未播一半亮
              const a = g.getImageData(lay.x0, lay.yTop, lay.cw, lay.ch).data;
              let left = 0, right = 0;
              const half = lay.cw >> 1;
              for (let y = 0; y < lay.ch; y++) for (let x = 0; x < lay.cw; x++) {
                const i = (y * lay.cw + x) * 4, v = a[i] + a[i+1] + a[i+2];
                if (x < half - 2) left += v; else if (x > half + 2) right += v;
              }
              return {white, left: Math.round(left / (half * lay.ch)), right: Math.round(right / (half * lay.ch))};
            }""")
            print("  播放头: 最左白线像素 %d；拖到 50%% 后中线白线像素 %d，已播/未播平均亮度 %d / %d"
                  % (h0, h1["white"], h1["left"], h1["right"]))
            ok(h0 > cv["lay"]["ch"] * 0.5,
               "播放头在起点时画在最左一列", "%d/%d" % (h0, cv["lay"]["ch"]))
            ok(h1["white"] > cv["lay"]["ch"] * 0.5, "拖到 50% 后播放头画在中线", "%d/%d" % (h1["white"], cv["lay"]["ch"]))
            ok(h1["left"] > h1["right"] * 1.15, "已播部分比未播部分亮", "%d vs %d" % (h1["left"], h1["right"]))
            await pg.evaluate("() => { mapScrub = -1; }")

            # ---------- 5. 点图跳播 ----------
            box = await pg.evaluate("() => { const r = document.getElementById('cv').getBoundingClientRect(); "
                                    "const inf = VIZ.info(); return {x: r.left, w: r.width, W: inf.W, lay: inf.lay}; }")
            tx = box["x"] + (box["lay"]["x0"] + box["lay"]["cw"] * 0.25) * (box["w"] / box["W"])
            ty = 450
            before = await pg.evaluate("() => ({scrub: mapScrub, part: partIdx, ct: au.currentTime})")
            await pg.mouse.move(tx, ty)
            await pg.mouse.down()
            mid = await pg.evaluate("() => mapScrub")
            await pg.mouse.up()
            after = await pg.evaluate("() => ({scrub: mapScrub, part: partIdx, ct: au.currentTime})")
            want = st["sec"] * 0.25
            print("  点图跳播: 按下时 mapScrub=%.1fs（目标 %.1fs），松开后 mapScrub=%s，partIdx %s→%s"
                  % (mid, want, after["scrub"], before["part"], after["part"]))
            ok(abs(mid - want) < max(3, st["sec"] * 0.01), "按下时播放头跟到点击位置", "%.1f vs %.1f" % (mid, want))
            ok(after["scrub"] == -1, "松手后恢复跟随实际播放")
            ok(after["part"] != before["part"] or abs(after["ct"] - before["ct"]) > 1, "真的跳过去了（分片或时间变了）")

            # ---------- 6. 曲库缩略图 ----------
            th = await pg.evaluate("""() => {
              const rows = [...document.querySelectorAll('#list .it')];
              let painted = 0, blank = 0;
              rows.forEach((el) => {
                const c = el.querySelector('canvas.th');
                if (!c) return;
                const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
                let lit = 0;
                for (let i = 0; i < d.length; i += 4) if (d[i] + d[i+1] + d[i+2] > 60) lit++;
                if (lit > c.width * c.height * 0.2) painted++; else blank++;
              });
              const cur = document.querySelector('#list .it.cur canvas.th');
              return {rows: rows.length, painted, blank, hasCanvas: rows.every((el) => !!el.querySelector('canvas.th')),
                      curW: cur ? cur.width : 0, curH: cur ? cur.height : 0,
                      curLit: cur ? (() => { const d = cur.getContext('2d').getImageData(0, 0, cur.width, cur.height).data;
                        let n = 0; for (let i = 0; i < d.length; i += 4) if (d[i] + d[i+1] + d[i+2] > 60) n++; return n; })() : 0};
            }""")
            print("  缩略图:", json.dumps(th, ensure_ascii=False))
            ok(th["hasCanvas"], "每一行都有缩略图画布")
            ok(th["painted"] >= 1, "至少有当前歌那行画出了缩略图", "画了 %d 行 / 共 %d 行" % (th["painted"], th["rows"]))
            ok(th["curLit"] > th["curW"] * th["curH"] * 0.2, "当前歌缩略图有内容")

            # 悬停触发：找一首还没算的歌，鼠标停 1 秒
            hov = await pg.evaluate("""() => {
              const rows = [...document.querySelectorAll('#list .it')];
              for (const el of rows) {
                const b = el.dataset.bvid;
                if (b === S.cur.bvid) continue;
                const m = MAP.get(b);
                if (!m) { const r = el.getBoundingClientRect(); return {bvid: b, x: r.left + 40, y: r.top + r.height / 2}; }
              }
              return null;
            }""")
            if hov:
                await pg.mouse.move(hov["x"], hov["y"])
                await pg.wait_for_timeout(900)
                hv = await pg.evaluate("(b) => { const m = MAP.get(b); return m ? {running: m.running, done: m.done, ready: m.ready, err: m.err} : null; }", hov["bvid"])
                print("  悬停触发:", hov["bvid"], json.dumps(hv, ensure_ascii=False))
                ok(hv is not None and (hv["running"] or hv["done"] > 0 or hv["ready"]), "悬停 0.5s 后开始算那首歌的缩略图")
                await pg.wait_for_timeout(1500)

            # ---------- 7. 三态画法切换 ----------
            seq = []
            for _ in range(3):
                await pg.click("#btnStyle")
                await pg.wait_for_timeout(350)
                seq.append(await pg.evaluate("() => ({s: S.vizStyle, chip: document.getElementById('btnStyle').textContent, "
                                             "viz: VIZ.info().style, on: document.getElementById('btnStyle').classList.contains('on')})"))
            print("  芯片连点三次:", json.dumps(seq, ensure_ascii=False))
            ok([x["s"] for x in seq] == ["curve", "ridge", "map"], "地图 → 曲线 → 山脉 → 地图 转一圈")
            ok(all(x["s"] == x["viz"] for x in seq), "画布真的跟着切了")
            await pg.keyboard.press("4")
            await pg.wait_for_timeout(300)
            k4 = await pg.evaluate("() => S.vizStyle")
            ok(k4 == "curve", "数字键 4 也能转", k4)
            # 细节层点一下回地图
            await pg.mouse.click(tx, ty)
            await pg.wait_for_timeout(300)
            back = await pg.evaluate("() => S.vizStyle")
            ok(back == "map", "曲线层点主画面回到地图", back)

            # ---------- 8. 截图 ----------
            await pg.evaluate("() => { mapScrub = S.cur.seconds * 0.37; }")
            await pg.wait_for_timeout(400)
            await pg.screenshot(path=os.path.join(SHOTS, "map_check.png"))
            await pg.evaluate("() => { mapScrub = -1; }")
            print("  截图:", os.path.join(SHOTS, "map_check.png"))

            print("\n控制台报错:", errs[:8] if errs else "无")
            real = [e for e in errs if "favicon" not in e and "404" not in e]
            ok(not real, "没有真的报错", "; ".join(real[:3]))
            await br.close()
    finally:
        srv.terminate()
        shutil.rmtree(TDIR, ignore_errors=True)

    print("\n%d 项失败" % len(fails))
    if fails:
        for f in fails:
            print("  - " + f)
    sys.exit(1 if fails else 0)


asyncio.run(main())
