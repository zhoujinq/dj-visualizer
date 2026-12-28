# -*- coding: utf-8 -*-
"""B 站音频客户端：wbi 签名、UP 主投稿列表、playurl 直链、ffmpeg 抽音轨 + 本地缓存。

设计取舍（MVP）：
- 匿名请求只拿到 mp4 直链（durl），没有 DASH 纯音频，所以走「下载 mp4 → ffmpeg 抽音轨」。
- 可选登录态：设置环境变量 BILI_SESSDATA（或在 config.json 写 sessdata）可拿到更高码率。
  本文件不内置任何凭据。
"""
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.parse

import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
BASE = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(BASE, "cache")
CONFIG_PATH = os.path.join(BASE, "config.json")

MIXIN_KEY_ENC_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
    33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40,
    61, 26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11,
    36, 20, 34, 44, 52,
]

MAX_DOWNLOAD_MB = 600          # 单个 mp4 超过这个体积就放弃，避免误下 4K 巨无霸
BVID_RE = re.compile(r"^BV[0-9A-Za-z]{10}$")

_lock_global = threading.Lock()
_locks = {}                    # bvid -> threading.Lock
_state = {}                    # bvid -> {"state":..., "pct":..., "msg":...}
_wbi_cache = {"key": None, "exp": 0}
_session = None


# ---------------------------------------------------------------- 工具函数

def mixin_key(img_url, sub_url):
    img_key = img_url.rsplit("/", 1)[-1].split(".")[0]
    sub_key = sub_url.rsplit("/", 1)[-1].split(".")[0]
    raw = img_key + sub_key
    return "".join(raw[i] for i in MIXIN_KEY_ENC_TAB)[:32]


def wbi_sign(params, key, wts=None):
    p = dict(params)
    p["wts"] = int(time.time()) if wts is None else int(wts)
    p = {k: str(p[k]) for k in sorted(p)}
    q = urllib.parse.urlencode(p)
    p["w_rid"] = hashlib.md5((q + key).encode("utf-8")).hexdigest()
    return p


def parse_channel(title):
    """【频道名】xxx → 频道名；没有方括号 → 其他。"""
    if not title:
        return "其他"
    m = re.search(r"[【\[]([^】\]]{1,24})[】\]]", title)
    if not m:
        return "其他"
    name = m.group(1).strip()
    return name or "其他"


def parse_length(v):
    """B 站 length 字段可能是 '63:05' / '1:02:03' / 数字秒。"""
    if v is None:
        return 0
    if isinstance(v, (int, float)):
        return int(v)
    parts = [p for p in str(v).split(":") if p.strip() != ""]
    try:
        nums = [int(p) for p in parts]
    except ValueError:
        return 0
    sec = 0
    for n in nums:
        sec = sec * 60 + n
    return sec


def normalize_vlist(vlist):
    out = []
    for a in vlist or []:
        bvid = a.get("bvid")
        if not bvid or not BVID_RE.match(bvid):
            continue
        pic = a.get("pic") or ""
        if pic.startswith("//"):
            pic = "https:" + pic
        out.append({
            "bvid": bvid,
            "title": a.get("title") or bvid,
            "channel": parse_channel(a.get("title")),
            "seconds": parse_length(a.get("length")),
            "play": a.get("play") or 0,
            "pic": pic,
            "created": a.get("created") or 0,
        })
    return out


def clean_title(t):
    """搜索接口返回的标题带 <em class="keyword"> 高亮标签和 HTML 实体，去掉。"""
    return html.unescape(re.sub(r"<[^>]+>", "", t or "")).strip()


def normalize_search(result):
    out = []
    for a in result or []:
        bvid = a.get("bvid")
        if not bvid or not BVID_RE.match(bvid):
            continue
        pic = a.get("pic") or ""
        if pic.startswith("//"):
            pic = "https:" + pic
        title = clean_title(a.get("title"))
        out.append({
            "bvid": bvid,
            "title": title,
            "channel": parse_channel(title),
            "seconds": parse_length(a.get("duration")),
            "play": a.get("play") or 0,
            "pic": pic,
            "created": a.get("pubdate") or a.get("senddate") or 0,
            "mid": a.get("mid"),
        })
    return out


