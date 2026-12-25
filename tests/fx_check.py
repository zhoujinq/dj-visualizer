# -*- coding: utf-8 -*-
"""v2.5.0 微动效层验收：流体高亮 / 卡片追光 / 磁吸按钮 / 玻璃停靠栏 + 一个总闸。

背景：用户看完 B 站《让AI网页瞬间变高级的8个神级动效》，要把能落地的用进 DJ 页面。
纪律两条：
  1. 只动 UI 装饰（主题胶囊、传输键、曲库行），不碰 canvas 里的频谱主体；
  2. 四个动效共用一个总闸（右上角「动效」chip / 按 M），关掉后必须退回 v2.4.1 的样子 ——
     「关不掉」是用户零容忍的事，所以这一条必须单独验。

用法：python tests/fx_check.py
前置：本地服务已在 http://127.0.0.1:8765/ 运行（tools/make_local.py 产物）
"""
import json
import os
import time

from playwright.sync_api import sync_playwright

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = "http://127.0.0.1:8765/"
SHOTS = os.path.join(BASE, "shots")
os.makedirs(SHOTS, exist_ok=True)

results = []


def chk(name, ok, detail=""):
    results.append({"name": name, "ok": bool(ok), "detail": detail})
    print(("  ✓ " if ok else "  ✗ ") + name + ("  " + detail if detail else ""), flush=True)


# 读 transform：none 时 DOMMatrix 构造函数会抛，所以先挡掉
MAT = """(sel) => {
  const el = document.querySelector(sel);
  const t = getComputedStyle(el).transform;
  if (!t || t === 'none') return {tx: 0, ty: 0, s: 1, raw: 'none'};
  const m = new DOMMatrixReadOnly(t);
  return {tx: m.m41, ty: m.m42, s: m.a, raw: t};
}"""

