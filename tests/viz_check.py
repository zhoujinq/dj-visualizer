# -*- coding: utf-8 -*-
"""v2.0 像素风频响曲线的验收。

验的是「用户看得见的东西」，不是「代码跑通了」：
  1 渲染器起来了、没有控制台报错
  2 画面真的是低分辨率像素缓冲 + 整数倍最近邻放大（不是糊成一片的高分辨率渐变）
  3 缓冲里只有白紫调色板那 10 个颜色 —— 单色相，没混进别的色
  4 低频有响应就弹左段、高频有响应就弹右段（喂合成频谱，两次对照）
  5 鼓点（pulse）能把整屏抬亮、曲线上跳
  6 真曲子播放时画面在动，而且低/中/高三段不是绑死一起动

用法：先让本地服务在 http://127.0.0.1:8765/ 跑起来，再 python tests/viz_check.py
产物：shots/viz_v2_*.png、shots/viz_report.json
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

# viz.js 的调色板（0xRRGGBB）：ink / 两个抖动中间色 / d1 d2 d3 d4 / l1 / wh / hot
PALETTE = {0x07040f, 0x0e081e, 0x150c2c, 0x221449, 0x2a1a5c,
           0x4f33c4, 0x8a63ff, 0xc9b6ff, 0xf6f1ff, 0xff7ae0}

# 读缓冲：调色板集合 + 三段各自「顶边白线」的平均 y（越小越靠上 = 该段越响）
READ = """() => {
  const c = document.getElementById('cv'), g = c.getContext('2d');
  const W = c.width, H = c.height, d = g.getImageData(0, 0, W, H).data;
  const pal = new Set(), sum = [0, 0, 0], cnt = [0, 0, 0];
  let lum = 0;
  for (let y = 0; y < H; y++) {
    for (let x = 0; x < W; x++) {
      const i = (y * W + x) * 4, r = d[i], gg = d[i + 1], b = d[i + 2];
      pal.add((r << 16) | (gg << 8) | b);
      lum += r + gg + b;
      if (y < H * 0.70 && r > 200 && gg > 190 && b > 230) {     // 顶边白线（排除下方文字）
        const f = x / W * 64, z = f < 21 ? 0 : f < 43 ? 1 : 2;
        sum[z] += y; cnt[z]++;
      }
    }
  }
  return { W, H, pal: Array.from(pal), cnt,
          top: sum.map((s, i) => cnt[i] >= 8 ? s / cnt[i] : null),
          lum: lum / (W * H * 3) };
}"""

# 喂合成频谱 + 读缓冲，必须在同一个 evaluate 里做完。
# 分成两次调用的话，中间页面自己的 rAF 会用待机数据重画一帧，量到的就是噪声
# （v2.0 第一轮就栽在这：明明 pulse=1 更亮，测出来反而更暗）。
# 另外临时把 performance.now 换成固定步长的假时钟 —— viz.js 用它算 dt，
# 不锁住的话每次喂帧的步长取决于机器快慢，结果不可复现。
PROBE = """([spec, pulse, frames]) => {
  const c = document.getElementById('cv'), g = c.getContext('2d');
  const W = c.width, H = c.height;
  const f = new Uint8Array(1024);
  for (const [a, b, v] of spec) for (let i = a; i <= b; i++) f[i] = v;
  const o = { freq: f, sr: 48000, fft: 2048, bass: 0, mid: 0, high: 0, level: 0,
              pulse: pulse, down: 0, sens: 0.5, power: 1, smooth: 0.6,
              inset: 0, bottom: 790 };
  const real = performance.now.bind(performance);
  let t = real();
  performance.now = () => (t += 16.667);
  try { for (let k = 0; k < frames; k++) VIZ.draw(o); } finally { performance.now = real; }
  const d = g.getImageData(0, 0, W, H).data;
  const pal = new Set(), sum = [0, 0, 0], cnt = [0, 0, 0];
  let lum = 0;
  for (let y = 0; y < H; y++) {
    for (let x = 0; x < W; x++) {
      const i = (y * W + x) * 4, r = d[i], gg = d[i + 1], b = d[i + 2];
      pal.add((r << 16) | (gg << 8) | b);
      lum += r + gg + b;
      if (y < H * 0.70 && r > 200 && gg > 190 && b > 230) {
        const z = x / W * 64 < 21 ? 0 : x / W * 64 < 43 ? 1 : 2;
        sum[z] += y; cnt[z]++;
      }
    }
  }
  return { pal: Array.from(pal), cnt, lum: lum / (W * H * 3),
           top: sum.map((s, i) => cnt[i] >= 8 ? s / cnt[i] : null) };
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
        # v2.6.0 起默认主画面是「地图」，而这个测试量的是**曲线**渲染器（三段顶边 y、鼓点上跳），
        # 所以先切回曲线再量 —— 地图那条路由 check_d2.py 单独验。
        await pg.evaluate("() => { setVizStyle('curve', true); }")
        await pg.wait_for_timeout(300)

        # 1 渲染器
        st = await pg.evaluate("() => ({on: useViz, theme: S.theme, info: VIZ.info()})")
        results.append(ok("像素渲染器已启用", st["on"] and st["theme"] == "dj",
                          "useViz=%s theme=%s 缓冲=%dx%d PX=%d"
                          % (st["on"], st["theme"], st["info"]["W"], st["info"]["H"], st["info"]["PX"])))

        # 2 低分辨率缓冲 + 整数倍放大 + 最近邻
        geo = await pg.evaluate("""() => {
          const c = document.getElementById('cv'), cs = getComputedStyle(c);
          return { bw: c.width, bh: c.height, sw: cs.width, sh: cs.height,
                   ir: cs.imageRendering, iw: innerWidth, ih: innerHeight };
        }""")
        results.append(ok("缓冲是 1/%d 分辨率且整数倍放大"
                          % st["info"]["PX"],
                          geo["bw"] * st["info"]["PX"] == int(geo["sw"].rstrip("px"))
                          and geo["bh"] * st["info"]["PX"] == int(geo["sh"].rstrip("px"))
                          and geo["sw"].rstrip("px") == str(geo["iw"]),
                          "缓冲 %dx%d → CSS %s×%s（窗口 %dx%d）"
                          % (geo["bw"], geo["bh"], geo["sw"], geo["sh"], geo["iw"], geo["ih"])))
        results.append(ok("最近邻放大（image-rendering: pixelated）",
                          geo["ir"] == "pixelated", geo["ir"]))

        # 3 调色板：只有白紫那 10 色
        r = await pg.evaluate(PROBE, [[[1, 8, 200], [40, 60, 120], [200, 400, 150]], 0.3, 150])
        extra = sorted(set(r["pal"]) - PALETTE)
        results.append(ok("缓冲里只有白紫调色板的 10 个颜色", not extra,
                          "共 %d 色%s" % (len(r["pal"]),
                                         "；多出 %s" % [hex(c) for c in extra[:5]] if extra else "")))
        mono = [c for c in r["pal"] if c != 0xff7ae0
                and not ((c & 255) >= ((c >> 16) & 255) >= ((c >> 8) & 255))]
        results.append(ok("除粉色峰值点外全是同一色相（B ≥ R ≥ G）", not mono,
                          "违例 %s" % [hex(c) for c in mono[:4]] if mono else ""))

        # 4 低频响 → 左段弹；高频响 → 右段弹（150 帧 @60fps = 2.5s，弹簧早已收敛）
        low = await pg.evaluate(PROBE, [[[1, 8, 200]], 0, 150])
        high = await pg.evaluate(PROBE, [[[85, 853, 200]], 0, 150])
        print("    只给低频：三段顶边 y = %s" % ["%.0f" % t if t is not None else "平" for t in low["top"]])
        print("    只给高频：三段顶边 y = %s" % ["%.0f" % t if t is not None else "平" for t in high["top"]])
        results.append(ok("只给低频时左段弹起、右段不动",
                          low["top"][0] is not None and low["top"][0] < 200
                          and (low["top"][2] is None or low["top"][2] > low["top"][0] + 40),
                          "左 %s / 右 %s" % (low["top"][0], low["top"][2])))
        results.append(ok("只给高频时右段弹起、左段不动",
                          high["top"][2] is not None and high["top"][2] < 200
                          and (high["top"][0] is None or high["top"][0] > high["top"][2] + 40),
                          "左 %s / 右 %s" % (high["top"][0], high["top"][2])))

        # 5 鼓点：整屏抬亮 + 曲线上跳（同一份频谱，只改 pulse）
        spec = [[1, 8, 190], [85, 853, 120]]
        p0 = await pg.evaluate(PROBE, [spec, 0.0, 150])
        p1 = await pg.evaluate(PROBE, [spec, 1.0, 150])
        p0b = await pg.evaluate(PROBE, [spec, 0.0, 150])
        results.append(ok("鼓点峰值把整屏抬亮", p1["lum"] > p0["lum"] + 1.0,
                          "平均亮度 %.2f → %.2f" % (p0["lum"], p1["lum"])))
        results.append(ok("鼓点峰值让曲线上跳",
                          p1["top"][0] is not None and p0["top"][0] is not None
                          and p1["top"][0] < p0["top"][0],
                          "左段顶边 y %.1f → %.1f" % (p0["top"][0] or -1, p1["top"][0] or -1)))
        results.append(ok("脉冲撤掉后画面完全复原（不是单向累积）",
                          abs(p0b["lum"] - p0["lum"]) < 0.05 and p0b["top"] == p0["top"],
                          "亮度 %.2f / %.2f" % (p0["lum"], p0b["lum"])))

        # 6 真曲子：画面在动 + 三段各自独立响应
        await pg.evaluate("document.querySelector('#btnPlay').onclick()")
        await pg.wait_for_function("au.currentTime > 6", timeout=30000)
        await pg.wait_for_timeout(1200)
        a = await pg.screenshot(clip={"x": 200, "y": 150, "width": 900, "height": 500})
        samples = []
        for _ in range(24):
            samples.append((await pg.evaluate(READ))["top"])
            await pg.wait_for_timeout(90)
        b = await pg.screenshot(clip={"x": 200, "y": 150, "width": 900, "height": 500})
        results.append(ok("播放时画面在动", a != b, "两张截图 %d / %d 字节" % (len(a), len(b))))

        def spread(i):
            v = [s[i] for s in samples if s[i] is not None]
            return (max(v) - min(v)) if len(v) >= 3 else 0.0
        sp = [spread(0), spread(1), spread(2)]
        results.append(ok("低/中/高三段都在随音乐起伏", min(sp) > 6,
                          "三段顶边 y 摆幅 %.0f / %.0f / %.0f px" % tuple(sp)))
        asym = max(abs((s[0] or 300) - (s[2] or 300)) for s in samples)
        results.append(ok("低频段与高频段不是绑死一起动", asym > 15,
                          "左右段高差最大 %.0f px" % asym))

        await pg.screenshot(path=os.path.join(SHOTS, "viz_v2_playing.png"))
        await pg.evaluate("document.querySelector('#btnLib').onclick()")
        await pg.wait_for_timeout(700)
        await pg.screenshot(path=os.path.join(SHOTS, "viz_v2_toggle_a.png"))
        await pg.evaluate("document.querySelector('#btnLib').onclick()")
        await pg.wait_for_timeout(700)
        await pg.screenshot(path=os.path.join(SHOTS, "viz_v2_toggle_b.png"))
        await br.close()

    # 测试自己反复 getImageData 读缓冲，Chrome 会提示 willReadFrequently —— 是测试造成的，不是页面问题
    real = [e for e in errors if "favicon" not in e.lower() and "willReadFrequently" not in e]
    results.append(ok("控制台无报错", not real, "; ".join(real[:3])))

    bad = [r for r in results if not r]
    json.dump({"pass": len(results) - len(bad), "fail": len(bad),
               "info": st["info"], "low": low["top"], "high": high["top"]},
              open(os.path.join(SHOTS, "viz_report.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("\n%d 项检查，失败 %d 项" % (len(results), len(bad)))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    asyncio.run(main())
