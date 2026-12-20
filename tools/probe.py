# -*- coding: utf-8 -*-
"""探测一批 BV 的标题 / 时长 / 可下载体积（不改任何文件，用于加歌前评估）。

用法：python tools/probe.py BV1... BV2... ...
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bili  # noqa: E402


def main():
    bvids = [a for a in sys.argv[1:] if bili.BVID_RE.match(a)]
    print("%-14s %8s %10s  %s" % ("bvid", "时长", "源体积", "标题"))
    for b in bvids:
        try:
            info = bili.video_info(b)
            url, kind, kbps = bili._durl_url(b, info["cid"])
            size = 0
            try:
                r = bili.session().get(url, headers={"Referer": "https://www.bilibili.com/",
                                                     "User-Agent": bili.UA},
                                       stream=True, timeout=20)
                size = int(r.headers.get("Content-Length") or 0)
                r.close()
            except Exception:
                pass
            print("%-14s %7.0f分 %9.0fMB  %s  [%s%s]" % (
                b, (info["duration"] or 0) / 60, size / 1048576, info["title"], kind,
                " %dkbps" % kbps if kbps else ""))
        except Exception as e:
            print("%-14s 失败：%s" % (b, str(e)[:100]))


if __name__ == "__main__":
    main()
