# -*- coding: utf-8 -*-
"""一次性改造 static/index.html 的可视化主循环（v1.0 主题重构）。

做三件事：
  1. 删掉 v0.3 遗留的 drawSerene / drawRave / drawParticles（主题已收敛为 DJ/lofi/古典）
  2. frame() 改成按主题分层：DJ 走 WebGL，lofi / 古典 不接音频
  3. idleData() 去掉 useGL 判断（2D 回退也要假数据）
脚本幂等：找不到锚点就报错退出，不会改坏文件。
"""
import io
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(BASE, "static", "index.html")

NEW_FRAME = '''let lastT = 0;
function frame(t) {
  requestAnimationFrame(frame);
  const th = THEMES[S.theme];
  const d = S.ready && !au.paused ? analyse(t) : idleData(t);
  lastT = t;
  if (th.kind !== "gl") return;          // lofi / 古典 是纯背景，不吃音频数据
  if (useGL) {
    VIZ.draw({ freq: A.freq, bass: d.bass, mid: d.mid, high: d.high, level: d.level,
      pulse: d.pulse, sens: S.params.sens, power: S.params.power,
      cx: centerOffset() / H });
  } else {
    draw2D(d, t);
  }
}

/* 待机：没播音乐时画面也要缓慢呼吸，不能死掉 */
function idleData(t) {
  const v = 0.5 + 0.5 * Math.sin(t * 0.0012);
  A.pulse *= 0.9;
  for (let i = 0; i < 256; i++) {
    A.freq[i] = 14 + 46 * (0.5 + 0.5 * Math.sin(t * 0.0011 + i * 0.07)) * (1 - i / 256);
  }
  return { bass: 0.06 + v * 0.05, mid: 0.05, high: 0.03, level: 0.05 + v * 0.04,
           pulse: A.pulse, beat: false };
}
'''


def main():
    src = io.open(PATH, encoding="utf-8").read()

    a = src.find("function drawSerene(d, t) {")
    b = src.find("let lastT = 0;")
    if a < 0 or b < 0 or b < a:
        raise SystemExit("锚点缺失：drawSerene=%d lastT=%d（可能已经改过）" % (a, b))
    src = src[:a] + src[b:]

    a = src.find("let lastT = 0;")
    c = src.find("/* ============================================================\n * 5. 曲库")
    if a < 0 or c < 0:
        raise SystemExit("锚点缺失：lastT=%d 曲库节=%d" % (a, c))
    src = src[:a] + NEW_FRAME + "\n" + src[c:]

    for bad in ("drawSerene", "drawRave", "drawParticles", "THEMES.cyber", "THEMES.rave",
                "THEMES.serene", "particles", "dust"):
        if bad in src:
            print("  ! 仍残留标识符：%s" % bad)

    io.open(PATH, "w", encoding="utf-8").write(src)
    print("index.html 主循环改造完成（%.0f KB）" % (len(src.encode("utf-8")) / 1024))
    return 0


if __name__ == "__main__":
    sys.exit(main())
