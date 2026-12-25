# -*- coding: utf-8 -*-
"""v2.4.0「山脉」画法的验收（v2.6.0 起画法是 地图 → 曲线 → 山脉 三态循环）。

验的是「用户看得见的东西」：
  1 默认画法没被动过（v2.6.0 起默认是地图，不是曲线）
  2 从地图按两次 4（地图 → 曲线 → 山脉），渲染器确实换成了 ridge
  3 画面里真的有多层山（亮线分布在很多行上），不是把曲线画糊了
  4 调色板没变 —— 还是白紫单色相那 10 色，没有混进别的颜色
  5 鼓点来时最前几行往上顶、整屏抬亮
  6 真曲子播放时画面在动
  7 切换写进 localStorage，刷新后还是山脉
  8 再按两次 4 能从山脉回到曲线（随时可退）

用法：先 python tools/make_local.py，再让本地服务在 http://127.0.0.1:8765/ 跑着，然后
      python tests/ridge_check.py
产物：shots/ridge_*.png、shots/ridge_report.json
"""
import asyncio
import json
import os
import sys

from playwright.async_api import async_playwright

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765/"
SHOTS = os.path.join(BASE, "shots")
os.makedirs(SHOTS, exist_ok=True)

PALETTE = {0x07040f, 0x0e081e, 0x150c2c, 0x221449, 0x2a1a5c,
           0x4f33c4, 0x8a63ff, 0xc9b6ff, 0xf6f1ff, 0xff7ae0}

# 喂合成频谱 + 读缓冲，必须在同一个 evaluate 里做完（否则页面自己的 rAF 会用待机数据重画一帧）
# 假时钟：每次 draw 走 16.667ms，55ms 推一行历史，34 行 ≈ 1.9 秒的山才长得出来
PROBE = """([spec, pulse, frames, style]) => {
  const c = document.getElementById('cv'), g = c.getContext('2d');
  const W = c.width, H = c.height;
  const f = new Uint8Array(1024);
  for (const [a, b, v] of spec) for (let i = a; i <= b; i++) f[i] = v;
  const o = { freq: f, sr: 48000, fft: 2048, bass: 0, mid: 0, high: 0, level: 0,
              pulse: pulse, down: 0, sens: 0.5, power: 1, smooth: 0.6,
              inset: 0, bottom: 790, style: style };
  const real = performance.now.bind(performance);
  let t = real();
  performance.now = () => (t += 16.667);
  try { for (let k = 0; k < frames; k++) VIZ.draw(o); } finally { performance.now = real; }
  const d = g.getImageData(0, 0, W, H).data;
  const pal = new Set();
  const rowLit = new Array(H).fill(0);
  let lum = 0, front = 0, frontN = 0;
  for (let y = 0; y < H; y++) {
    for (let x = 0; x < W; x++) {
      const i = (y * W + x) * 4, r = d[i], gg = d[i + 1], b = d[i + 2];
      pal.add((r << 16) | (gg << 8) | b);
      lum += r + gg + b;
      if (y < H * 0.72 && r > 200 && gg > 190 && b > 230) rowLit[y]++;
    }
  }
  // 有亮线的行数（每行至少 6 个亮像素才算一条山脊线）
  let lines = 0;
  for (let y = 0; y < H; y++) if (rowLit[y] >= 6) lines++;
  return { pal: Array.from(pal), lines, lum: lum / (W * H * 3), info: VIZ.info() };
}"""


def ok(name, cond, detail=""):
    print(("  ✓ " if cond else "  ✗ ") + name + ("  " + detail if detail else ""), flush=True)
    return bool(cond)


