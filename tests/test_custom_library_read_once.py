# -*- coding: utf-8 -*-
"""加歌时复用同一次读取的手动曲目，以及并发刷新的发布顺序。全部离线。"""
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


class TestCustomLibraryReadOnce(unittest.TestCase):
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

    def disk(self):
        with open(server.CUSTOM_PATH, "rb") as f:
            return f.read()

    def saved_ids(self):
        return [v["bvid"] for v in json.loads(self.disk().decode("utf-8"))]

    def backup_contents(self):
        out = []
        for p in self.backups():
            with open(p, "rb") as f:
                out.append(f.read())
        return out

    def add_with_second_read(self, fault):
        real_open = open
        reads = []

        def faulty_open(path, mode="r", *args, **kwargs):
            if path == server.CUSTOM_PATH and "r" in mode:
                reads.append(mode)
                if len(reads) >= 2:
                    if fault == "io":
                        raise PermissionError("transient read failure")
                    with real_open(path, "wb") as f:
                        f.write(b"{broken")
            return real_open(path, mode, *args, **kwargs)

        with mock.patch("builtins.open", faulty_open):
            return self.add(A)

    def test_second_read_io_failure_keeps_existing_tracks(self):
        self.write(json.dumps([video(B)]).encode())
        self.assertEqual(self.add_with_second_read("io")[0], 200)
        self.assertEqual(self.saved_ids(), [A, B])
        self.assertEqual(self.backups(), [])

    def test_second_read_corruption_cannot_lose_existing_tracks(self):
        self.write(json.dumps([video(B)]).encode())
        self.assertEqual(self.add_with_second_read("corrupt")[0], 200)
        self.assertEqual(self.saved_ids(), [A, B])
        self.assertEqual(self.backups(), [])

    def test_partially_damaged_file_keeps_valid_tracks_and_backup(self):
        for fault in ("io", "corrupt"):
            with self.subTest(fault=fault):
                for p in self.backups():
                    os.remove(p)
                raw = json.dumps([video(B), video(A), 3], ensure_ascii=False).encode()
                self.write(raw)
                self.assertEqual(self.add_with_second_read(fault)[0], 200)
                self.assertEqual(self.saved_ids(), [A, B])
                self.assertEqual(self.backup_contents(), [raw])

    def test_add_reads_custom_file_once(self):
        self.write(json.dumps([video(B)]).encode())
        real_open = open
        reads = []

        def counting_open(path, mode="r", *args, **kwargs):
            if path == server.CUSTOM_PATH and "r" in mode:
                reads.append(mode)
            return real_open(path, mode, *args, **kwargs)

        with mock.patch("builtins.open", counting_open):
            self.assertEqual(self.add(A)[0], 200)
        self.assertEqual(len(reads), 1)
        self.assertEqual(self.saved_ids(), [A, B])

    def overlapping_refreshes(self, fail_first=False):
        entered = threading.Event()
        release = threading.Event()
        calls = []
        calls_lock = threading.Lock()

        def fetch(cfg, force=False):
            with calls_lock:
                calls.append(len(calls) + 1)
                n = len(calls)
            if n == 1:
                entered.set()
                if not release.wait(5):
                    raise RuntimeError("等待超时")
                if fail_first:
                    raise RuntimeError("earlier refresh failed")
                return [video(A)], 10, "earlier"
            return [video(B)], 20, "later"

        with mock.patch.object(server, "configured_videos", fetch):
            one = self.start(server.refresh_library)
            try:
                self.assertTrue(entered.wait(5))
                self.assertEqual(self.add(BASE)[0], 200)
                two = self.start(server.refresh_library)
                two[0].join(0.4)
            finally:
                release.set()
            self.finish(one)
            self.finish(two)

    def test_overlapping_refreshes_publish_latest_result(self):
        self.write(json.dumps([video(BASE)]).encode())
        self.overlapping_refreshes()
        self.assertEqual(server._lib["source"], "later")
        self.assertEqual(server._lib["ts"], 20)
        self.assertEqual(self.memory(), [BASE, B])
        self.assertFalse(server._lib["loading"])

    def test_earlier_refresh_failure_does_not_override_later_success(self):
        self.write(json.dumps([video(BASE)]).encode())
        self.overlapping_refreshes(fail_first=True)
        self.assertEqual(server._lib["source"], "later")
        self.assertEqual(self.memory(), [BASE, B])
        self.assertFalse(server._lib["loading"])
        # 较早刷新的错误不应覆盖之后成功刷新的状态。
        self.assertEqual(server._lib["error"], "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
