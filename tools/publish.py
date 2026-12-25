# -*- coding: utf-8 -*-
"""发布到 GitHub（走 REST API，不依赖 git push —— 本机 git 智能协议会被网络重置）。

做的事：
  1. 把前端 + 工具代码 + 音频上传成 blob，拼成一棵 tree，提交到 main
  2. 启用 GitHub Pages（仓库根目录发布）

用法：
  python tools/publish.py                 # 全量（代码 + 音频）
  python tools/publish.py --skip-audio    # 只推代码和前端，先验证 Pages
已存在于远端且内容未变的文件不会重复上传（按 git blob sha 比对）。
"""
import argparse
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

import requests

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GH = os.environ.get("GH") or shutil.which("gh") or r"C:\Program Files\GitHub CLI\gh.exe"
_TOKEN = None

CODE_FILES = [
    "static/index.html", "static/library.js", "static/viz.js", "README.md", "TODO.md",
    "config.json",
    "curate.json",
    "bili.py", "server.py", "run.bat", ".gitignore",
    "tools/fetch_audio.py", "tools/split_audio.py", "tools/faststart.py",
    "tools/build_library.py", "tools/publish.py", "tools/add_songs.py", "tools/probe.py",
    "tools/fetch_lofi_clip.py", "tools/fetch_alps.py", "tools/select_alps.py",
    "tools/contact_sheet.py", "tools/patch_v1_frame.py",
    "tools/resplit_audio.py", "tools/restore_parts.py", "tools/cdn_speed.py",
    "tools/make_local.py", "tools/listen.ps1", "tools/listen.vbs", "tools/make_icon.py",
    "tools/add_pubdate.py",
    "tests/test_bili.py", "tests/test_server.py", "tests/smoke.py",
    "tests/ui_check.py", "tests/beat_check.py", "tests/static_check.py",
    "tests/viz_check.py", "tests/viz_shot.py", "tests/online_check.py",
    "tests/stall_check.py", "tests/audio_check.py", "tests/local_check.py",
    "tests/mode_check.py", "tests/resume_check.py",
    "tests/resume_persist_check.py", "tests/lofi_img_check.py",
    "tests/resume_auto_check.py",
    "tests/stream_check.py",
    "tests/ridge_check.py",
    "tests/bpm_real_check.py", "tests/pulse_visible_check.py",
    "tests/launcher_check.ps1",
    "tests/fx_check.py",
    "tests/map_check.py",
]
REMOTE_PATH = {"static/index.html": "index.html", "static/library.js": "library.js",
               "static/viz.js": "viz.js"}


def gh(method, path, body=None, jq=None):
    """调 GitHub REST API。

    大 body（音频 base64 后几十 MB）不能用 gh CLI —— 它会直接拒掉「input too large」，
    所以统一走 requests，token 从 `gh auth token` 取，只留在内存里。
    """
    global _TOKEN
    if _TOKEN is None:
        p = subprocess.run([GH, "auth", "token"], capture_output=True, text=True)
        if p.returncode != 0 or not p.stdout.strip():
            raise RuntimeError("gh 未登录，先执行 gh auth login")
        _TOKEN = p.stdout.strip()
    url = path if path.startswith("http") else "https://api.github.com/" + path
    last = None
    for attempt in range(3):
        try:
            r = requests.request(method, url, json=body, timeout=600, headers={
                "Authorization": "Bearer " + _TOKEN,
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "dj-visualizer-publish",
            })
            if r.status_code == 404:
                raise FileNotFoundError(url)
            if r.status_code >= 400:
                raise RuntimeError("HTTP %s %s" % (r.status_code, r.text[:300]))
            return r.json() if r.text.strip() else {}
        except FileNotFoundError:
            raise
        except Exception as e:
            last = e
            time.sleep(3 * (attempt + 1))
    raise RuntimeError("API %s %s 失败: %s" % (method, path, str(last)[:300]))


def blob_sha_of(path):
    data = open(path, "rb").read()
    return hashlib.sha1(("blob %d\0" % len(data)).encode() + data).hexdigest()


