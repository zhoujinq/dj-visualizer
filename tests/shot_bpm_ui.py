# -*- coding: utf-8 -*-
"""截一张「正在播放 + BPM 读数可见」的图，用于人工核验左上角卡片。"""
import os

from PIL import Image
from playwright.sync_api import sync_playwright

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = "http://127.0.0.1:8765/"

with sync_playwright() as p:
    br = p.chromium.launch(channel="chrome",
                           args=["--autoplay-policy=no-user-gesture-required"])
    pg = br.new_page(viewport={"width": 1440, "height": 900})
    pg.goto(URL, wait_until="domcontentloaded")
    pg.wait_for_function("window.LIBRARY && document.querySelectorAll('#list .it').length>0",
                         timeout=15000)
    n = pg.evaluate("document.querySelectorAll('#list .it').length")
    for i in range(min(n, 14)):
        pg.evaluate("i => document.querySelectorAll('#list .it')[i].click()", i)
        pg.wait_for_timeout(800)
        if pg.evaluate("au.paused"):
            pg.evaluate("document.querySelector('#btnPlay').onclick()")
        try:
            pg.wait_for_function("G.locked && G.bpm > 0", timeout=14000)
            break
        except Exception:
            continue
    pg.wait_for_function("A.pulse > 0.9", timeout=8000)
    pg.screenshot(path=os.path.join(BASE, "shots", "bpm_ui.png"))
    im = Image.open(os.path.join(BASE, "shots", "bpm_ui.png")).convert("RGB")
    # 只裁左上角卡片区域，放大看
    im.crop((0, 0, 460, 260)).resize((920, 520)).save(
        os.path.join(BASE, "shots", "bpm_ui_crop.png"))
    print("bpm=%s clarity=%.2f" % (pg.evaluate("document.querySelector('#bpmV').textContent"),
                                   pg.evaluate("G.clarity")))
    br.close()