def group_channels(videos):
    counts = {}
    for v in videos:
        ch = v.get("channel")
        # 手动改坏的缓存里 channel 可能是列表/对象，不能拿来当分组键
        if not isinstance(ch, str) or not ch:
            ch = "其他"
        counts[ch] = counts.get(ch, 0) + 1
    items = [{"name": k, "count": c} for k, c in counts.items()]
    items.sort(key=lambda x: (-x["count"], x["name"]))
    return items


def cache_path(bvid):
    if not BVID_RE.match(str(bvid)):
        raise ValueError("非法 bvid: %r" % (bvid,))
    return os.path.join(CACHE_DIR, "%s.m4a" % bvid)


def ffmpeg_bin():
    return os.environ.get("FFMPEG") or shutil.which("ffmpeg")


def build_ffmpeg_cmd(src, out, remote=True):
    cmd = [ffmpeg_bin() or "ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    if remote:
        cmd += ["-headers", "Referer: https://www.bilibili.com/\r\nUser-Agent: %s\r\n" % UA]
    # 输出名带 .part 后缀时 ffmpeg 无法推断容器，必须显式 -f mp4
    cmd += ["-i", src, "-vn", "-c:a", "copy", "-f", "mp4", "-movflags", "+faststart", out]
    return cmd


def _load_config():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _sessdata():
    return os.environ.get("BILI_SESSDATA") or (_load_config().get("sessdata") or "")


def get_state(bvid):
    p = cache_path(bvid)
    st = dict(_state.get(bvid) or {"state": "none", "pct": 0, "msg": ""})
    if st["state"] == "ready" and not os.path.exists(p):
        st = {"state": "none", "pct": 0, "msg": "缓存已被清理"}
    if os.path.exists(p) and st["state"] in ("none", "ready"):
        st["state"] = "ready"
        st["pct"] = 100
        st["size"] = os.path.getsize(p)
    return st


def _set_state(bvid, **kw):
    with _lock_global:
        cur = _state.setdefault(bvid, {"state": "none", "pct": 0, "msg": ""})
        cur.update(kw)


# ---------------------------------------------------------------- HTTP 会话

def session():
    global _session
    if _session is not None:
        return _session
    s = requests.Session()
    s.headers.update({
        "User-Agent": UA,
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Referer": "https://www.bilibili.com/",
        "Origin": "https://www.bilibili.com",
    })
    try:
        s.get("https://www.bilibili.com", timeout=15)
        d = s.get("https://api.bilibili.com/x/frontend/finger/spi", timeout=15).json().get("data") or {}
        for k, c in (("b_3", "buvid3"), ("b_4", "buvid4")):
            if d.get(k):
                s.cookies.set(c, d[k], domain=".bilibili.com")
    except Exception:
        pass
    sd = _sessdata()
    if sd:
        s.cookies.set("SESSDATA", sd, domain=".bilibili.com")
    _session = s
    return s


def reset_session():
    """丢弃现有会话（连同 buvid），下次调用重新预热。用于绕开频率风控。"""
    global _session
    with _lock_global:
        _session = None
    _wbi_cache.update(key=None, exp=0)


def _wbi_key():
    if _wbi_cache["key"] and _wbi_cache["exp"] > time.time():
        return _wbi_cache["key"]
    j = session().get("https://api.bilibili.com/x/web-interface/nav", timeout=15).json()
    wbi = (j.get("data") or {}).get("wbi_img") or {}
    img, sub = wbi.get("img_url", ""), wbi.get("sub_url", "")
    if not img or not sub:
        raise RuntimeError("拿不到 wbi 密钥：%s" % j.get("message"))
    key = mixin_key(img, sub)
    _wbi_cache.update(key=key, exp=time.time() + 3600)
    return key


# ---------------------------------------------------------------- 业务接口

LIST_CACHE = os.path.join(CACHE_DIR, "videos.json")
_PAGE_DELAY = 3.0     # 空间/搜索接口有频率风控，分页必须放慢
_MAX_RETRY = 1        # 空间接口一旦被风控就直接降级到搜索通道，不硬撞


def _space_page(mid, pn, ps):
    """请求一页投稿；被风控时重建会话重试。"""
    last = None
    for attempt in range(_MAX_RETRY):
        key = _wbi_key()
        params = wbi_sign({"mid": str(mid), "ps": ps, "pn": pn, "order": "pubdate",
                           "platform": "web", "web_location": "1550101"}, key)
        j = session().get(
            "https://api.bilibili.com/x/space/wbi/arc/search", params=params, timeout=20,
            headers={"Referer": "https://space.bilibili.com/%s/video" % mid,
                     "Origin": "https://space.bilibili.com"}).json()
        if j.get("code") == 0:
            return ((j.get("data") or {}).get("list") or {}).get("vlist") or []
        last = j.get("message")
        reset_session()          # 换一个 buvid 再试
        time.sleep(_PAGE_DELAY * (attempt + 2))
    raise RuntimeError("投稿列表失败：%s" % last)


def search_page(keyword, page=1, order="pubdate"):
    """搜索接口：匿名可用，字段含 bvid/mid/duration/play/pic。"""
    key = _wbi_key()
    params = wbi_sign({"search_type": "video", "keyword": keyword, "page": page,
                       "order": order, "platform": "pc", "web_location": "1430654"}, key)
    j = session().get("https://api.bilibili.com/x/web-interface/wbi/search/type",
                      params=params, timeout=20,
                      headers={"Referer": "https://search.bilibili.com/",
                               "Origin": "https://search.bilibili.com"}).json()
    if j.get("code") != 0:
        raise RuntimeError("搜索失败：%s" % j.get("message"))
    return (j.get("data") or {}).get("result") or []


def list_videos_by_search(mid, keywords, max_pages=10, delay=None):
    """按 UP 主名 / 频道名搜索并过滤出该 UP 的投稿（空间接口被风控时的降级通道）。

    搜索结果里该 UP 的视频并不连续分布，所以空页只计数、不立刻中断。
    """
    if isinstance(keywords, str):
        keywords = [keywords]
    delay = _PAGE_DELAY if delay is None else delay
    out, seen = [], set()
    for kw in keywords:
        miss = 0
        for pn in range(1, max_pages + 1):
            res = None
            for attempt in range(2):                 # 单关键词被风控时隔一会儿再试一次
                try:
                    res = search_page(kw, pn)
                    break
                except Exception:
                    if attempt == 0:
                        time.sleep(delay * 3)
                    else:
                        res = []
            if not res:
                break
            hit = 0
            for v in normalize_search(res):
                if str(v.get("mid")) != str(mid):
                    continue
                hit += 1
                v.pop("mid", None)
                if v["bvid"] not in seen:
                    seen.add(v["bvid"])
                    out.append(v)
            miss = 0 if hit else miss + 1
            if miss >= 2:
                break
            time.sleep(delay)
        time.sleep(delay)
    return out


def list_videos(mid, name="", max_pages=6, ps=50, extra_keywords=()):
    """拉取 UP 主投稿。优先空间接口（完整），被风控时降级到搜索通道。"""
    try:
        out, seen = [], set()
        for pn in range(1, max_pages + 1):
            vlist = _space_page(mid, pn, ps)
            if not vlist:
                break
            for v in normalize_vlist(vlist):
                if v["bvid"] not in seen:
                    seen.add(v["bvid"])
                    out.append(v)
            if len(vlist) < ps:
                break
            time.sleep(_PAGE_DELAY)
        if out:
            return out, "space"
    except Exception:
        pass
    if not name:
        raise RuntimeError("空间接口被风控，且未提供 UP 主名用于搜索降级")
    kws = [name] + [k for k in (extra_keywords or []) if k and k != name]
    return list_videos_by_search(mid, kws), "search"


def _read_list_cache():
    """读投稿列表缓存。文件损坏或顶层不是对象时当作没有缓存，重新拉取。"""
    try:
        with open(LIST_CACHE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _cached_videos(blob):
    """缓存里的 videos 只保留带合法 bvid 的对象，坏条目直接丢掉。"""
    vids = blob.get("videos")
    if not isinstance(vids, list):
        return []
    return [v for v in vids
            if isinstance(v, dict) and isinstance(v.get("bvid"), str) and BVID_RE.match(v["bvid"])]


def _cache_ts(blob):
    try:
        ts = float(blob.get("ts") or 0)
    except (TypeError, ValueError):
        return 0.0
    return ts if ts == ts and ts not in (float("inf"), float("-inf")) else 0.0


def _created_key(v):
    try:
        return -float(v.get("created") or 0)
    except (TypeError, ValueError):
        return 0.0


def list_videos_cached(mid, name="", max_age=12 * 3600, force=False, extra_keywords=()):
    """优先读本地列表缓存；过期或 force 时重新拉取并落盘。返回 (videos, ts, source)。

    刷新是「合并」而不是「替换」：B 站接口随时可能风控只回一部分，
    已经拿到的视频不能因为一次失败的刷新而丢掉。
    """
    blob = _read_list_cache()
    cached = _cached_videos(blob)
    ts = _cache_ts(blob)
    raw = blob.get("videos")
    usable = isinstance(raw, list) and (cached or not raw)
    if not force and usable and blob.get("mid") == str(mid) and \
            time.time() - ts < max_age:
        return cached, blob.get("ts") or 0, blob.get("source", "cache")

    old = cached if blob.get("mid") == str(mid) else []
    try:
        vids, source = list_videos(mid, name, extra_keywords=extra_keywords)
    except Exception:
        if old:
            return old, blob.get("ts", 0), blob.get("source", "cache")
        raise
    seen = {v["bvid"] for v in vids}
    merged = vids + [v for v in old if v["bvid"] not in seen]
    merged.sort(key=_created_key)
    os.makedirs(CACHE_DIR, exist_ok=True)
    tmp = LIST_CACHE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"mid": str(mid), "ts": time.time(), "source": source, "videos": merged},
                  f, ensure_ascii=False)
    os.replace(tmp, LIST_CACHE)
    return merged, time.time(), source


