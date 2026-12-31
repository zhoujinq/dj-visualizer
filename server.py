# -*- coding: utf-8 -*-
"""DJ 可视化播放器本地服务。

启动：python server.py  →  http://127.0.0.1:8765
接口：
  GET  /                     前端
  GET  /api/library          曲库（频道 + 视频 + 来源/时间）
  POST /api/library/refresh  后台强制刷新曲库
  POST /api/prepare/<bvid>   后台下载并抽取该视频音轨
  GET  /api/state/<bvid>     音轨准备进度
  GET  /api/audio/<bvid>     音频流（支持 Range）
  POST /api/add              手动添加任意 B 站视频（链接或 BV 号）
"""
import functools
import json
import os
import re
import tempfile
import threading
import time
import webbrowser

from flask import Flask, jsonify, request, send_file, send_from_directory

import bili

BASE = os.path.dirname(os.path.abspath(__file__))
# 旧布局把前端放在 static/；现在仓库根目录就是站点根目录（index.html / viz.js / library.js）。
# 有 static/index.html 就沿用旧布局，否则直接托管仓库根目录。
_LEGACY_STATIC = os.path.join(BASE, "static")
STATIC = _LEGACY_STATIC if os.path.isfile(os.path.join(_LEGACY_STATIC, "index.html")) else BASE
# 托管根目录时只放出前端真正要用的文件，config.json、*.py、cache/、.git/ 一律不对外
PUBLIC_FILES = {"index.html", "viz.js", "library.js"}
PUBLIC_DIRS = {"img", "media", "audio", "lofi-cafe", "lofi-radio"}
CUSTOM_PATH = os.path.join(bili.CACHE_DIR, "custom.json")

DEFAULT_CONFIG = {
    "mid": "419578689",
    "name": "Magnivincentw",
    "keywords": ["6861 Radio", "Silence! Radio", "Mag's Corner"],
    "port": 8765,
}

app = Flask(__name__, static_folder=None)

