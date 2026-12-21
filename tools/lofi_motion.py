# -*- coding: utf-8 -*-
"""量 lofi 循环片里各区域的运动量，用来定裁切边界。

为什么需要：用户要「截掉右边两对跳舞的，留下左下角长椅上的男生和远处餐桌的客人」。
肉眼估边界容易切到人或者留下半个人。运动量图能给出客观的 x 分界：
哪一段是「餐桌客人轻微浮动」，哪一段开始是「跳舞的大幅动作」。

输出：按 32 列分桶的运动量（每列 40px @1280 宽），以及按行的分布。
用法：python tools/lofi_motion.py [视频路径]
"""
import os
import subprocess
import sys

import numpy as np

SRC = sys.argv[1] if len(sys.argv) > 1 else \
    r"D:\私人资料\豆包工作的Agent文件夹\12-21周一 DJ听歌\media\lofi_loop.mp4"
W, H = 640, 360          # 分析用半分辨率，够用
COLS, ROWS = 32, 18      # 每桶 20px @640 宽 = 40px @1280 宽


def decode():
    cmd = ["ffmpeg", "-v", "error", "-i", SRC, "-vf", "scale=%d:%d" % (W, H),
           "-pix_fmt", "gray", "-f", "rawvideo", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.uint8).reshape(-1, H, W).astype(np.float32)


fr = decode()
print("帧数 %d  尺寸 %dx%d（原片 1280x720）" % (len(fr), W, H))

# 逐像素时间标准差：静止处接近 0，动得越多越大
std = fr.std(axis=0)
bh, bw = H // ROWS, W // COLS
grid = std[:ROWS * bh, :COLS * bw].reshape(ROWS, bh, COLS, bw).mean(axis=(1, 3))

print("\n按列的运动量（每列 = 原片 40px 宽，x 范围写在下面）：")
print("  列  x范围(原片)   运动量   条形")
colsum = grid.mean(axis=0)
for c in range(COLS):
    x0, x1 = c * 40, (c + 1) * 40
    v = colsum[c]
    bar = "#" * int(min(40, v * 6))
    print("  %2d  %4d-%4d   %6.2f   %s" % (c, x0, x1, v, bar))

print("\n按行的运动量（每行 = 原片 40px 高）：")
rowsum = grid.mean(axis=1)
for r in range(ROWS):
    y0, y1 = r * 40, (r + 1) * 40
    v = rowsum[r]
    print("  %2d  %4d-%4d   %6.2f   %s" % (r, y0, y1, v, "#" * int(min(40, v * 6))))

print("\n运动量最大的 12 个桶（row,col → 原片坐标中心）：")
flat = np.argsort(grid.ravel())[::-1][:12]
for i in flat:
    r, c = divmod(int(i), COLS)
    print("  y=%4d x=%4d  运动量 %.2f" % ((r + .5) * 40, (c + .5) * 40, grid[r, c]))

np.save(os.path.join(os.path.dirname(os.path.abspath(__file__)), "lofi_motion.npy"), grid)
