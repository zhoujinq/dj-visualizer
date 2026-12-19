# -*- coding: utf-8 -*-
"""节拍标定检查：同一段音乐下，不同「灵敏度」应给出不同的节拍数。

用法：先 python server.py，再 python tests/beat_check.py
"""
import sys

from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765"


def main():
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True,
                              args=["--autoplay-policy=no-user-gesture-required"])
        pg = b.new_page(viewport={"width": 1280, "height": 800})
        pg.goto(URL)
        pg.click("#gate")
        pg.wait_for_selector("#list .it", timeout=40000)
        pg.eval_on_selector_all(
            "#list .it .t",
            "els => (els.find(e=>e.textContent.includes('Dnb')) || els[0]).click()")
        pg.wait_for_function(
            "() => { const a=document.getElementById('au'); return !a.paused && a.currentTime>1; }",
            timeout=120000)

        res = {}
        for sens in (0.6, 1.2, 2.4):
            pg.evaluate("s => { S.params.sens = s; S.params.smooth = 0.6; }", sens)
            pg.wait_for_timeout(600)
            c0 = pg.evaluate("A.beatCount")
            pg.wait_for_timeout(4000)
            c1 = pg.evaluate("A.beatCount")
            res[sens] = c1 - c0
            print("灵敏度 %.1f → 4 秒 %d 拍" % (sens, c1 - c0))
        b.close()

    assert 5 <= res[1.2] <= 16, "默认灵敏度应落在 1.3~4 拍/秒：%s" % res
    assert res[2.4] > res[0.6], "灵敏度调高后节拍数应更多：%s" % res
    print("BEAT CHECK OK")


if __name__ == "__main__":
    main()
