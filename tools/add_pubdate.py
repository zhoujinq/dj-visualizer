# -*- coding: utf-8 -*-
"""把 B 站投稿时间（pubdate，unix 秒）注进曲库数据。

数据早就在 cache/meta.json 里（tools/fetch_meta.py 抓的），只是没往曲库文件里写，
所以列表里一直显示不出来。本脚本做两件事，都幂等（重复跑不会改坏任何东西）：

  1 dist/library.json   —— 每首补 pubdate
  2 static/library.js   —— 每首补 pubdate（只补字段，不重排、不动分片、不动 bases）

为什么不能顺手重跑 tools/build_library.py：它会用 dist 里的 120 秒分片覆盖
static/library.js 里的 480 秒分片（线上版），线上音频就废了。所以这里只做定点注入。

用法：python tools/add_pubdate.py
"""
import json
import os

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
META = os.path.join(BASE, "cache", "meta.json")
DIST = os.path.join(BASE, "dist", "library.json")
STATIC = os.path.join(BASE, "static", "library.js")


def load_meta():
    """{bvid: pubdate}，抓不到的记 0（前端不显示）。"""
    raw = json.load(open(META, encoding="utf-8"))
    return {k: int(v.get("pubdate") or 0) for k, v in raw.items()}


def patch_dist(meta):
    vids = json.load(open(DIST, encoding="utf-8"))
    changed = 0
    for v in vids:
        p = meta.get(v["bvid"], 0)
        if p and v.get("pubdate") != p:
            v["pubdate"] = p
            changed += 1
    if changed:
        with open(DIST, "w", encoding="utf-8") as f:
            json.dump(vids, f, ensure_ascii=False, indent=1)
    return len(vids), changed


def patch_static(meta):
    txt = open(STATIC, encoding="utf-8").read()
    i, j = txt.index("{"), txt.rindex("}")
    head, tail = txt[:i], txt[j + 1:]          # 原样保留头尾（注释 + window.LIBRARY = / ;）
    blob = json.loads(txt[i:j + 1])
    changed = 0
    for v in blob["videos"]:
        p = meta.get(v["bvid"], 0)
        if p and v.get("pubdate") != p:
            v["pubdate"] = p
            changed += 1
    if changed:
        with open(STATIC, "w", encoding="utf-8") as f:
            f.write(head)
            json.dump(blob, f, ensure_ascii=False, indent=1)
            f.write(tail)
    return len(blob["videos"]), changed


def main():
    meta = load_meta()
    got = sum(1 for v in meta.values() if v > 0)
    print("cache/meta.json：%d 首，其中 %d 首有投稿时间" % (len(meta), got))
    n, c = patch_dist(meta)
    print("dist/library.json：%d 首，补了 %d 首" % (n, c))
    n, c = patch_static(meta)
    print("static/library.js：%d 首，补了 %d 首" % (n, c))
    # 线上版必须还是 480 秒分片 —— 每次都核一遍，别让后面的改动悄悄把它换成 120 秒
    txt = open(STATIC, encoding="utf-8").read()
    blob = json.loads(txt[txt.index("{"):txt.rindex("}") + 1])
    durs = sorted({round(p["dur"]) for v in blob["videos"] for p in v["parts"]})
    print("static/library.js 分片时长集合：%s（必须含 480，不能是 120）" % durs)
    if 480 not in durs:
        raise SystemExit("!! 线上分片被改成了非 480 秒，检查一下")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
