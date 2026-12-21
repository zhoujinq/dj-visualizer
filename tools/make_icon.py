# -*- coding: utf-8 -*-
"""生成桌面快捷方式用的图标 dj.ico（与站点 logo 同一套设计：深紫底 + 像素风白紫频谱柱）。

用法：python tools/make_icon.py <输出.ico 路径>
"""
import sys

from PIL import Image, ImageDraw

OUT = sys.argv[1] if len(sys.argv) > 1 else "dj.ico"
S = 1024  # 先画大图，再缩到各尺寸

BG = (21, 12, 44, 255)            # #150c2c
D3 = (79, 51, 196, 255)           # #4f33c4
D4 = (138, 99, 255, 255)          # #8a63ff
L1 = (201, 182, 255, 255)         # #c9b6ff
WH = (246, 241, 255, 255)         # #f6f1ff

# 与 index.html / favicon 里那条 64x64 的 logo 完全一致：(x, 顶y, 高, 颜色)
BARS = [(5, 36, 18, D4), (13, 24, 30, L1), (21, 10, 44, WH), (29, 28, 26, L1),
        (37, 18, 36, WH), (45, 34, 20, D4), (53, 44, 10, D4)]


def draw(size):
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    r = int(size * 0.22)                      # 圆角
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=r, fill=BG)
    k = size / 64.0
    for x, y, h, col in BARS:
        d.rectangle([round(x * k), round(y * k), round((x + 6) * k) - 1,
                     round((y + h) * k) - 1], fill=col)
    d.rectangle([round(5 * k), round(57 * k), round(59 * k) - 1,
                 round(60 * k) - 1], fill=D3)
    return im


base = draw(S)
sizes = [256, 128, 64, 48, 32, 16]
base.resize((256, 256), Image.LANCZOS).save(
    OUT, format="ICO", sizes=[(s, s) for s in sizes])
print("已生成", OUT, "尺寸", sizes)
