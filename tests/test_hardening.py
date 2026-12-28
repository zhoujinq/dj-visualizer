# -*- coding: utf-8 -*-
"""v4.2.1 加固回归测试：全部离线，不访问网络。

覆盖：
- server.py 在仓库根目录布局下能返回首页和前端文件，且不暴露 config.json / 源码 / 隐藏文件
- /api/add 收到非对象 JSON、非字符串 url 时返回 400，而不是 500
- custom.json / bvids.json 内容损坏或结构不对时，曲库读取不崩
- bili.ensure_audio 失败后清掉半截下载文件；下载没有 Content-Length 时超过体积上限也会中止
- /api/audio 的 Range 边界

用法：python -m unittest tests.test_hardening -v
"""
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bili    # noqa: E402
import server  # noqa: E402

BV = "BV1PW1gB2EFZ"


class TestStaticRoot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        server.app.config["TESTING"] = True
        cls.c = server.app.test_client()

    def get(self, path):
        r = self.c.get(path)
        status = r.status_code
        r.close()
        return status

    def test_index_and_frontend_files(self):
        r = self.c.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("<canvas id=\"cv\">", r.get_data(as_text=True))
        r.close()
        for p in ("/index.html", "/viz.js", "/library.js", "/img/alps_01.jpg",
                  "/media/lofi-girl-study.mp4",
                  "/lofi-cafe/desk.css", "/lofi-cafe/desk.js", "/lofi-cafe/catalog.js",
                  "/lofi-cafe/selection.xlsx",
                  "/lofi-radio/radio.css", "/lofi-radio/radio.js", "/lofi-radio/sets.js",
                  "/lofi-radio/stream.js", "/lofi-radio/levels/lofi-01.bin"):
            self.assertEqual(self.get(p), 200, p)

    def test_private_files_not_served(self):
        if server.STATIC != server.BASE:
            self.skipTest("旧 static/ 布局，根目录本来就不在托管范围内")
        for p in ("/config.json", "/server.py", "/bili.py", "/curate.json",
                  "/.git/config", "/.gitignore", "/tests/test_server.py",
                  "/tools/make_local.py", "/img/../config.json", "/audio/../server.py",
                  "/lofi-cafe/../config.json", "/lofi-radio/../server.py"):
            self.assertEqual(self.get(p), 404, p)

    def test_missing_file_is_404(self):
        self.assertEqual(self.get("/no-such-file.js"), 404)