def video_info(bvid):
    j = session().get("https://api.bilibili.com/x/web-interface/view",
                      params={"bvid": bvid}, timeout=20).json()
    if j.get("code") != 0:
        raise RuntimeError("视频信息失败：%s" % j.get("message"))
    d = j.get("data") or {}
    return {"bvid": bvid, "cid": d.get("cid"), "title": d.get("title"),
            "duration": d.get("duration") or 0}


def _durl_url(bvid, cid):
    key = _wbi_key()
    params = wbi_sign({"bvid": bvid, "cid": cid, "fnval": 16, "fourk": 1, "qn": 80,
                       "fnver": 0, "platform": "pc", "gaia_source": "pre-load",
                       "web_location": "1550101"}, key)
    j = session().get("https://api.bilibili.com/x/player/playurl",
                      params=params, timeout=20).json()
    if j.get("code") != 0:
        raise RuntimeError("播放地址失败：%s" % j.get("message"))
    d = j.get("data") or {}
    durl = d.get("durl") or []
    auds = ((d.get("dash") or {}).get("audio")) or []
    if auds:  # 有登录态时优先用纯音频 DASH
        best = sorted(auds, key=lambda a: -(a.get("bandwidth") or 0))[0]
        return best.get("baseUrl"), "dash", (best.get("bandwidth") or 0) // 1000
    if not durl:
        raise RuntimeError("没有可用播放地址（可能需要大会员或该视频不可匿名播放）")
    best = sorted(durl, key=lambda a: -(a.get("size") or 0))[0]
    return best.get("url"), "mp4", None


