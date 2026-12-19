# -*- coding: utf-8 -*-
"""前端冒烟：真实浏览器打开本地服务 → 选歌 → 播放 → 三套主题截图。

用法：先 python server.py，再 python tests/ui_check.py [url]
产物：shots/*.png
"""
import os
import sys

from playwright.sync_api import sync_playwright

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOTS = os.path.join(BASE, "shots")
URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765"


def main():
    os.makedirs(SHOTS, exist_ok=True)
    errs = []
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True,
                              args=["--autoplay-policy=no-user-gesture-required"])
        pg = b.new_page(viewport={"width": 1440, "height": 900})
        pg.on("console", lambda m: errs.append("[console.%s] %s" % (m.type, m.text))
              if m.type == "error" else None)
        pg.on("pageerror", lambda e: errs.append("[pageerror] %s" % e))

        pg.goto(URL, wait_until="load")
        pg.click("#gate")
        pg.wait_for_selector("#list .it", timeout=40000)
        n = pg.eval_on_selector_all("#list .it", "els => els.length")
        print("列表条目:", n)
        print("频道:", pg.eval_on_selector_all("#chans .chip", "els => els.map(e=>e.textContent.trim())"))

        # 选一首短的，下载快
        idx = pg.evaluate("""() => {
            const items = [...document.querySelectorAll('#list .it')];
            let best = 0, bestLen = 1e9;
            items.forEach((el, i) => {
                const m = el.querySelector('.m').textContent.match(/(\\d+):(\\d+)$/);
                if (!m) return;
                const sec = (+m[1]) * 60 + (+m[2]);
                if (sec > 30 && sec < bestLen) { bestLen = sec; best = i; }
            });
            return best;
        }""")
        title = pg.eval_on_selector_all("#list .it .t", "els => els[%d].textContent" % idx)
        print("选歌:", title)
        pg.eval_on_selector_all("#list .it", "els => els[%d].click()" % idx)

        pg.wait_for_function(
            "() => { const a = document.getElementById('au'); return !a.paused && a.currentTime > 0.6; }",
            timeout=120000)
        print("播放中, currentTime =", pg.evaluate("document.getElementById('au').currentTime"))

        for theme in ("cyber", "serene", "rave"):
            pg.evaluate("t => setTheme(t)", theme)
            pg.wait_for_timeout(1600)
            st = pg.evaluate("() => ({theme: S.theme, params: S.params, pulse: A.pulse, bass: 0})")
            shot = os.path.join(SHOTS, "%s.png" % theme)
            pg.screenshot(path=shot)
            print("主题 %s -> params=%s 截图=%s" % (st["theme"], st["params"], shot))

        # 灵敏度参数是否真的影响节拍 + 分析器是否真有数据
        pg.evaluate("() => setTheme('cyber')")
        pg.wait_for_timeout(1200)
        peak = pg.evaluate("Math.max(...A.freq.slice(0, 64))")
        b1 = pg.evaluate("A.beatCount")
        pg.wait_for_timeout(4000)
        b2 = pg.evaluate("A.beatCount")
        print("频谱峰值(0-64):", peak, "| 4 秒内节拍数:", b2 - b1)
        assert peak > 8, "分析器没有拿到音频数据"

        # 切换主题不应打断播放
        print("播放仍在继续:", pg.evaluate("!document.getElementById('au').paused"))
        b.close()

    print("控制台错误:", errs if errs else "无")
    assert not errs, "前端存在报错"
    print("UI CHECK OK")


if __name__ == "__main__":
    main()