def remote_blobs(repo, tree_sha):
    """远端 tree 里已有的 {path: blob_sha}"""
    out = {}
    t = gh("GET", "repos/%s/git/trees/%s?recursive=1" % (repo, tree_sha))
    for e in t.get("tree", []):
        if e.get("type") == "blob":
            out[e["path"]] = e["sha"]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-audio", action="store_true")
    ap.add_argument("--repo", default="")
    ap.add_argument("--message", default="chore: publish site")
    ap.add_argument("--tag", default="", help="提交后打的版本标签，如 v0.2")
    args = ap.parse_args()

    cfg = json.load(open(os.path.join(BASE, "config.json"), encoding="utf-8"))
    repo = args.repo or cfg["repo"]

    ref = gh("GET", "repos/%s/git/ref/heads/main" % repo)
    head = ref["object"]["sha"]
    commit = gh("GET", "repos/%s/git/commits/%s" % (repo, head))
    tree_sha = commit["tree"]["sha"]
    existing = remote_blobs(repo, tree_sha)
    print("远端已有 %d 个文件，HEAD=%s" % (len(existing), head[:8]), flush=True)

    entries = []
    uploaded = skipped = 0

    def add(local, remote):
        nonlocal uploaded, skipped
        if not os.path.exists(local):
            print("  跳过（本地不存在）:", local)
            return
        sha = blob_sha_of(local)
        if existing.get(remote) == sha:
            skipped += 1
            return
        size = os.path.getsize(local)
        t0 = time.time()
        body = {"content": base64.b64encode(open(local, "rb").read()).decode(), "encoding": "base64"}
        b = gh("POST", "repos/%s/git/blobs" % repo, body)
        entries.append({"path": remote, "mode": "100644", "type": "blob", "sha": b["sha"]})
        uploaded += 1
        print("  ↑ %-28s %7.1f MB  %.0fs" % (remote, size / 1048576, time.time() - t0), flush=True)

    for f in CODE_FILES:
        add(os.path.join(BASE, f), REMOTE_PATH.get(f, f))

    # v1.0 主题素材：lofi 循环视频 + 古典轮播图（走仓库根的相对路径，同源，不需要 CDN）
    media_dir = os.path.join(BASE, "dist", "media")
    if os.path.isdir(media_dir):
        for name in sorted(os.listdir(media_dir)):
            if name.endswith(".mp4"):
                add(os.path.join(media_dir, name), "media/" + name)
    img_dir = os.path.join(BASE, "dist", "img")
    if os.path.isdir(img_dir):
        for name in sorted(os.listdir(img_dir)):
            if name.endswith((".jpg", ".json")):
                add(os.path.join(img_dir, name), "img/" + name)

    if not args.skip_audio:
        audio_dir = os.path.join(BASE, "dist", "audio")
        for bvid in sorted(os.listdir(audio_dir)):
            d = os.path.join(audio_dir, bvid)
            if not os.path.isdir(d):
                continue
            for name in sorted(os.listdir(d)):
                if name.endswith(".m4a"):
                    add(os.path.join(d, name), "audio/%s/%s" % (bvid, name))
        # v0.1 的整首文件已被分片取代，从远端删掉（省仓库体积，也别让 CDN 扫到 30MB 大文件）
        for path in sorted(existing):
            if path.startswith("audio/") and path.endswith(".m4a") and path.count("/") == 1:
                entries.append({"path": path, "mode": "100644", "type": "blob", "sha": None})
                print("  ✗ 删除旧整首", path, flush=True)

    commit_sha = None
    if not entries:
        print("没有需要更新的文件")
    else:
        tree = gh("POST", "repos/%s/git/trees" % repo,
                  {"base_tree": tree_sha, "tree": entries})
        c = gh("POST", "repos/%s/git/commits" % repo,
               {"message": args.message, "tree": tree["sha"], "parents": [head]})
        gh("PATCH", "repos/%s/git/refs/heads/main" % repo, {"sha": c["sha"], "force": False})
        commit_sha = c["sha"]
        print("已提交 %s（上传 %d，跳过未变 %d）" % (c["sha"][:8], uploaded, skipped), flush=True)

    if args.tag and commit_sha:
        try:
            gh("POST", "repos/%s/git/refs" % repo,
               {"ref": "refs/tags/" + args.tag, "sha": commit_sha})
            print("已打标签", args.tag, flush=True)
        except Exception as e:
            print("打标签失败:", str(e)[:160])

    # GitHub Pages
    try:
        gh("GET", "repos/%s/pages" % repo)
        print("Pages 已启用")
    except Exception:
        try:
            gh("POST", "repos/%s/pages" % repo,
               {"source": {"branch": "main", "path": "/"}})
            print("Pages 已启用")
        except Exception as e:
            print("Pages 启用失败（可能需要在网页端手动开）:", str(e)[:160])

    owner, name = repo.split("/")
    print("站点: https://%s.github.io/%s/" % (owner, name))


if __name__ == "__main__":
    sys.exit(main())
