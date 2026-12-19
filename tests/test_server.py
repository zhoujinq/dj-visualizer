# -*- coding: utf-8 -*-
"""server.py 路由测试（不打网络）。"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bili    # noqa: E402
import server  # noqa: E402


class TestRoutes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        server.app.config["TESTING"] = True
        cls.c = server.app.test_client()

    def test_index_serves_frontend(self):
        r = self.c.get("/")
        self.assertEqual(r.status_code, 200)
        body = r.get_data(as_text=True)
        self.assertIn("<canvas id=\"cv\">", body)
        self.assertIn("THEMES", body)

    def test_library_shape(self):
        with server._lib_lock:
            server._lib.update(videos=[{
                "bvid": "BV1jBCtzAEgK", "title": "【Silence! Radio】#078",
                "channel": "Silence! Radio", "seconds": 3785, "play": 1, "pic": "",
                "created": 0,
            }], ts=1, source="test", loading=False, error="")
        j = self.c.get("/api/library").get_json()
        self.assertTrue(j["ok"])
        self.assertEqual(j["videos"][0]["bvid"], "BV1jBCtzAEgK")
        self.assertEqual(j["channels"][0]["name"], "Silence! Radio")
        self.assertIn("cached", j["videos"][0])

    def test_state_rejects_illegal_bvid(self):
        self.assertEqual(self.c.get("/api/state/bad").status_code, 400)
        self.assertEqual(self.c.post("/api/prepare/bad").status_code, 400)

    def test_add_parses_url_and_persists(self):
        tmp = tempfile.mkdtemp()
        old_save, old_path = server._save_custom, server.CUSTOM_PATH
        server._save_custom = lambda items: None
        server.CUSTOM_PATH = os.path.join(tmp, "custom.json")
        old_info = bili.video_info
        bili.video_info = lambda bvid: {"bvid": bvid, "cid": 1,
                                        "title": "【测试频道】某首歌", "duration": 200}
        try:
            j = self.c.post("/api/add", json={"url": "https://www.bilibili.com/video/BV1jBCtzAEgK?p=1"}).get_json()
            self.assertTrue(j["ok"])
            self.assertEqual(j["video"]["bvid"], "BV1jBCtzAEgK")
            self.assertEqual(j["video"]["channel"], "测试频道")
            self.assertEqual(j["video"]["seconds"], 200)
            bad = self.c.post("/api/add", json={"url": "没有 BV 号"}).get_json()
            self.assertFalse(bad["ok"])
        finally:
            server._save_custom, server.CUSTOM_PATH = old_save, old_path
            bili.video_info = old_info

    def test_audio_route_exists(self):
        # 非法 bvid 必须在进入下载逻辑前就拒绝
        self.assertEqual(self.c.get("/api/audio/bad").status_code, 400)


if __name__ == "__main__":
    unittest.main(verbosity=2)
