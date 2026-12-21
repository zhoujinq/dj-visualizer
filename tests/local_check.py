# -*- coding: utf-8 -*-
"""本地版自测验收：对着真跑起来的本地站点做 10 项检查 + 90 秒卡顿实测。

用法：python tests/local_check.py [秒数]
前置：本地服务已在 http://127.0.0.1:8765/ 运行（tools/make_local.py 产出 + python -m http.server）
产物：shots/local_report.json、shots/local_*.png
"""
import json
import os
import re
import sys
import time

from playwright.sync_api import sync_playwright

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = "http://127.0.0.1:8765/"
SECS = int(sys.argv[1]) if len(sys.argv) > 1 else 90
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
    bad_http = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.on("response", lambda r: bad_http.append("%d %s" % (r.status, r.url))
          if r.status >= 400 else None)
    pg.on("console", lambda m: errs.append("console:" + m.text)
          if m.type == "error" else None)

    pg.goto(URL, wait_until="domcontentloaded")
    pg.wait_for_function("window.LIBRARY && document.querySelectorAll('#list .it').length>0",
                         timeout=15000)
    pg.wait_for_timeout(600)

    # 1 标题带版本号（不写死具体版本，否则每次发版都要改测试）
    title = pg.title()
    mv = re.search(r"v\d+\.\d+\.\d+", title)
    chk("标题带版本号", bool(mv), title)
    badge = pg.evaluate("document.querySelector('#now .bv').textContent")
    chk("角标版本与标题一致", bool(mv) and badge == mv.group(0),
        "%s vs %s" % (badge, mv.group(0) if mv else "-"))

    # 2 有 logo
    logo = pg.evaluate("!!document.querySelector('#now svg')")
    chk("标题旁有 logo", logo)

    # 3 没有开场遮罩
    gate = pg.evaluate("!!document.querySelector('#gate')")
    chk("没有开场遮罩", not gate)

    # 4 分类 chip 全部同一行
    tops = pg.evaluate(
        "Array.from(document.querySelectorAll('#chans .chip')).map(b=>b.getBoundingClientRect().top)")
    chk("分类 chip 同一行", len(set(round(t, 1) for t in tops)) == 1,
        "top=%s" % sorted(set(round(t, 1) for t in tops)))

    # 5 默认选中第一首、但没自动播
    cur = pg.evaluate("document.querySelector('#list .it.cur .t')?.textContent||''")
    paused = pg.evaluate("document.querySelector('audio').paused")
    chk("默认选中第一首且等待按播放", bool(cur) and paused, "当前=%s paused=%s" % (cur, paused))

    # 6 默认音量 100
    vol = pg.evaluate("document.querySelector('#vol').value")
    chk("默认音量 100", str(vol) == "100", "vol=%s" % vol)

    # 7 曲库默认展开 + 按钮高亮
    lib_open = pg.evaluate("document.querySelector('#lib').classList.contains('open')")
    btn_on = pg.evaluate("document.querySelector('#btnLib').classList.contains('on')")
    chk("曲库展开且按钮同步高亮", lib_open and btn_on)

    pg.screenshot(path=os.path.join(SHOTS, "local_1_open.png"))

    # 8 背景可隐藏
    pg.evaluate("document.querySelector('#btnBg').onclick()")
    pg.wait_for_timeout(400)
    hidden = pg.evaluate(
        "getComputedStyle(document.querySelector('#cv')).display==='none'")
    chk("点按钮能隐藏背景", hidden)
    pg.screenshot(path=os.path.join(SHOTS, "local_2_nobg.png"))
    pg.evaluate("document.querySelector('#btnBg').onclick()")
    pg.wait_for_timeout(400)
    shown = pg.evaluate(
        "getComputedStyle(document.querySelector('#cv')).display!=='none'")
    chk("再点能恢复背景", shown)

    # 9 曲库可收起
    pg.evaluate("document.querySelector('#btnLib').onclick()")
    pg.wait_for_timeout(500)
    closed = pg.evaluate("!document.querySelector('#lib').classList.contains('open')")
    chk("曲库可收起", closed)
    pg.evaluate("document.querySelector('#btnLib').onclick()")
    pg.wait_for_timeout(500)

    # 10 键盘 B 也能切背景
    pg.keyboard.press("b")
    pg.wait_for_timeout(300)
    kb = pg.evaluate("document.body.classList.contains('nobg')")
    pg.keyboard.press("b")
    chk("快捷键 B 可切背景", kb)

    # 11 v2.0：DJ 画面是低分辨率像素缓冲整数倍放大（不是糊掉的高分辨率渐变）
    viz = pg.evaluate("""() => {
      const c = document.querySelector('#cv'), cs = getComputedStyle(c), i = VIZ.info();
      return { bw: c.width, bh: c.height, sw: cs.width, sh: cs.height,
               ir: cs.imageRendering, px: i.PX, iw: innerWidth, ih: innerHeight };
    }""")
    chk("DJ 画面是像素缓冲整数倍放大",
        viz["bw"] * viz["px"] == int(viz["sw"].rstrip("px"))
        and viz["bh"] * viz["px"] == int(viz["sh"].rstrip("px"))
        and viz["px"] >= 2,
        "缓冲 %dx%d × %d → %s×%s" % (viz["bw"], viz["bh"], viz["px"], viz["sw"], viz["sh"]))
    chk("像素缓冲用最近邻放大", viz["ir"] == "pixelated", viz["ir"])

    # —— 播放 90 秒，实测卡顿 ——
    pg.evaluate("document.querySelector('#btnPlay').onclick()")
    pg.wait_for_timeout(2500)
    stats = pg.evaluate("""() => {
      const a = document.querySelector('audio');
      window.__st = { waiting:0, stallMs:0, last:performance.now() };
      a.addEventListener('waiting', () => { window.__st.waiting++; window.__st.t0 = performance.now(); });
      const done = () => { if (window.__st.t0) { window.__st.stallMs += performance.now()-window.__st.t0; window.__st.t0=0; } };
      a.addEventListener('playing', done); a.addEventListener('canplay', done);
      return { src: a.src.slice(0,60), dur: a.duration, t: a.currentTime };
    }""")
    print("  ▶ 起播 src=%s dur=%.1f t=%.2f" % (stats["src"], stats["dur"] or 0, stats["t"]),
          flush=True)
    chk("起播成功且时间在走", stats["t"] > 0.3, "currentTime=%.2f" % stats["t"])

    t0 = time.time()
    while time.time() - t0 < SECS:
        pg.wait_for_timeout(1000)
    s = pg.evaluate("""() => {
      const a = document.querySelector('audio');
      return Object.assign({ t: a.currentTime, paused: a.paused,
        msg: document.querySelector('#msg')?.textContent||'' }, window.__st);
    }""")
    played = s["t"]
    print("  ▶ 播放 %ds：played=%.1fs waiting=%d stallMs=%.0f msg=%r"
          % (SECS, played, s["waiting"], s["stallMs"], s["msg"]), flush=True)
    chk("90 秒里实际播放 ≥ %d 秒" % (SECS - 3), played >= SECS - 3,
        "played=%.1f" % played)
    chk("卡顿次数 ≤ 1", s["waiting"] <= 1, "waiting=%d stallMs=%.0f" % (s["waiting"], s["stallMs"]))
    chk("没有「缓冲中」提示", "缓冲" not in s["msg"], repr(s["msg"]))

    # BPM 读数必须与锁定状态一致：锁定→60–200 的数字；未锁定（清晰度不够，
    # 比如这首开头没鼓点）→ 必须是 "--"。不能出现「锁住了但读数是 --」或反之。
    st = pg.evaluate("() => ({ui: document.querySelector('#bpmV').textContent,"
                     " locked: G.locked, bpm: G.bpm, cl: G.clarity})")
    consistent = ((st["locked"] and st["ui"].isdigit() and 60 <= int(st["ui"]) <= 200)
                  or (not st["locked"] and st["ui"] == "--"))
    chk("BPM 读数与锁定状态一致", consistent,
        "界面 %s / locked=%s / bpm=%.1f / 清晰度 %.2f"
        % (st["ui"], st["locked"], st["bpm"], st["cl"]))

    # BPM 那一行不能被曲库面板盖住（v1.3.1 的真 bug：top 写死，正好压住这一行，
    # 数值有、看不见）。用 elementFromPoint 打在这一行中心，看命中的是不是它自己。
    hit = pg.evaluate("""() => {
      const r = document.querySelector('#now .bpm').getBoundingClientRect();
      const e = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
      return e ? !!e.closest('#now .bpm') : false;
    }""")
    chk("BPM 读数未被曲库面板遮挡", hit, "命中元素在 #now .bpm 内=%s" % hit)

    pg.screenshot(path=os.path.join(SHOTS, "local_3_playing.png"))

    # 切歌
    pg.evaluate("document.querySelectorAll('#list .it')[3].click()")
    pg.wait_for_timeout(3000)
    t2 = pg.evaluate("document.querySelector('audio').currentTime")
    cur2 = pg.evaluate("document.querySelector('#list .it.cur .t')?.textContent||''")
    chk("切歌能正常起播", t2 > 0.3, "新曲=%s t=%.2f" % (cur2, t2))

    # 跳到 80% 位置（跨分片）
    pg.evaluate("document.querySelector('#seek').value=800;"
                "document.querySelector('#seek').onchange({target:document.querySelector('#seek')})")
    pg.wait_for_timeout(3500)
    t3 = pg.evaluate("document.querySelector('audio').currentTime")
    chk("跨分片跳转正常", t3 > 5, "seek后 t=%.2f" % t3)

    chk("控制台无报错", not errs, "; ".join(errs[:3]))
    chk("没有 4xx/5xx 请求", not bad_http, "; ".join(bad_http[:4]))

    # —— 主题：lofi 必须是原速，古典必须是轮播图 ——
    pg.evaluate("document.querySelectorAll('#tools .chip')[1].click()")   # lofi
    pg.wait_for_timeout(2500)
    lofi = pg.evaluate("""() => {
      const v = document.querySelector('#bgv');
      return { dur: v.duration || 0, rate: v.playbackRate, src: v.currentSrc.slice(-24),
               paused: v.paused };
    }""")
    chk("lofi 循环片是原速", 5.5 <= lofi["dur"] <= 9.5 and abs(lofi["rate"] - 1) < 0.01,
        "dur=%.2fs rate=%s src=…%s" % (lofi["dur"], lofi["rate"], lofi["src"]))

    # —— v1.4.0：lofi 背景只留安静区（长椅男生 + 远处餐桌），等比例缩小居中 ——
    # 素材必须已裁掉右侧舞者/手风琴手：640x720；铺放必须是 contain 且不能再放大，
    # 否则裁完再 cover 会把人撑大、把男生挤出画面。
    calm = pg.evaluate("""() => {
      const v = document.querySelector('#bgv'), cs = getComputedStyle(v);
      return { w: v.videoWidth, h: v.videoHeight, fit: cs.objectFit,
               tf: cs.transform, src: v.currentSrc.split('/').pop() };
    }""")
    chk("lofi 素材是裁切后的安静版",
        (calm["w"], calm["h"]) == (640, 720) and calm["src"] == "lofi_calm.mp4",
        "%dx%d %s" % (calm["w"], calm["h"], calm["src"]))
    chk("lofi 等比例缩小（contain 且不放大）",
        calm["fit"] == "contain" and calm["tf"] in ("none", "matrix(1, 0, 0, 1, 0, 0)"),
        "object-fit=%s transform=%s" % (calm["fit"], calm["tf"]))

    # 像素级：收起曲库后截图，左右两侧必须是纯黑留边、中间必须有画面。
    # 这条能挡住「CSS 写对了但实际被别的层铺满」这类假通过。
    pg.evaluate("if (document.querySelector('#lib').classList.contains('open'))"
                "document.querySelector('#btnLib').onclick()")
    pg.wait_for_timeout(600)
    shot = os.path.join(SHOTS, "local_4_lofi.png")
    pg.screenshot(path=shot)
    pg.evaluate("document.querySelector('#btnLib').onclick()")
    pg.wait_for_timeout(600)
    pg.screenshot(path=os.path.join(SHOTS, "local_4_lofi_lib.png"))   # 曲库展开时男生不被挡
    try:
        import numpy as np
        from PIL import Image
        g = np.asarray(Image.open(shot).convert("L"), dtype=np.float32)
        left = float(g[300:600, 0:60].mean())
        right = float(g[300:600, -60:].mean())
        mid = float(g[300:600, 660:780].mean())
        chk("lofi 左右留黑边、中间有画面",
            left < 8 and right < 8 and mid > 15,
            "左 %.1f / 中 %.1f / 右 %.1f（亮度 0-255）" % (left, mid, right))
    except ImportError:
        print("  ! 跳过像素检查（缺 numpy / PIL）", flush=True)

    pg.evaluate("document.querySelectorAll('#tools .chip')[2].click()")   # 古典
    pg.wait_for_timeout(2000)
    cls = pg.evaluate("""() => {
      const im = document.querySelector('#bgi img.cur') || document.querySelector('#bgi img');
      if (!im) return { src:'', ok:false, n: document.querySelectorAll('#bgi img').length };
      return { src: im.currentSrc || im.src || '', ok: im.complete && im.naturalWidth > 0,
               n: document.querySelectorAll('#bgi img').length };
    }""")
    chk("古典主题有风景轮播图", cls["ok"], "共 %d 张，当前 …%s" % (cls["n"], cls["src"][-26:]))
    pg.screenshot(path=os.path.join(SHOTS, "local_5_classical.png"))

    br.close()

bad = [r for r in results if not r["ok"]]
json.dump({"results": results, "fail": len(bad)},
          open(os.path.join(SHOTS, "local_report.json"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)
print("\n%d 项检查，失败 %d 项" % (len(results), len(bad)))
sys.exit(1 if bad else 0)