def _lock_for(bvid):
    with _lock_global:
        return _locks.setdefault(bvid, threading.Lock())


def ensure_audio(bvid, progress=True):
    """确保本地有该视频的 m4a 音轨，返回文件路径。并发安全，重复调用直接命中缓存。"""
    path = cache_path(bvid)
    if os.path.exists(path) and os.path.getsize(path) > 1024:
        _set_state(bvid, state="ready", pct=100, msg="缓存命中")
        return path
    with _lock_for(bvid):
        if os.path.exists(path) and os.path.getsize(path) > 1024:
            _set_state(bvid, state="ready", pct=100, msg="缓存命中")
            return path
        ff = ffmpeg_bin()
        if not ff:
            _set_state(bvid, state="error", msg="未找到 ffmpeg")
            raise RuntimeError("未找到 ffmpeg，请安装或设置 FFMPEG 环境变量")
        tmp_in = tmp_out = None
        try:
            _set_state(bvid, state="downloading", pct=1, msg="解析视频信息")
            info = video_info(bvid)
            url, kind, kbps = _durl_url(bvid, info["cid"])
            os.makedirs(CACHE_DIR, exist_ok=True)
            tmp_in = os.path.join(CACHE_DIR, "%s.%s" % (bvid, "m4s" if kind == "dash" else "mp4"))
            tmp_out = path + ".part"
            _download(url, tmp_in, bvid, progress)
            _set_state(bvid, state="downloading", pct=93, msg="抽取音轨")
            src = tmp_in
            if kind == "dash":
                cmd = [ff, "-hide_banner", "-loglevel", "error", "-y", "-i", src,
                       "-vn", "-c:a", "copy", "-f", "mp4", "-movflags", "+faststart", tmp_out]
            else:
                cmd = build_ffmpeg_cmd(src, tmp_out, remote=False)
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
            if p.returncode != 0 or not os.path.exists(tmp_out):
                raise RuntimeError("ffmpeg 失败：%s" % (p.stderr or "")[:200])
            os.replace(tmp_out, path)
            try:
                os.remove(tmp_in)
            except OSError:
                pass
            _set_state(bvid, state="ready", pct=100,
                       msg="就绪" + ("（%d kbps）" % kbps if kbps else ""))
            return path
        except Exception as e:
            _set_state(bvid, state="error", msg=str(e)[:200])
            raise
        finally:
            # 失败时清掉半截的下载文件和 .part，免得几百 MB 的残片一直占着磁盘
            for tmp in (tmp_in, tmp_out):
                if tmp and os.path.exists(tmp):
                    try:
                        os.remove(tmp)
                    except OSError:
                        pass


