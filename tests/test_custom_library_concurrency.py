# -*- coding: utf-8 -*-
"""手动加歌与刷新曲库并发、损坏的手动曲目文件被覆盖前的备份。全部离线。"""
import contextlib
import json
import os
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bili    # noqa: E402
import server  # noqa: E402

BASE = "BV1jBCtzAEgK"
A = "BV1PW1gB2EFZ"
B = "BV1hQWbzCECj"


def video(bvid, title="t"):
    return {"bvid": bvid, "title": title, "channel": "测试频道", "seconds": 200,
            "play": 0, "pic": "", "created": 0}


class TestCustomLibrary(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.tmp = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.stack.enter_context(mock.patch.dict(server._lib, {
            "videos": [video(BASE)], "ts": 1, "source": "test", "loading": False, "error": ""}))
        for obj, name, value in (
            (bili, "CACHE_DIR", self.tmp),
            (bili, "CONFIG_PATH", os.path.join(self.tmp, "config.json")),
            (server, "CUSTOM_PATH", os.path.join(self.tmp, "custom.json")),
            (bili, "video_info", lambda bvid: {"bvid": bvid, "title": "【测试频道】" + bvid, "duration": 200}),
            (server, "configured_videos", lambda cfg, force=False: ([video(BASE)], 2, "test")),
        ):
            self.stack.enter_context(mock.patch.object(obj, name, value))
        self.threads = []

    def start(self, fn):
        result = {}

        def run():
            try:
                result["value"] = fn()
            except BaseException as e:
                result["error"] = e

        t = threading.Thread(target=run, daemon=True)
        self.threads.append(t)
        t.start()
        return t, result

    def add(self, bvid):
        c = server.app.test_client()
        r = c.post("/api/add", json={"url": bvid})
        try:
            return r.status_code, r.get_json()
        finally:
            r.close()

    def finish(self, task):
        t, result = task
        t.join(5)
        self.assertFalse(t.is_alive(), "线程未结束，可能死锁")
        if "error" in result:
            raise result["error"]
        return result.get("value")

    def memory(self):
        with server._lib_lock:
            return [v["bvid"] for v in server._lib["videos"]]

    def backups(self):
        return sorted(os.path.join(self.tmp, n) for n in os.listdir(self.tmp)
                      if n.startswith("custom.json.") and n.endswith(".bak"))

    def write(self, raw):
        with open(server.CUSTOM_PATH, "wb") as f:
            f.write(raw)

    def concurrent_adds(self, first, second):
        loaded = threading.Event()
        release = threading.Event()
        original = server._load_custom_for_write

        def paused_load():
            data = original()
            if threading.current_thread().name == first_thread[0]:
                loaded.set()
                if not release.wait(5):
                    raise RuntimeError("等待超时")
            return data

        first_thread = [""]
        with mock.patch.object(server, "_load_custom_for_write", paused_load):
            def first_add():
                first_thread[0] = threading.current_thread().name
                return self.add(first)

            one = self.start(first_add)
            try:
                self.assertTrue(loaded.wait(5))
                two = self.start(lambda: self.add(second))
                # 旧代码中第二次添加会完整结束；修复后它会等待第一次写入。
                two[0].join(0.3)
            finally:
                release.set()
            for task in (one, two):
                status, data = self.finish(task)
                self.assertEqual(status, 200)
                self.assertTrue(data["ok"])

    def test_concurrent_adds_keep_both_on_disk(self):
        self.write(json.dumps([video(BASE)]).encode())
        self.concurrent_adds(A, B)
        self.assertCountEqual([v["bvid"] for v in server._load_custom()], [BASE, A, B])
        self.assertCountEqual(self.memory(), [BASE, A, B])
        server.refresh_library()
        self.assertCountEqual(self.memory(), [BASE, A, B])

    def test_concurrent_duplicate_adds_store_once(self):
        self.concurrent_adds(A, A)
        self.assertEqual([v["bvid"] for v in server._load_custom()], [A])
        self.assertEqual(self.memory().count(A), 1)

    def add_during_refresh(self, fn):
        merged = threading.Event()
        release = threading.Event()
        original = server._merge_custom

        def paused_merge(vids):
            out = original(vids)
            if threading.current_thread().name == owner[0]:
                merged.set()
                if not release.wait(5):
                    raise RuntimeError("等待超时")
            return out

        owner = [""]

        def refresh():
            owner[0] = threading.current_thread().name
            return fn()

        with mock.patch.object(server, "_merge_custom", paused_merge):
            one = self.start(refresh)
            try:
                self.assertTrue(merged.wait(5))
                two = self.start(lambda: self.add(A))
                two[0].join(0.3)
            finally:
                release.set()
            self.finish(one)
            status, data = self.finish(two)
            self.assertEqual(status, 200)
            self.assertTrue(data["ok"])
        self.assertEqual(self.memory(), [A, BASE])
        self.assertEqual([v["bvid"] for v in server._load_custom()], [A])

    def test_refresh_keeps_song_added_during_merge(self):
        self.add_during_refresh(server.refresh_library)
        self.assertFalse(server._lib["loading"])

    def test_startup_keeps_song_added_during_merge(self):
        self.add_during_refresh(server.ensure_library)

    def test_network_fetch_does_not_block_library_or_other_adds(self):
        entered = threading.Event()
        release = threading.Event()

        def slow_videos(cfg, force=False):
            entered.set()
            if not release.wait(5):
                raise RuntimeError("等待超时")
            return [video(BASE)], 2, "test"

        with mock.patch.object(server, "configured_videos", slow_videos):
            one = self.start(server.refresh_library)
            try:
                self.assertTrue(entered.wait(5))
                status, data = self.finish(self.start(lambda: self.add(A)))
                self.assertEqual(status, 200)
                self.assertTrue(data["ok"])
                self.assertEqual(self.memory(), [A, BASE])
            finally:
                release.set()
            self.finish(one)
        self.assertEqual(self.memory(), [A, BASE])

    def test_damaged_custom_file_is_backed_up_before_adding(self):
        cases = [
            ('[{"bvid": "%s", "title": "旧曲目"' % B).encode(),
            b'{"a": 1}',
            b'null',
            b'',
            b'\xff\xfe',
            json.dumps([video(B), {"title": "缺少编号"}, 3]).encode(),
        ]
        seen = []
        for raw in cases:
            with self.subTest(raw=raw):
                for p in self.backups():
                    os.remove(p)
                self.write(raw)
                status, data = self.add(A)
                self.assertEqual(status, 200)
                self.assertTrue(data["ok"])
                saved = []
                for p in self.backups():
                    with open(p, "rb") as f:
                        saved.append(f.read())
                self.assertEqual(saved, [raw])
                expected = [B, A] if raw == cases[-1] else [A]
                self.assertCountEqual([v["bvid"] for v in server._load_custom()], expected)

        # 再次遇到不同的损坏内容，不覆盖之前的备份
        for p in self.backups():
            os.remove(p)
        for raw in (b"{first", b"{second"):
            self.write(raw)
            self.assertEqual(self.add(A)[0], 200)
            seen.append(raw)
        saved = []
        for p in self.backups():
            with open(p, "rb") as f:
                saved.append(f.read())
        self.assertCountEqual(saved, seen)

    def assert_add_fails(self):
        try:
            status, data = self.add(A)
        except OSError:
            return
        self.assertGreaterEqual(status, 500)
        if data is not None:
            self.assertFalse(data.get("ok"))

    def test_backup_or_read_failure_does_not_overwrite(self):
        raw = b'{broken'
        self.write(raw)
        with mock.patch("tempfile.mkstemp", side_effect=OSError("disk full")):
            self.assert_add_fails()
        with open(server.CUSTOM_PATH, "rb") as f:
            self.assertEqual(f.read(), raw)
        self.assertEqual(self.memory(), [BASE])

        raw = json.dumps([video(B)]).encode()
        self.write(raw)
        real_open = open

        def deny(path, mode="r", *args, **kwargs):
            if path == server.CUSTOM_PATH and "r" in mode:
                raise PermissionError("denied")
            return real_open(path, mode, *args, **kwargs)

        with mock.patch("builtins.open", deny):
            self.assert_add_fails()
        with open(server.CUSTOM_PATH, "rb") as f:
            self.assertEqual(f.read(), raw)
        self.assertEqual(self.memory(), [BASE])

    def test_normal_adds_and_readding_create_no_backup(self):
        self.assertEqual(self.add(A)[0], 200)
        self.assertEqual(self.add(B)[0], 200)
        self.assertEqual(self.add(A)[0], 200)
        self.assertEqual([v["bvid"] for v in server._load_custom()], [A, B])
        self.assertEqual(self.memory(), [B, A, BASE])
        self.assertEqual(self.backups(), [])
        self.assertEqual(self.add(BASE)[0], 200)
        self.assertEqual(self.memory().count(BASE), 1)
        self.assertEqual(self.backups(), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