# 点一次主题 chip，并用 rAF 把胶囊整段动画的轨迹采下来。
# 目标位置必须在点击之后量：选中态是加粗的，chip 宽度会跟着变，点击前量的数对不上。
SWEEP = """async (theme) => {
  const pill = document.querySelector('#pill');
  const chip = document.querySelector('#segTheme .chip[data-theme="' + theme + '"]');
  const r0 = pill.getBoundingClientRect();
  chip.click();
  const to = chip.getBoundingClientRect();
  const out = [];
  const t0 = performance.now();
  while (performance.now() - t0 < 800) {
    await new Promise((r) => requestAnimationFrame(r));
    const r = pill.getBoundingClientRect();
    out.push({t: performance.now() - t0, l: r.left, w: r.width});
  }
  return {from: {l: r0.left, w: r0.width}, to: {l: to.left, w: to.width}, samples: out};
}"""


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
    # 上一轮可能留了开关状态，先清掉，测「默认是什么」
    pg.evaluate("localStorage.removeItem('dj.fx'); localStorage.setItem('dj.theme','dj')")
    pg.reload(wait_until="domcontentloaded")
    pg.wait_for_function("window.LIBRARY && document.querySelectorAll('#list .it').length>0",
                         timeout=15000)
    pg.wait_for_timeout(600)

    def center(sel):
        """按键的几何中心（用 offsetLeft 算，不受 transform 影响）"""
        return pg.evaluate("""(sel) => {
            const b = document.querySelector(sel), pe = b.offsetParent;
            const p = pe.getBoundingClientRect();
            return {x: p.left + pe.clientLeft + b.offsetLeft + b.offsetWidth / 2,
                    y: p.top + pe.clientTop + b.offsetTop + b.offsetHeight / 2};
        }""", sel)

    # ---- 1 总闸默认开 ----
    st = pg.evaluate("""() => ({body: document.body.classList.contains('fx'),
                                chip: $('btnFx').classList.contains('on'),
                                ls: localStorage.getItem('dj.fx')})""")
    chk("默认开着：body.fx + 「动效」chip 高亮", st["body"] and st["chip"], str(st))

    # ---- 2 ① 流体高亮：静止时胶囊盖住当前主题 ----
    rest = pg.evaluate("""() => {
        const pill = $('pill'), act = document.querySelector('#segTheme .chip.on');
        const a = pill.getBoundingClientRect(), b = act.getBoundingClientRect();
        return {pl: a.left, pw: a.width, cl: b.left, cw: b.width,
                op: getComputedStyle(pill).opacity, theme: act.dataset.theme};
    }""")
    chk("静止时胶囊正好盖住选中的主题 chip",
        abs(rest["pl"] - rest["cl"]) < 1.5 and abs(rest["pw"] - rest["cw"]) < 1.5
        and rest["op"] == "1" and rest["theme"] == "dj",
        "胶囊 left=%.1f w=%.1f / chip left=%.1f w=%.1f 透明度=%s"
        % (rest["pl"], rest["pw"], rest["cl"], rest["cw"], rest["op"]))

    # ---- 3 向右切：先拉伸 → 再滑过去 → 最后回弹 ----
    sw = pg.evaluate(SWEEP, "lofi")
    ws = [s["w"] for s in sw["samples"]]
    ls = [s["l"] for s in sw["samples"]]
    chk("向右切：先拉长盖住新旧两个位置", max(ws) > sw["to"]["w"] + 3,
        "最宽 %.1fpx > 目标 %.1fpx" % (max(ws), sw["to"]["w"]))
    chk("向右切：滑到位后与目标 chip 重合",
        abs(ws[-1] - sw["to"]["w"]) < 1.5 and abs(ls[-1] - sw["to"]["l"]) < 1.5,
        "末帧 left=%.1f w=%.1f / 目标 left=%.1f w=%.1f"
        % (ls[-1], ws[-1], sw["to"]["l"], sw["to"]["w"]))
    chk("向右切：到位时过冲了一下（回弹）", max(ls) > sw["to"]["l"] + 0.5,
        "最右 %.1fpx > 目标 %.1fpx" % (max(ls), sw["to"]["l"]))
    chk("切完主题真的换成了 lofi",
        pg.evaluate("() => S.theme") == "lofi", pg.evaluate("() => S.theme"))

    # ---- 4 向左切：左边缘先伸过去，右边缘再收回来 ----
    sw2 = pg.evaluate(SWEEP, "dj")
    ws2 = [s["w"] for s in sw2["samples"]]
    ls2 = [s["l"] for s in sw2["samples"]]
    chk("向左切：同样先拉长再收回",
        max(ws2) > sw2["to"]["w"] + 3 and abs(ws2[-1] - sw2["to"]["w"]) < 1.5,
        "最宽 %.1fpx → 末帧 %.1fpx / 目标 %.1fpx" % (max(ws2), ws2[-1], sw2["to"]["w"]))
    chk("向左切：收回时宽度过冲（回弹）", min(ws2) < sw2["to"]["w"] - 0.5,
        "最窄 %.1fpx < 目标 %.1fpx" % (min(ws2), sw2["to"]["w"]))
    chk("向左切：左边缘没有来回跳（先伸过去就定住）",
        min(ls2) <= sw2["to"]["l"] + 0.5,
        "最左 %.1fpx / 目标 %.1fpx" % (min(ls2), sw2["to"]["l"]))

    # ---- 5 旧 bug 回归：切主题不该扫掉「曲线」的高亮 ----
    pg.evaluate("() => setVizStyle('ridge')")
    pg.evaluate("() => document.querySelector('#segTheme .chip[data-theme=\"lofi\"]').click()")
    pg.wait_for_timeout(120)
    keep = pg.evaluate("() => $('btnStyle').classList.contains('on')")
    chk("切主题后「曲线」高亮还在（修掉旧 bug）", keep, "btnStyle.on=%s" % keep)
    pg.evaluate("() => setVizStyle('curve')")
    pg.evaluate("() => document.querySelector('#segTheme .chip[data-theme=\"dj\"]').click()")
    pg.wait_for_timeout(700)

    # ---- 6 ⑤ 磁吸按钮：鼠标还没碰到就被吸过去 ----
    pc = center("#btnPlay")
    pg.mouse.move(pc["x"] + 46, pc["y"] - 12)
    pg.wait_for_timeout(220)
    m = pg.evaluate(MAT, "#btnPlay")
    chk("磁吸：鼠标在播放键右侧 46px，按钮朝鼠标方向被吸过去",
        m["tx"] > 1 and m["ty"] < -0.2 and abs(m["tx"]) < 20,
        "位移 (%.2f, %.2f)px" % (m["tx"], m["ty"]))
    pg.mouse.move(pc["x"] - 46, pc["y"] + 12)
    pg.wait_for_timeout(220)
    m2 = pg.evaluate(MAT, "#btnPlay")
    chk("磁吸：鼠标换到左侧，按钮跟着往另一侧吸",
        m2["tx"] < -1 and m2["ty"] > 0.2, "位移 (%.2f, %.2f)px" % (m2["tx"], m2["ty"]))
    # 按下去微微收缩
    pg.mouse.move(pc["x"], pc["y"])
    pg.wait_for_timeout(150)
    before = pg.evaluate(MAT, "#btnPlay")["s"]
    pg.mouse.down()
    pg.wait_for_timeout(150)
    pressed = pg.evaluate(MAT, "#btnPlay")["s"]
    pg.mouse.up()
    pg.wait_for_timeout(200)
    after = pg.evaluate(MAT, "#btnPlay")["s"]
    chk("按下收缩、松开弹回", pressed < before - 0.05 and after > pressed + 0.05,
        "%.3f → %.3f → %.3f" % (before, pressed, after))
    # 离开 deck 就弹回原位
    pg.mouse.move(720, 300)
    pg.wait_for_timeout(700)
    m3 = pg.evaluate(MAT, "#btnPlay")
    chk("鼠标离开 DJ 台，按钮弹回原位", m3["raw"] == "none", m3["raw"])

    # ---- 7 ⑧ 玻璃停靠栏：悬停一个键，旁边的跟着起伏（波浪） ----
    def wave(sel):
        c = center(sel)
        pg.mouse.move(c["x"], c["y"])
        pg.wait_for_timeout(220)
        return pg.evaluate("""() => Array.from(document.querySelectorAll('#deck .ctl .bt'))
            .map((b) => { const t = getComputedStyle(b).transform;
                           if (!t || t === 'none') return 1;
                           return new DOMMatrixReadOnly(t).a; })""")

    w1 = wave("#btnPrev")
    chk("悬停 ⏮：它最大、▶ 次之、⏭ 最小（波浪而不是一起放大）",
        w1[0] > 1.15 and w1[0] > w1[1] > w1[2] > 1.0,
        "⏮ %.3f / ▶ %.3f / ⏭ %.3f" % tuple(w1))
    w2 = wave("#btnNext")
    chk("悬停 ⏭：波峰跟着鼠标走到右边",
        w2[2] > 1.15 and w2[2] > w2[1] > w2[0] > 1.0,
        "⏮ %.3f / ▶ %.3f / ⏭ %.3f" % tuple(w2))
    pg.mouse.move(720, 300)
    pg.wait_for_timeout(600)
    w3 = pg.evaluate("""() => Array.from(document.querySelectorAll('#deck .ctl .bt'))
        .map((b) => getComputedStyle(b).transform)""")
    chk("鼠标离开后三个键全部复位", all(v == "none" for v in w3), str(w3))

    # ---- 8 ② 卡片追光 ----
    row = pg.evaluate("""() => { const it = document.querySelectorAll('#list .it')[2];
        const r = it.getBoundingClientRect();
        return {x: r.left + r.width / 2, y: r.top + r.height / 2}; }""")
    SPOT = """() => { const it = document.querySelectorAll('#list .it')[2];
        return {mx: it.style.getPropertyValue('--mx'), my: it.style.getPropertyValue('--my'),
                glow: getComputedStyle(it, '::after').opacity,
                fill: getComputedStyle(it, '::before').opacity}; }"""
    pg.mouse.move(row["x"], row["y"])
    t0 = time.time()
    sp = pg.evaluate(SPOT)
    while time.time() - t0 < 1.5 and not (float(sp["glow"]) > 0.9 and float(sp["fill"]) > 0.9):
        pg.wait_for_timeout(60)
        sp = pg.evaluate(SPOT)
    took = time.time() - t0
    chk("追光：鼠标位置写进 CSS 变量", bool(sp["mx"]) and bool(sp["my"]),
        "--mx=%s --my=%s" % (sp["mx"], sp["my"]))
    chk("追光：边框光与内部淡光都亮起来", float(sp["glow"]) > 0.9 and float(sp["fill"]) > 0.9,
        "边框 %s / 内部 %s，%.0fms 到位" % (sp["glow"], sp["fill"], took * 1000))
    # 列表整块重建（切歌、缓存完成、点收藏都会触发）时，鼠标底下那行不能重新淡入一次
    pg.evaluate("() => renderList()")
    pg.wait_for_timeout(140)
    spr = pg.evaluate(SPOT)
    chk("列表重建时鼠标底下的光不闪（保持亮着）", float(spr["glow"]) > 0.9,
        "重建后边框 %s" % spr["glow"])
    pg.mouse.move(720, 300)
    pg.wait_for_timeout(200)
    sp2 = pg.evaluate("""() => { const it = document.querySelectorAll('#list .it')[2];
        return {mx: it.style.getPropertyValue('--mx'), glow: getComputedStyle(it, '::after').opacity}; }""")
    chk("追光：鼠标移开，变量清掉、光熄掉",
        sp2["mx"] == "" and float(sp2["glow"]) < 0.5,
        "--mx=%r 边框 %s" % (sp2["mx"], sp2["glow"]))

    pg.screenshot(path=os.path.join(SHOTS, "fx_on.png"))

    # ---- 9 总闸关掉：四个动效一起失效 ----
    pg.keyboard.press("m")
    pg.wait_for_timeout(250)
    off = pg.evaluate("""() => ({
        body: document.body.classList.contains('fx'),
        chip: $('btnFx').classList.contains('on'),
        ls: localStorage.getItem('dj.fx'),
        pillOp: getComputedStyle($('pill')).opacity,
        chipBg: getComputedStyle(document.querySelector('#segTheme .chip.on')).backgroundColor,
        chipColor: getComputedStyle(document.querySelector('#segTheme .chip.on')).color
    })""")
    chk("按 M 关掉：body.fx 消失、chip 不高亮、胶囊隐藏",
        (not off["body"]) and (not off["chip"]) and off["pillOp"] == "0"
        and off["ls"] == "0", str(off))
    chk("关掉后选中的主题 chip 仍有实心底色（不黑字压黑底）",
        off["chipBg"] != "rgba(0, 0, 0, 0)", off["chipBg"])

    pg.mouse.move(pc["x"] + 46, pc["y"] - 12)
    pg.wait_for_timeout(220)
    m4 = pg.evaluate(MAT, "#btnPlay")
    chk("关掉后：鼠标靠近播放键不再被吸走", m4["raw"] == "none", m4["raw"])
    pg.mouse.move(row["x"], row["y"])
    pg.wait_for_timeout(300)
    sp3 = pg.evaluate("""() => { const it = document.querySelectorAll('#list .it')[2];
        return {mx: it.style.getPropertyValue('--mx'), glow: getComputedStyle(it, '::after').opacity}; }""")
    chk("关掉后：曲库行不再追光", sp3["mx"] == "" and float(sp3["glow"]) < 0.5,
        "--mx=%r 边框 %s" % (sp3["mx"], sp3["glow"]))
    pg.mouse.move(720, 300)
    pg.wait_for_timeout(150)
    sw3 = pg.evaluate(SWEEP, "lofi")
    ws3 = [s["w"] for s in sw3["samples"]]
    chk("关掉后：切主题是瞬移，没有拉伸过程",
        max(ws3) - min(ws3) < 1.5 and abs(ws3[-1] - sw3["to"]["w"]) < 1.5,
        "宽度波动 %.2fpx" % (max(ws3) - min(ws3)))
    pg.evaluate("() => document.querySelector('#segTheme .chip[data-theme=\"dj\"]').click()")
    pg.wait_for_timeout(200)
    pg.screenshot(path=os.path.join(SHOTS, "fx_off.png"))

    # ---- 10 开关会被记住 ----
    pg.reload(wait_until="domcontentloaded")
    pg.wait_for_function("window.LIBRARY && document.querySelectorAll('#list .it').length>0",
                         timeout=15000)
    pg.wait_for_timeout(400)
    still = pg.evaluate("() => document.body.classList.contains('fx')")
    chk("刷新后还是关着（开关被记住）", not still, "body.fx=%s" % still)
    pg.keyboard.press("m")
    pg.wait_for_timeout(200)
    back = pg.evaluate("() => document.body.classList.contains('fx')")
    chk("再按 M 开回来", back, "body.fx=%s" % back)

    chk("控制台无报错", not errs, str(errs[:3]))
    br.close()

json.dump({"results": results},
          open(os.path.join(SHOTS, "fx_report.json"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)
bad = [r for r in results if not r["ok"]]
print("\n%d 项检查，失败 %d 项" % (len(results), len(bad)))
raise SystemExit(1 if bad else 0)
