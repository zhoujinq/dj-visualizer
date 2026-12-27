# -*- coding: utf-8 -*-
"""损坏缓存 / 配置的回归测试：全部离线，不访问网络。

覆盖：
- cache/videos.json 顶层不是对象、ts 不是数字、videos 里混入坏条目时，曲库读取不崩，坏条目被丢掉
- config.json 的 bvids 不是字符串列表时不崩
- bvids.json 里的条目不是对象或对不上 BV 号时重新获取，不当成曲目返回
- custom.json 里 bvid 格式非法的条目被丢掉，/api/library 不再 500
- channel 不是字符串时分组不崩
- 下载响应的 Content-Length 不合法时仍能下载，并继续受流式体积上限约束

用法：python -m unittest tests.test_cache_robustness -v
"""
import json
import threading
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bili    # noqa: E402
import server  # noqa: E402

BV = "BV1PW1gB2EFZ"
BV2 = "BV1hQWbzCECj"


def _offline(*a, **k):
    raise RuntimeError("offline")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.saved = (bili.CACHE_DIR, bili.LIST_CACHE, bili.CONFIG_PATH,
                      server.CUSTOM_PATH, server.BVID_CACHE)
        bili.CACHE_DIR = self.tmp
        bili.LIST_CACHE = os.path.join(self.tmp, "videos.json")
        bili.CONFIG_PATH = os.path.join(self.tmp, "config.json")
        server.CUSTOM_PATH = os.path.join(self.tmp, "custom.json")
        server.BVID_CACHE = os.path.join(self.tmp, "bvids.json")

    def tearDown(self):
        (bili.CACHE_DIR, bili.LIST_CACHE, bili.CONFIG_PATH,
         server.CUSTOM_PATH, server.BVID_CACHE) = self.saved

    @staticmethod
    def write(path, content):
        with open(path, "w", encoding="utf-8") as f:
            f.write(content if isinstance(content, str) else json.dumps(content))


class TestListCache(Base):
    def test_top_level_not_object(self):
        for content in ("[1, 2]", "null", "\"x\"", "42"):
            self.write(bili.LIST_CACHE, content)
            with mock.patch.object(bili, "list_videos", _offline):
                with self.assertRaises(RuntimeError, msg=content):
                    bili.list_videos_cached("1", "x")
            # 当作没有缓存：网络失败时抛的是拉取失败，而不是 AttributeError

    def test_top_level_not_object_refetches(self):
        self.write(bili.LIST_CACHE, "[1, 2]")
        fresh = [{"bvid": BV, "title": "t", "created": 1}]
        with mock.patch.object(bili, "list_videos", lambda *a, **k: (fresh, "space")):
            vids, _, source = bili.list_videos_cached("1", "x")
        self.assertEqual([v["bvid"] for v in vids], [BV])
        self.assertEqual(source, "space")

    def test_bad_timestamp(self):
        for ts in ("abc", [1], {"a": 1}):
            self.write(bili.LIST_CACHE, {"mid": "1", "ts": ts, "videos": []})
            fresh = [{"bvid": BV, "title": "t", "created": 1}]
            with mock.patch.object(bili, "list_videos", lambda *a, **k: (fresh, "space")):
                vids, _, _ = bili.list_videos_cached("1", "x")
            self.assertEqual([v["bvid"] for v in vids], [BV], ts)

    def test_bad_entries_dropped_on_fresh_read(self):
        blob = {"mid": "1", "ts": time.time(), "source": "space",
                "videos": [{"bvid": BV, "title": "t"}, 7, {"nobvid": 1},
                            {"bvid": "../../x"}, {"bvid": BV2, "title": "u"}]}
        self.write(bili.LIST_CACHE, blob)
        with mock.patch.object(bili, "list_videos", _offline):
            vids, _, _ = bili.list_videos_cached("1", "x")
        self.assertEqual([v["bvid"] for v in vids], [BV, BV2])

    def test_videos_not_list(self):
        self.write(bili.LIST_CACHE, {"mid": "1", "ts": time.time(), "videos": {"a": 1}})
        fresh = [{"bvid": BV, "title": "t", "created": 1}]
        with mock.patch.object(bili, "list_videos", lambda *a, **k: (fresh, "space")):
            vids, _, _ = bili.list_videos_cached("1", "x")
        self.assertEqual([v["bvid"] for v in vids], [BV])

    def test_all_entries_bad_refetches(self):
        self.write(bili.LIST_CACHE, {"mid": "1", "ts": time.time(), "videos": [1, 2]})
        fresh = [{"bvid": BV, "title": "t", "created": 1}]
        with mock.patch.object(bili, "list_videos", lambda *a, **k: (fresh, "space")):
            vids, _, _ = bili.list_videos_cached("1", "x")
        self.assertEqual([v["bvid"] for v in vids], [BV])

    def test_bad_created_does_not_break_merge(self):
        for created in ("2024", [1], {"x": 1}):
            self.write(bili.LIST_CACHE, {"mid": "1", "ts": 0,
                                         "videos": [{"bvid": BV, "created": created}]})
            fresh = [{"bvid": BV2, "title": "n", "created": 5}]
            with mock.patch.object(bili, "list_videos", lambda *a, **k: (fresh, "space")):
                vids, _, _ = bili.list_videos_cached("1", "x", force=True)
            self.assertEqual(sorted(v["bvid"] for v in vids), sorted([BV, BV2]), created)

    def test_good_cache_still_used(self):
        blob = {"mid": "1", "ts": time.time(), "source": "space",
                "videos": [{"bvid": BV, "title": "t"}]}
        self.write(bili.LIST_CACHE, blob)
        with mock.patch.object(bili, "list_videos", _offline):
            vids, ts, source = bili.list_videos_cached("1", "x")
        self.assertEqual(vids, blob["videos"])
        self.assertEqual(ts, blob["ts"])
        self.assertEqual(source, "space")

    def test_network_failure_keeps_good_old_entries(self):
        self.write(bili.LIST_CACHE, {"mid": "1", "ts": 0,
                                     "videos": [{"bvid": BV}, "junk"]})
        with mock.patch.object(bili, "list_videos", _offline):
            vids, _, _ = bili.list_videos_cached("1", "x", force=True)
        self.assertEqual([v["bvid"] for v in vids], [BV])