def _download(url, dst, bvid, progress=True):
    headers = {"Referer": "https://www.bilibili.com/", "User-Agent": UA}
    with session().get(url, headers=headers, stream=True, timeout=30) as r:
        r.raise_for_status()
        try:
            total = int(r.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            total = 0          # 长度头不合法时当作没给，靠下面边下边数兜底
        if total < 0:
            total = 0
        if total > MAX_DOWNLOAD_MB * 1048576:
            raise RuntimeError("源文件过大（%.0f MB），已跳过" % (total / 1048576))
        got = 0
        limit = MAX_DOWNLOAD_MB * 1048576
        with open(dst, "wb") as f:
            for chunk in r.iter_content(chunk_size=262144):
                if not chunk:
                    continue
                f.write(chunk)
                got += len(chunk)
                # 服务器不给 Content-Length（分块传输）时，也要边下边数，超限就停
                if got > limit:
                    raise RuntimeError("源文件过大（超过 %d MB），已跳过" % MAX_DOWNLOAD_MB)
                if progress and total:
                    _set_state(bvid, state="downloading",
                               pct=max(1, min(92, int(got * 92 / total))),
                               msg="下载 %.1f / %.1f MB" % (got / 1048576, total / 1048576))
    if got < 1024:
        raise RuntimeError("下载内容为空")