_lib_lock = threading.Lock()
_refresh_lock = threading.Lock()  # 刷新按顺序拉取和发布，不阻塞手动加歌
_lib = {"videos": [], "ts": 0, "source": "none", "loading": False, "error": ""}


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    try:
        with open(bili.CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg.update(json.load(f) or {})
    except Exception:
        pass
    return cfg


def _valid_custom(c):
    # bvid 不合法的条目会让 /api/library 在查缓存状态时抛错
    return isinstance(c, dict) and isinstance(c.get("bvid"), str) and bili.BVID_RE.match(c["bvid"])


def _load_custom():
    """读手动添加的曲目。文件损坏或结构不对（不是列表、条目缺 bvid）时跳过坏数据，不让曲库整个挂掉。"""
    try:
        with open(CUSTOM_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return []
    if not isinstance(data, list):
        return []
    return [c for c in data if _valid_custom(c)]


def _load_custom_for_write():
    """只读一次，返回其中有效的手动曲目；原文件损坏时先备份。
    读取失败（文件不存在除外）或备份失败时抛错，停止覆盖。"""
    try:
        with open(CUSTOM_PATH, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return []
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        data = None
    items = [c for c in data if _valid_custom(c)] if isinstance(data, list) else []
    if isinstance(data, list) and len(items) == len(data):
        return items
    fd, path = tempfile.mkstemp(prefix=os.path.basename(CUSTOM_PATH) + ".", suffix=".bak",
                                dir=os.path.dirname(CUSTOM_PATH))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
    except Exception:
        try:
            os.remove(path)
        except OSError:
            pass
        raise
    print("手动曲目文件有损坏内容，原文件已备份到 %s" % path)
    return items


def _save_custom(items):
    os.makedirs(bili.CACHE_DIR, exist_ok=True)
    tmp = CUSTOM_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False)
    os.replace(tmp, CUSTOM_PATH)


BVID_CACHE = os.path.join(bili.CACHE_DIR, "bvids.json")


def _load_bvid_cache():
    try:
        with open(BVID_CACHE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _save_bvid_cache(items):
    os.makedirs(bili.CACHE_DIR, exist_ok=True)
    tmp = BVID_CACHE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False)
    os.replace(tmp, BVID_CACHE)


def configured_videos(cfg, force=False):
    """config.json 里指定了 bvids 就只放这批；否则退回「拉 UP 主全部投稿」。"""
    bvids = cfg.get("bvids") or []
    if not isinstance(bvids, list):
        bvids = []                     # 写成字符串或数字时不当曲目清单，退回拉 UP 主投稿
    bvids = [b for b in bvids if isinstance(b, str) and bili.BVID_RE.match(b)]
    if not bvids:
        return bili.list_videos_cached(cfg["mid"], cfg["name"], force=force,
                                       extra_keywords=cfg.get("keywords"))
    cache = _load_bvid_cache()
    out, changed = [], False
    for bvid in dict.fromkeys(bvids):          # 去重且保序
        item = cache.get(bvid)
        if not isinstance(item, dict) or item.get("bvid") != bvid:
            item = None                # 缓存条目不是对象或对不上 BV 号，重新取
        if not item or force:
            try:
                info = bili.video_info(bvid)
                item = {"bvid": bvid, "title": info["title"],
                        "channel": bili.parse_channel(info["title"]),
                        "seconds": int(info["duration"] or 0), "play": 0, "pic": "",
                        "created": 0}
                cache[bvid] = item
                changed = True
            except Exception as e:
                print("跳过 %s：%s" % (bvid, str(e)[:80]))
                continue
        out.append(item)
    if changed:
        _save_bvid_cache(cache)
    return out, time.time(), "config"


def _merge_custom(vids):
    seen = {v["bvid"] for v in vids}
    for c in _load_custom():
        if c["bvid"] not in seen:
            seen.add(c["bvid"])
            vids.insert(0, c)
    return vids


def _serial_refresh(fn):
    @functools.wraps(fn)
    def wrapped(*args, **kwargs):
        with _refresh_lock:
            return fn(*args, **kwargs)
    return wrapped


@_serial_refresh
def refresh_library(force=True):
    cfg = load_config()
    with _lib_lock:
        _lib["loading"] = True
        _lib["error"] = ""
    try:
        vids, ts, source = configured_videos(cfg, force=force)
        with _lib_lock:
            # 合并手动曲目和发布曲库在同一把锁内，避免覆盖期间新加的歌
            vids = _merge_custom(list(vids))
            _lib.update(videos=vids, ts=ts, source=source, loading=False)
    except Exception as e:
        with _lib_lock:
            _lib.update(loading=False, error=str(e)[:200])
            # 远端拉不到、本地也没有旧曲库时，手动加过的歌仍然要能看到
            if not _lib["videos"]:
                _lib["videos"] = _merge_custom([])


def ensure_library():
    """启动时后台拉曲库，不阻塞前端首屏。"""
    cfg = load_config()
    failed = False
    try:
        vids, ts, source = configured_videos(cfg, force=False)
        with _lib_lock:
            vids = _merge_custom(list(vids))
            _lib.update(videos=vids, ts=ts, source=source)
    except Exception as e:
        failed = True
        with _lib_lock:
            _lib["error"] = str(e)[:200]
            if not _lib["videos"]:
                _lib["videos"] = _merge_custom([])
    # 拉取失败时即使已经摆上了手动添加的歌，也照旧在后台再拉一次
    if failed or not _lib["videos"]:
        threading.Thread(target=refresh_library, daemon=True).start()


# ------------------------------------------------------------------ 路由

@app.route("/")
def index():
    return send_from_directory(STATIC, "index.html")


def _is_public(filename):
    parts = filename.replace("\\", "/").split("/")
    if any(p in ("", ".", "..") or p.startswith(".") for p in parts):
        return False
    if len(parts) == 1:
        return parts[0] in PUBLIC_FILES
    return parts[0] in PUBLIC_DIRS


@app.route("/<path:filename>")
def static_files(filename):
    """托管前端文件（library.js、viz.js、img/、media/、audio/ 等）。"""
    if STATIC == BASE and not _is_public(filename):
        return jsonify({"ok": False, "msg": "未找到"}), 404
    return send_from_directory(STATIC, filename)


@app.route("/api/library")
def api_library():
    with _lib_lock:
        vids = list(_lib["videos"])
        meta = {"ts": _lib["ts"], "source": _lib["source"], "loading": _lib["loading"],
                "error": _lib["error"]}
    cfg = load_config()
    for v in vids:
        st = bili.get_state(v["bvid"])
        v["cached"] = st["state"] == "ready"
    return jsonify({
        "ok": True,
        "mid": cfg["mid"],
        "name": cfg["name"],
        "channels": bili.group_channels(vids),
        "videos": vids,
        **meta,
    })


@app.route("/api/library/refresh", methods=["POST"])
def api_refresh():
    with _lib_lock:
        if _lib["loading"]:
            return jsonify({"ok": True, "started": False, "msg": "已在刷新中"})
        _lib["loading"] = True
    threading.Thread(target=refresh_library, kwargs={"force": True}, daemon=True).start()
    return jsonify({"ok": True, "started": True})


@app.route("/api/prepare/<bvid>", methods=["POST"])
def api_prepare(bvid):
    try:
        bili.cache_path(bvid)
    except ValueError:
        return jsonify({"ok": False, "msg": "非法 BV 号"}), 400
    st = bili.get_state(bvid)
    if st["state"] == "ready":
        return jsonify({"ok": True, "state": "ready"})
    if st["state"] != "downloading":
        threading.Thread(target=_prepare_worker, args=(bvid,), daemon=True).start()
    return jsonify({"ok": True, "state": "downloading"})


def _prepare_worker(bvid):
    try:
        bili.ensure_audio(bvid)
    except Exception:
        pass    # 错误已写入 state


@app.route("/api/state/<bvid>")
def api_state(bvid):
    try:
        return jsonify({"ok": True, **bili.get_state(bvid)})
    except ValueError:
        return jsonify({"ok": False, "msg": "非法 BV 号"}), 400


@app.route("/api/audio/<bvid>")
def api_audio(bvid):
    try:
        path = bili.ensure_audio(bvid)     # 未缓存时同步抽取，命中缓存则秒回
    except ValueError:
        return jsonify({"ok": False, "msg": "非法 BV 号"}), 400
    except Exception as e:
        return jsonify({"ok": False, "msg": str(e)[:200]}), 502
    return send_file(path, mimetype="audio/mp4", conditional=True)


BV_RE = re.compile(r"(BV[0-9A-Za-z]{10})")


@app.route("/api/add", methods=["POST"])
def api_add():
    data = request.get_json(silent=True)
    raw = data.get("url", "") if isinstance(data, dict) else ""
    if not isinstance(raw, str):
        raw = ""
    m = BV_RE.search(raw)
    if not m:
        return jsonify({"ok": False, "msg": "没识别到 BV 号，粘贴视频链接或 BV 号都行"}), 400
    bvid = m.group(1)
    try:
        info = bili.video_info(bvid)
    except Exception as e:
        return jsonify({"ok": False, "msg": "取视频信息失败：%s" % str(e)[:120]}), 502
    title = info.get("title") or bvid
    item = {"bvid": bvid, "title": title, "channel": bili.parse_channel(title),
            "seconds": int(info.get("duration") or 0), "play": 0, "pic": "",
            "created": int(time.time()), "custom": True}
    with _lib_lock:
        custom = [c for c in _load_custom_for_write() if c.get("bvid") != bvid]
        custom.insert(0, item)
        _save_custom(custom)
        if all(v["bvid"] != bvid for v in _lib["videos"]):
            _lib["videos"].insert(0, item)
    return jsonify({"ok": True, "video": item})


def main():
    cfg = load_config()
    port = int(os.environ.get("PORT") or cfg.get("port") or 8765)
    ensure_library()
    url = "http://127.0.0.1:%d" % port
    print("DJ Visualizer → %s" % url)
    if os.environ.get("NO_BROWSER") != "1":
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    app.run(host="127.0.0.1", port=port, threaded=True)


if __name__ == "__main__":
    main()