class TestConfigAndBvidCache(Base):
    def test_bvids_wrong_type_falls_back(self):
        for bvids in (5, "BV1PW1gB2EFZ", {"a": 1}, True):
            with mock.patch.object(bili, "list_videos_cached",
                                   lambda *a, **k: ([{"bvid": BV}], 1, "space")) as _:
                out = server.configured_videos({"mid": "1", "name": "x", "bvids": bvids})
            self.assertEqual(out[2], "space", bvids)

    def test_bvids_invalid_format_skipped(self):
        self.write(server.BVID_CACHE, {BV: {"bvid": BV, "title": "t"}})
        with mock.patch.object(bili, "video_info", lambda b: {"title": "t", "duration": 1, "cid": 1}):
            out, _, _ = server.configured_videos({"bvids": ["not-a-bvid", BV]})
        self.assertEqual([v["bvid"] for v in out], [BV])
        server._lib["videos"] = out
        server.app.config["TESTING"] = True
        r = server.app.test_client().get("/api/library")
        try:
            self.assertEqual(r.status_code, 200)
        finally:
            r.close()

    def test_bvids_list_with_non_strings(self):
        self.write(server.BVID_CACHE, {BV: {"bvid": BV, "title": "t"}})
        out, _, source = server.configured_videos({"bvids": [[1], None, BV, 3]})
        self.assertEqual([v["bvid"] for v in out], [BV])
        self.assertEqual(source, "config")

    def test_bvid_cache_bad_items_refetched(self):
        for bad in (5, "x", {"title": "缺 bvid"}, {"bvid": BV2, "title": "对不上"}):
            self.write(server.BVID_CACHE, {BV: bad})
            info = {"title": "新标题", "duration": 10, "cid": 1}
            with mock.patch.object(bili, "video_info", lambda b: info):
                out, _, _ = server.configured_videos({"bvids": [BV]})
            self.assertEqual(len(out), 1, bad)
            self.assertEqual(out[0]["bvid"], BV, bad)
            self.assertEqual(out[0]["title"], "新标题", bad)

    def test_bvid_cache_bad_item_offline_skipped(self):
        self.write(server.BVID_CACHE, {BV: 5, BV2: {"bvid": BV2, "title": "u"}})
        with mock.patch.object(bili, "video_info", _offline):
            out, _, _ = server.configured_videos({"bvids": [BV, BV2]})
        self.assertEqual([v["bvid"] for v in out], [BV2])