class TestAddInput(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        server.app.config["TESTING"] = True
        cls.c = server.app.test_client()

    def test_bad_bodies_return_400(self):
        for body in ("[1, 2]", "\"BV1PW1gB2EFZ\"", "{\"url\": 123}",
                     "{\"url\": [\"BV1PW1gB2EFZ\"]}", "{\"url\": null}", "not json"):
            r = self.c.post("/api/add", data=body, content_type="application/json")
            self.assertEqual(r.status_code, 400, body)
            self.assertFalse(r.get_json()["ok"], body)


class TestCorruptCache(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old = (server.CUSTOM_PATH, server.BVID_CACHE)
        server.CUSTOM_PATH = os.path.join(self.tmp, "custom.json")
        server.BVID_CACHE = os.path.join(self.tmp, "bvids.json")

    def tearDown(self):
        server.CUSTOM_PATH, server.BVID_CACHE = self.old

    def test_custom_bad_shapes(self):
        for content in ("{bad", "{\"a\": 1}", "null", "\"x\"", "[1, 2, {\"no\": 1}]"):
            with open(server.CUSTOM_PATH, "w", encoding="utf-8") as f:
                f.write(content)
            self.assertEqual(server._load_custom(), [], content)
            self.assertEqual(server._merge_custom([]), [], content)

    def test_custom_keeps_good_items(self):
        with open(server.CUSTOM_PATH, "w", encoding="utf-8") as f:
            json.dump([{"bvid": BV, "title": "t"}, 3, {"title": "缺 bvid"}], f)
        self.assertEqual([c["bvid"] for c in server._load_custom()], [BV])
        merged = server._merge_custom([])
        self.assertEqual(merged[0]["bvid"], BV)

    def test_bvid_cache_bad_shape(self):
        for content in ("[1]", "null", "{bad"):
            with open(server.BVID_CACHE, "w", encoding="utf-8") as f:
                f.write(content)
            self.assertEqual(server._load_bvid_cache(), {}, content)


class FakeResp:
    def __init__(self, chunks, length=None):
        self.chunks = chunks
        self.headers = {} if length is None else {"Content-Length": str(length)}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size=1):
        yield from self.chunks


class FakeSession:
    def __init__(self, resp):
        self.resp = resp

    def get(self, *a, **k):
        return self.resp


class TestDownload(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old_cache = bili.CACHE_DIR
        bili.CACHE_DIR = self.tmp

    def tearDown(self):
        bili.CACHE_DIR = self.old_cache

    def test_no_content_length_still_capped(self):
        chunk = b"x" * 1024
        resp = FakeResp([chunk] * 10)          # 没有 Content-Length
        dst = os.path.join(self.tmp, "in.mp4")
        with mock.patch.object(bili, "session", lambda: FakeSession(resp)), \
                mock.patch.object(bili, "MAX_DOWNLOAD_MB", 4 * 1024 / 1048576):
            with self.assertRaises(RuntimeError) as cm:
                bili._download("http://example.invalid/a", dst, BV)
        self.assertIn("过大", str(cm.exception))

    def test_no_content_length_under_cap_ok(self):
        resp = FakeResp([b"y" * 2048])
        dst = os.path.join(self.tmp, "ok.mp4")
        with mock.patch.object(bili, "session", lambda: FakeSession(resp)):
            bili._download("http://example.invalid/a", dst, BV)
        self.assertEqual(os.path.getsize(dst), 2048)

    def test_failure_removes_partial_files(self):
        tmp_in = os.path.join(self.tmp, BV + ".mp4")
        tmp_out = bili.cache_path(BV) + ".part"

        def fake_download(url, dst, bvid, progress=True):
            with open(dst, "wb") as f:
                f.write(b"z" * 4096)
            with open(tmp_out, "wb") as f:
                f.write(b"partial")
            raise RuntimeError("模拟下载中断")

        with mock.patch.object(bili, "ffmpeg_bin", lambda: "ffmpeg"), \
                mock.patch.object(bili, "video_info", lambda b: {"cid": 1}), \
                mock.patch.object(bili, "_durl_url", lambda b, c: ("http://example.invalid/a", "mp4", None)), \
                mock.patch.object(bili, "_download", fake_download):
            with self.assertRaises(RuntimeError):
                bili.ensure_audio(BV)
        self.assertFalse(os.path.exists(tmp_in), "失败后应删掉半截下载文件")
        self.assertFalse(os.path.exists(tmp_out), "失败后应删掉 .part")
        self.assertEqual(bili.get_state(BV)["state"], "error")

    def test_success_keeps_result(self):
        def fake_download(url, dst, bvid, progress=True):
            with open(dst, "wb") as f:
                f.write(b"z" * 4096)

        def fake_run(cmd, **kw):
            with open(cmd[-1], "wb") as f:
                f.write(b"m" * 4096)
            return mock.Mock(returncode=0, stderr="")

        with mock.patch.object(bili, "ffmpeg_bin", lambda: "ffmpeg"), \
                mock.patch.object(bili, "video_info", lambda b: {"cid": 1}), \
                mock.patch.object(bili, "_durl_url", lambda b, c: ("http://example.invalid/a", "mp4", 64)), \
                mock.patch.object(bili, "_download", fake_download), \
                mock.patch.object(bili.subprocess, "run", fake_run):
            path = bili.ensure_audio(BV)
        self.assertTrue(os.path.exists(path))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, BV + ".mp4")))
        self.assertEqual(bili.get_state(BV)["state"], "ready")


class TestRange(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        server.app.config["TESTING"] = True
        cls.c = server.app.test_client()
        cls.tmp = tempfile.mkdtemp()
        cls.old_cache = bili.CACHE_DIR
        bili.CACHE_DIR = cls.tmp
        cls.data = bytes(range(256)) * 40
        with open(os.path.join(cls.tmp, BV + ".m4a"), "wb") as f:
            f.write(cls.data)

    @classmethod
    def tearDownClass(cls):
        bili.CACHE_DIR = cls.old_cache

    def test_ranges(self):
        n = len(self.data)
        cases = [
            (None, 200, None, self.data),
            ("bytes=0-99", 206, "bytes 0-99/%d" % n, self.data[:100]),
            ("bytes=100-", 206, "bytes 100-%d/%d" % (n - 1, n), self.data[100:]),
            ("bytes=-50", 206, "bytes %d-%d/%d" % (n - 50, n - 1, n), self.data[-50:]),
            ("bytes=%d-" % (n - 1), 206, "bytes %d-%d/%d" % (n - 1, n - 1, n), self.data[-1:]),
        ]
        for rng, status, cr, body in cases:
            r = self.c.get("/api/audio/" + BV, headers={"Range": rng} if rng else {})
            self.assertEqual(r.status_code, status, rng)
            self.assertEqual(r.headers.get("Content-Range"), cr, rng)
            self.assertEqual(r.get_data(), body, rng)
            r.close()
        for rng in ("bytes=%d-" % n, "bytes=500-100", "bytes=-0", "bytes=abc"):
            r = self.c.get("/api/audio/" + BV, headers={"Range": rng})
            self.assertEqual(r.status_code, 416, rng)
            r.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
