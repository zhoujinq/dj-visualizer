# -*- coding: utf-8 -*-
"""把 lofi 循环片裁掉右侧高运动区，只留安静区。

为什么：原片 1280x720 里，x<640 是安静区（长椅男生 + 远处餐桌客人，逐列运动量 0.4-2.7），
x>660 全是高运动内容（手风琴手 13-17、两对舞者 16-21）。裁到 640x720（比例 0.89）后，
页面用 object-fit:contain 等比例缩小居中，左右留纯黑边。裁切不碰时间轴，
所以原片找好的循环接缝（90 帧 / 7.5s）原样保留。

原片 dist/media/lofi_loop.mp4 保持不动，裁切结果写到 dist/media/lofi_calm.mp4。
想换裁切宽度（比如 834：只裁两对舞者、保留手风琴手和铁塔）改下面的 WIDTH 重跑即可。

用法：python tools/crop_lofi.py [宽度，默认 640]
"""
import json
import os
import subprocess
import sys

import numpy as np

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(BASE, "dist", "media", "lofi_loop.mp4")
OUT = os.path.join(BASE, "dist", "media", "lofi_calm.mp4")
SRC_W, SRC_H, FPS = 1280, 720, 12
WIDTH = int(sys.argv[1]) if len(sys.argv) > 1 else 640
# 安静区右边界：x>=664 起运动量 >5（手风琴手），所以 640 是安全的切点
MOTION_MAX = 4.0          # 裁切结果里任何一列的运动量都不许超过这个值


def probe(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height,r_frame_rate,nb_frames,pix_fmt,codec_name",
         "-of", "json", path], capture_output=True, text=True, check=True).stdout
    return json.loads(out)["streams"][0]


def column_motion(path, w, h):
    """逐列运动量：每个像素在时间上的标准差，按 8px 一列取平均（只统计人物所在的 y 带）。"""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "rawvideo",
                          "-pix_fmt", "gray", "-"], capture_output=True).stdout
    n = len(raw) // (w * h)
    a = np.frombuffer(raw[:n * w * h], dtype=np.uint8).reshape(n, h, w).astype(np.float32)
    sd = a.std(axis=0)[150:570, :]
    cols = [float(sd[:, x:x + 8].mean()) for x in range(0, w, 8)]
    return n, cols


def main():
    if WIDTH % 2 or not 0 < WIDTH < SRC_W:
        print("宽度必须是 0-%d 之间的偶数（h264 要求）: %d" % (SRC_W, WIDTH))
        return 1

    cmd = ["ffmpeg", "-v", "error", "-y", "-i", SRC,
           "-vf", "crop=%d:%d:0:0" % (WIDTH, SRC_H),
           "-an", "-c:v", "libx264", "-crf", "17", "-preset", "slow",
           "-pix_fmt", "yuv420p", "-r", str(FPS), "-movflags", "+faststart", OUT]
    subprocess.run(cmd, check=True)

    info = probe(OUT)
    n, cols = column_motion(OUT, WIDTH, SRC_H)
    worst = max(cols)
    print("裁切结果 %s" % os.path.relpath(OUT, BASE))
    print("  %sx%s %s %s  %d 帧  %.2f MB" % (
        info["width"], info["height"], info["codec_name"], info["pix_fmt"], n,
        os.path.getsize(OUT) / 1048576))
    print("  最大列运动量 %.2f（门限 %.1f）" % (worst, MOTION_MAX))

    ok = True
    if (int(info["width"]), int(info["height"])) != (WIDTH, SRC_H):
        print("  ✗ 尺寸不对"); ok = False
    if n != 90:
        print("  ✗ 帧数 %d != 90，循环接缝会被破坏" % n); ok = False
    if worst > MOTION_MAX:
        print("  ✗ 还留有高运动内容（舞者/手风琴手）"); ok = False
    if not ok:
        return 1
    print("  ✓ 尺寸 / 帧数 / 运动量全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