class TestLibraryEndpoint(Base):
    def setUp(self):
        super().setUp()
        server.app.config["TESTING"] = True
        self.c = server.app.test_client()
        self.old_lib = dict(server._lib)

    def tearDown(self):
        server._lib.clear()
        server._lib.update(self.old_lib)
        super().tearDown()

    def library(self):
        r = self.c.get("/api/library")
        try:
            return r.status_code, r.get_json()
        finally:
            r.close()

    def test_custom_invalid_bvid_dropped(self):
        self.write(server.CUSTOM_PATH, [{"bvid": "not-a-bvid", "title": "x"},
                                        {"bvid": "../../etc", "title": "y"},
                                        {"bvid": BV, "title": "ok"}])
        server._lib["videos"] = server._merge_custom([])
        status, data = self.library()
        self.assertEqual(status, 200)
        self.assertEqual([v["bvid"] for v in data["videos"]], [BV])

    def test_channel_not_string(self):
        self.write(server.CUSTOM_PATH, [{"bvid": BV, "channel": ["a"]}, {"bvid": BV2, "channel": {"a": 1}}])
        server._lib["videos"] = server._merge_custom([])
        status, data = self.library()
        self.assertEqual(status, 200)
        self.assertEqual(data["channels"], [{"name": "其他", "count": 2}])

    def test_corrupt_list_cache_startup_keeps_custom(self):
        self.write(bili.CONFIG_PATH, {"mid": "1", "name": "x"})
        self.write(bili.LIST_CACHE, "[1, 2]")
        self.write(server.CUSTOM_PATH, [{"bvid": BV, "title": "手动加的"}])
        server._lib.update(videos=[], error="")
        with mock.patch.object(bili, "list_videos", _offline):
            server.ensure_library()
            status, data = self.library()
        self.assertEqual(status, 200)
        self.assertNotIn("attribute", server._lib["error"])
        self.assertEqual([v["bvid"] for v in data["videos"]], [BV])

    def test_startup_failure_still_retries_in_background(self):
        self.write(bili.CONFIG_PATH, {"mid": "1", "name": "x"})
        self.write(server.CUSTOM_PATH, [{"bvid": BV, "title": "手动加的"}])
        server._lib.update(videos=[], error="")
        started = []

        class FakeThread:
            def __init__(self, target=None, **kw):
                started.append(getattr(target, "__name__", ""))

            def start(self):
                pass

        with mock.patch.object(bili, "list_videos", _offline), \
                mock.patch.object(server.threading, "Thread", FakeThread):
            server.ensure_library()
        self.assertEqual([v["bvid"] for v in server._lib["videos"]], [BV])
        self.assertIn("refresh_library", started)

    def test_refresh_failure_keeps_custom(self):
        self.write(bili.CONFIG_PATH, {"mid": "1", "name": "x"})
        self.write(server.CUSTOM_PATH, [{"bvid": BV, "title": "手动加的"}])
        server._lib.update(videos=[], error="", loading=False)
        with mock.patch.object(bili, "list_videos", _offline):
            server.refresh_library(force=True)
            status, data = self.library()
        self.assertEqual(status, 200)
        self.assertFalse(data["loading"])
        self.assertEqual([v["bvid"] for v in data["videos"]], [BV])


class FakeResp:
    def __init__(self, chunks, length):
        self.chunks = chunks
        self.headers = {"Content-Length": length}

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


class TestContentLength(Base):
    def download(self, resp, name):
        dst = os.path.join(self.tmp, name)
        with mock.patch.object(bili, "session", lambda: FakeSession(resp)):
            bili._download("http://example.invalid/a", dst, BV, progress=False)
        return dst

    def test_invalid_content_length_still_downloads(self):
        for i, cl in enumerate(("abc", "1.5", "12, 12")):
            dst = self.download(FakeResp([b"y" * 2048], cl), "ok%d.mp4" % i)
            self.assertEqual(os.path.getsize(dst), 2048, cl)

    def test_invalid_content_length_still_capped(self):
        resp = FakeResp([b"x" * 1024] * 10, "abc")
        with mock.patch.object(bili, "MAX_DOWNLOAD_MB", 4 * 1024 / 1048576):
            with self.assertRaises(RuntimeError) as cm:
                self.download(resp, "big.mp4")
        self.assertIn("过大", str(cm.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)
