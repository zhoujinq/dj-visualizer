# -*- coding: utf-8 -*-
"""bili.py 单元测试：签名向量、频道解析、列表归一化、时长解析、缓存路径。

网络相关不做 mock，改由 tests/smoke.py 真实调用验证。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bili  # noqa: E402


class TestWbi(unittest.TestCase):
    IMG = "https://i0.hdslb.com/bfs/wbi/7cd084941338484aae1ad9425b84077c.png"
    SUB = "https://i0.hdslb.com/bfs/wbi/4932caff0ff746eab6f01bf08b70ac45.png"

    def test_mixin_key_known_vector(self):
        self.assertEqual(bili.mixin_key(self.IMG, self.SUB),
                         "ea1db124af3c7062474693fa704f4ff8")

    def test_wbi_sign_shape_and_determinism(self):
        a = bili.wbi_sign({"mid": 1, "ps": 2}, "abc", wts=1700000000)
        b = bili.wbi_sign({"ps": 2, "mid": 1}, "abc", wts=1700000000)
        self.assertEqual(a["w_rid"], b["w_rid"], "参数顺序不应影响签名")
        self.assertEqual(len(a["w_rid"]), 32)
        self.assertEqual(a["wts"], "1700000000")

    def test_wbi_sign_changes_with_key(self):
        a = bili.wbi_sign({"mid": 1}, "abc", wts=1)
        b = bili.wbi_sign({"mid": 1}, "abd", wts=1)
        self.assertNotEqual(a["w_rid"], b["w_rid"])


class TestParse(unittest.TestCase):
    def test_channel_from_bracket(self):
        self.assertEqual(bili.parse_channel("【Silence! Radio】#078"), "Silence! Radio")
        self.assertEqual(bili.parse_channel("【6861 Radio】金融DJ电台六十八期"), "6861 Radio")
        self.assertEqual(bili.parse_channel("【Mag's Corner播客】EP03：美食"), "Mag's Corner播客")

    def test_channel_fallback(self):
        self.assertEqual(bili.parse_channel("纯主观听歌系列- The Rush"), "其他")
        self.assertEqual(bili.parse_channel(""), "其他")

    def test_duration_to_seconds(self):
        self.assertEqual(bili.parse_length("63:05"), 3785)
        self.assertEqual(bili.parse_length("02:58"), 178)
        self.assertEqual(bili.parse_length("1:02:03"), 3723)
        self.assertEqual(bili.parse_length(125), 125)
        self.assertEqual(bili.parse_length(None), 0)

    def test_normalize_vlist(self):
        raw = [{
            "bvid": "BV1jBCtzAEgK",
            "title": "【Silence! Radio】#078",
            "length": "63:05",
            "play": 3113,
            "pic": "//i0.hdslb.com/bfs/archive/abc.jpg",
            "created": 1700000000,
        }]
        out = bili.normalize_vlist(raw)
        self.assertEqual(len(out), 1)
        v = out[0]
        self.assertEqual(v["bvid"], "BV1jBCtzAEgK")
        self.assertEqual(v["channel"], "Silence! Radio")
        self.assertEqual(v["seconds"], 3785)
        self.assertEqual(v["pic"], "https://i0.hdslb.com/bfs/archive/abc.jpg")
        self.assertIn("title", v)

    def test_group_channels_sorted_by_count(self):
        vids = [
            {"channel": "A"}, {"channel": "A"}, {"channel": "B"},
        ]
        chans = bili.group_channels(vids)
        self.assertEqual(chans[0]["name"], "A")
        self.assertEqual(chans[0]["count"], 2)
        self.assertEqual(chans[1]["name"], "B")

    def test_clean_title_strips_highlight_tags(self):
        self.assertEqual(bili.clean_title('<em class="keyword">Silence</em> Radio'),
                         "Silence Radio")

    def test_normalize_search_filters_and_cleans(self):
        raw = [
            {"bvid": "BV1jBCtzAEgK", "title": "<em class=\"keyword\">Silence</em>! Radio #078",
             "duration": "63:05", "play": 3113, "pic": "//i0.hdslb.com/a.jpg",
             "pubdate": 1700000000, "mid": 419578689},
            {"bvid": "BV1VRUczNEMA", "title": "别的UP", "duration": "33:14",
             "play": 1, "pic": "", "pubdate": 1, "mid": 508513515},
            {"bvid": "not-a-bvid", "title": "脏数据", "mid": 419578689},
        ]
        out = bili.normalize_search(raw)
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0]["title"], "Silence! Radio #078")
        self.assertEqual(out[0]["channel"], "其他")
        self.assertEqual(out[0]["seconds"], 3785)
        self.assertEqual(out[0]["pic"], "https://i0.hdslb.com/a.jpg")
        self.assertEqual(out[0]["mid"], 419578689)
        self.assertEqual(out[1]["bvid"], "BV1VRUczNEMA")


class TestCache(unittest.TestCase):
    def test_cache_path_uses_bvid_and_ext(self):
        p = bili.cache_path("BV1jBCtzAEgK")
        self.assertTrue(p.endswith(os.path.join("cache", "BV1jBCtzAEgK.m4a")))

    def test_cache_path_rejects_unsafe_bvid(self):
        with self.assertRaises(ValueError):
            bili.cache_path("../../evil")
        with self.assertRaises(ValueError):
            bili.cache_path("a/b")


class TestFfmpeg(unittest.TestCase):
    def test_ffmpeg_resolvable(self):
        # 本机装了 ffmpeg 就必须能解析出来，否则抽取音频会失败
        self.assertTrue(bili.ffmpeg_bin(), "未找到 ffmpeg，请先安装或设置 FFMPEG 环境变量")

    def test_build_ffmpeg_cmd_has_anti_hotlink_headers(self):
        cmd = bili.build_ffmpeg_cmd("https://example.com/a.mp4", "out.m4a")
        joined = " ".join(cmd)
        self.assertIn("Referer", joined)
        self.assertIn("-vn", cmd)
        self.assertIn("-c:a", cmd)


if __name__ == "__main__":
    unittest.main(verbosity=2)