async def main():
    results = []
    errors = []
    async with async_playwright() as p:
        br = await p.chromium.launch(channel="chrome",
                                     args=["--autoplay-policy=no-user-gesture-required"])
        pg = await br.new_page(viewport={"width": 1440, "height": 900})
        pg.on("console", lambda m: errors.append(m.type + ": " + m.text)
              if m.type in ("error", "warning") else None)
        pg.on("pageerror", lambda e: errors.append(str(e)))
        await pg.goto(URL, wait_until="domcontentloaded")
        await pg.wait_for_function(
            "window.LIBRARY && document.querySelectorAll('#list .it').length>0", timeout=15000)
        await pg.wait_for_timeout(800)

        # 1 默认是地图（v2.6.0 起）；这条断言的作用是「山脉这个功能没把默认改掉」
        st = await pg.evaluate("() => ({style: S.vizStyle, btn: $('btnStyle').textContent})")
        results.append(ok("默认画法没被动过（v2.6.0 起是地图）",
                          st["style"] == "map" and st["btn"] == "地图",
                          "S.vizStyle=%s 按钮=%s" % (st["style"], st["btn"])))

        # 2 从地图按两次 4：地图 → 曲线 → 山脉
        await pg.keyboard.press("4")
        await pg.wait_for_timeout(350)
        st1 = await pg.evaluate("() => ({style: S.vizStyle, btn: $('btnStyle').textContent})")
        results.append(ok("按一次 4 从地图到曲线",
                          st1["style"] == "curve" and st1["btn"] == "曲线",
                          "S.vizStyle=%s 按钮=%s" % (st1["style"], st1["btn"])))
        await pg.keyboard.press("4")
        await pg.wait_for_timeout(400)
        st2 = await pg.evaluate("() => ({style: S.vizStyle, btn: $('btnStyle').textContent, info: VIZ.info()})")
        results.append(ok("再按一次 4 切到山脉，渲染器换成 ridge",
                          st2["style"] == "ridge" and st2["btn"] == "山脉"
                          and st2["info"]["style"] == "ridge",
                          "S.vizStyle=%s 按钮=%s 渲染器=%s 行数=%s"
                          % (st2["style"], st2["btn"], st2["info"]["style"], st2["info"]["rows"])))

        # 3 真的有多层山（对照：曲线画法只有一条顶边）
        spec = [[1, 8, 200], [40, 60, 120], [200, 400, 150]]
        cur = await pg.evaluate(PROBE, [spec, 0.3, 150, "curve"])
        rid = await pg.evaluate(PROBE, [spec, 0.3, 150, "ridge"])
        print("    亮线行数：曲线 %d 行 / 山脉 %d 行" % (cur["lines"], rid["lines"]))
        results.append(ok("山脉里真的有多层山脊线", rid["lines"] >= 12,
                          "山脉 %d 行亮线（曲线只有 %d 行）" % (rid["lines"], cur["lines"])))
        results.append(ok("山脉比曲线多出的是「历史」而不是把线画糊",
                          rid["lines"] > cur["lines"] + 6,
                          "差 %d 行" % (rid["lines"] - cur["lines"])))

        # 4 调色板
        extra = sorted(set(rid["pal"]) - PALETTE)
        results.append(ok("山脉也只用白紫调色板那 10 色", not extra,
                          "共 %d 色%s" % (len(rid["pal"]),
                                         "；多出 %s" % [hex(c) for c in extra[:5]] if extra else "")))
        mono = [c for c in rid["pal"] if c != 0xff7ae0
                and not ((c & 255) >= ((c >> 16) & 255) >= ((c >> 8) & 255))]
        results.append(ok("除粉色外全是同一色相（B ≥ R ≥ G）", not mono,
                          "违例 %s" % [hex(c) for c in mono[:4]] if mono else ""))

        # 5 鼓点
        p0 = await pg.evaluate(PROBE, [spec, 0.0, 150, "ridge"])
        p1 = await pg.evaluate(PROBE, [spec, 1.0, 150, "ridge"])
        p0b = await pg.evaluate(PROBE, [spec, 0.0, 150, "ridge"])
        results.append(ok("鼓点峰值把整屏抬亮", p1["lum"] > p0["lum"] + 0.5,
                          "平均亮度 %.2f → %.2f" % (p0["lum"], p1["lum"])))
        results.append(ok("脉冲撤掉后画面复原（不是单向累积）",
                          abs(p0b["lum"] - p0["lum"]) < 0.05,
                          "亮度 %.2f / %.2f" % (p0["lum"], p0b["lum"])))

        # 6 真曲子：画面在动
        await pg.evaluate("document.querySelector('#btnPlay').onclick()")
        await pg.wait_for_function("au.currentTime > 6", timeout=30000)
        await pg.wait_for_timeout(2600)          # 让山长出来（34 行 ≈ 1.9 秒）
        a = await pg.screenshot(clip={"x": 200, "y": 150, "width": 900, "height": 500})
        await pg.wait_for_timeout(700)
        b = await pg.screenshot(clip={"x": 200, "y": 150, "width": 900, "height": 500})
        results.append(ok("播放时画面在动", a != b,
                          "两张截图 %d / %d 字节" % (len(a), len(b))))
        await pg.screenshot(path=os.path.join(SHOTS, "ridge_playing.png"))
        await pg.evaluate("document.querySelector('#btnLib').onclick()")
        await pg.wait_for_timeout(600)
        await pg.screenshot(path=os.path.join(SHOTS, "ridge_lib_open.png"))

        # 7 刷新后还是山脉
        await pg.reload(wait_until="domcontentloaded")
        await pg.wait_for_function(
            "window.LIBRARY && document.querySelectorAll('#list .it').length>0", timeout=15000)
        await pg.wait_for_timeout(600)
        st3 = await pg.evaluate("() => ({style: S.vizStyle, btn: $('btnStyle').textContent})")
        results.append(ok("刷新后还是山脉（写进了 localStorage）",
                          st3["style"] == "ridge" and st3["btn"] == "山脉",
                          "S.vizStyle=%s 按钮=%s" % (st3["style"], st3["btn"])))

        # 8 从山脉按两次 4 回到曲线（山脉 → 地图 → 曲线，随时可退）
        await pg.keyboard.press("4")
        await pg.wait_for_timeout(350)
        await pg.keyboard.press("4")
        await pg.wait_for_timeout(400)
        st4 = await pg.evaluate("() => ({style: S.vizStyle, btn: $('btnStyle').textContent})")
        results.append(ok("再按两次 4 回到曲线（随时可退）",
                          st4["style"] == "curve" and st4["btn"] == "曲线",
                          "S.vizStyle=%s 按钮=%s" % (st4["style"], st4["btn"])))
        await pg.evaluate("localStorage.removeItem('dj.viz')")
        await br.close()

    real = [e for e in errors if "favicon" not in e.lower() and "willReadFrequently" not in e]
    results.append(ok("控制台无报错", not real, "; ".join(real[:3])))

    bad = [r for r in results if not r]
    json.dump({"pass": len(results) - len(bad), "fail": len(bad),
               "curve_lines": cur["lines"], "ridge_lines": rid["lines"]},
              open(os.path.join(SHOTS, "ridge_report.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("\n%d 项检查，失败 %d 项" % (len(results), len(bad)))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    asyncio.run(main())
