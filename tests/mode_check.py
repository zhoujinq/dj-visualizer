# -*- coding: utf-8 -*-
"""播放模式验收：列表循环 / 单曲循环 / 随机播放 —— 三种模式互斥、行为正确、UI 不误导。

背景：旧版是「🔀 随机」和「🔁 循环」两个独立开关。🔁 图标看着像列表循环，实际是单曲循环；
两个开关还能叠加（随机 + 单曲），点完根本不知道自己现在在什么模式。

用法：python tests/mode_check.py
前置：本地服务已在 http://127.0.0.1:8765/ 运行（tools/make_local.py 产物）
"""
import json
import os

from playwright.sync_api import sync_playwright

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = "http://127.0.0.1:8765/"
SHOTS = os.path.join(BASE, "shots")
os.makedirs(SHOTS, exist_ok=True)

results = []


def chk(name, ok, detail=""):
    results.append({"name": name, "ok": bool(ok), "detail": detail})
    print(("  ✓ " if ok else "  ✗ ") + name + ("  " + detail if detail else ""), flush=True)


with sync_playwright() as p:
    br = p.chromium.launch(channel="chrome",
                           args=["--autoplay-policy=no-user-gesture-required"])
    pg = br.new_page(viewport={"width": 1440, "height": 900})
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.on("console", lambda m: errs.append("console:" + m.text) if m.type == "error" else None)

    pg.goto(URL, wait_until="domcontentloaded")
    pg.wait_for_function("window.LIBRARY && document.querySelectorAll('#list .it').length>0",
                         timeout=15000)
    # 上一轮可能留了模式，先清掉，测「默认是什么」
    pg.evaluate("localStorage.removeItem('dj.mode')")
    pg.reload(wait_until="domcontentloaded")
    pg.wait_for_function("window.LIBRARY && document.querySelectorAll('#list .it').length>0",
                         timeout=15000)
    pg.wait_for_timeout(500)

    def on_modes():
        return pg.evaluate("""() => Array.from(document.querySelectorAll('#modes .bt'))
            .filter(b => b.classList.contains('on')).map(b => b.dataset.mode)""")

    def cur():
        return pg.evaluate("() => ({bvid: S.cur && S.cur.bvid, part: partIdx})")

    def play_nth(k):
        """播放当前可见列表里的第 k 首（k 可为负，从末尾数）"""
        pg.evaluate("k => play(listForNav()[k < 0 ? listForNav().length + k : k])", k)
        pg.wait_for_timeout(500)

    def fire_ended():
        """把播放位置标到最后一个分片，再伪造一个 ended 事件。

        分片没播完时 ended 只会「切下一段」，测不到模式逻辑 —— 所以先跳到最后一段。"""
        pg.evaluate("""() => {
            partIdx = S.cur.parts.length - 1;
            au.dispatchEvent(new Event('ended'));
        }""")
        pg.wait_for_timeout(600)

    # ---- 1 界面：三个按钮、文字、默认模式、互斥 ----
    labels = pg.evaluate("""() => Array.from(document.querySelectorAll('#modes .bt'))
        .map(b => b.textContent.trim())""")
    chk("三种模式按钮齐全且文字写明", labels == ["🔁 列表循环", "🔂 单曲循环", "🔀 随机播放"],
        str(labels))
    chk("默认是列表循环，只有一个高亮", on_modes() == ["list"], str(on_modes()))

    for m, zh in (("one", "单曲循环"), ("shuffle", "随机播放"), ("list", "列表循环")):
        pg.click("#modes .bt[data-mode='%s']" % m)
        got = on_modes()
        chk("点「%s」后只有它高亮（互斥）" % zh, got == [m], str(got))

    # 三个按钮都在可视区内，进度条没被挤没
    geo = pg.evaluate("""() => {
        const bs = Array.from(document.querySelectorAll('#modes .bt')).map(b => b.getBoundingClientRect());
        const sk = document.querySelector('#seek').getBoundingClientRect();
        return {right: Math.max(...bs.map(r => r.right)), w: Math.max(...bs.map(r => r.width)),
                seekW: sk.width, vw: innerWidth};
    }""")
    chk("模式按钮完整可见、进度条仍有空间", geo["right"] <= geo["vw"] and geo["seekW"] > 200,
        "按钮右缘 %.0f / 视口 %d，进度条宽 %.0fpx" % (geo["right"], geo["vw"], geo["seekW"]))

    # ---- 2 列表循环：播完换下一首，播到最后一首回到第一首 ----
    pg.click("#modes .bt[data-mode='list']")
    play_nth(0)
    first = cur()["bvid"]
    want = pg.evaluate("""() => { const l = listForNav();
        return l[(l.findIndex(v => v.bvid === S.cur.bvid) + 1) % l.length].bvid; }""")
    fire_ended()
    got = cur()["bvid"]
    chk("列表循环：播完自动换下一首", got == want and got != first,
        "%s → %s（期望 %s）" % (first, got, want))

    play_nth(-1)                      # 列表最后一首
    last = cur()["bvid"]
    head = pg.evaluate("() => listForNav()[0].bvid")
    fire_ended()
    got = cur()["bvid"]
    chk("列表循环：播到最后一首回到第一首", got == head and got != last,
        "末首 %s → %s（期望首首 %s）" % (last, got, head))

    # ---- 3 单曲循环：播完还是这一首，且回到开头 ----
    pg.click("#modes .bt[data-mode='one']")
    play_nth(2)
    before = cur()
    fire_ended()
    after = cur()
    chk("单曲循环：播完还是同一首", after["bvid"] == before["bvid"],
        "%s → %s" % (before["bvid"], after["bvid"]))
    chk("单曲循环：重播从头开始", after["part"] == 0, "partIdx=%d" % after["part"])

    # 手动点「下一首」必须换歌 —— 单曲循环只管「播完自动怎么办」
    pg.click("#btnNext")
    pg.wait_for_timeout(500)
    manual = cur()["bvid"]
    chk("单曲循环下手动「下一首」仍然换歌", manual != after["bvid"],
        "%s → %s" % (after["bvid"], manual))

    # ---- 4 随机播放：播完随机换一首，且不会换到正在播的这首 ----
    pg.click("#modes .bt[data-mode='shuffle']")
    play_nth(5)
    seen = [cur()["bvid"]]
    bad = []
    for _ in range(6):
        prev = cur()["bvid"]
        fire_ended()
        now = cur()["bvid"]
        if now == prev:
            bad.append(prev)
        seen.append(now)
    chk("随机播放：每次播完都换歌（不重播当前这首）", not bad,
        "重复 %s" % (bad or "无"))
    chk("随机播放：确实在乱跳（6 次里出现 ≥3 首不同的歌）", len(set(seen)) >= 3,
        "出现 %d 首：%s" % (len(set(seen)), seen))

    # ---- 5 模式会被记住 ----
    pg.click("#modes .bt[data-mode='one']")
    pg.reload(wait_until="domcontentloaded")
    pg.wait_for_function("window.LIBRARY && document.querySelectorAll('#list .it').length>0",
                         timeout=15000)
    pg.wait_for_timeout(400)
    chk("刷新后模式还是上次选的", on_modes() == ["one"], str(on_modes()))

    # ---- 6 快捷键 ----
    pg.keyboard.press("s")
    chk("按 S 切到随机播放", on_modes() == ["shuffle"], str(on_modes()))
    pg.keyboard.press("r")
    chk("按 R 切到单曲循环", on_modes() == ["one"], str(on_modes()))
    pg.click("#modes .bt[data-mode='list']")

    pg.screenshot(path=os.path.join(SHOTS, "mode_deck.png"))
    chk("控制台无报错", not errs, str(errs[:3]))
    br.close()

json.dump({"results": results},
          open(os.path.join(SHOTS, "mode_report.json"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)
bad = [r for r in results if not r["ok"]]
print("\n%d 项检查，失败 %d 项" % (len(results), len(bad)))
raise SystemExit(1 if bad else 0)
