# -*- coding: utf-8 -*-
"""音频分片工具回归测试：重切失败保留原文件，faststart 判断与临时文件。"""
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import faststart     # noqa: E402
import resplit_audio  # noqa: E402


def read(path):
    with open(path, "rb") as f:
        return f.read()


def atoms(path):
    out = []
    with open(path, "rb") as f:
        data = f.read()
    pos = 0
    while pos + 8 <= len(data):
        size, kind = struct.unpack(">I4s", data[pos:pos + 8])
        out.append(kind)
        if size < 8:
            break
        pos += size
    return out


def box(kind, payload=b"", extended=False):
    if extended:
        return struct.pack(">I4sQ", 1, kind, 16 + len(payload)) + payload
    return struct.pack(">I4s", 8 + len(payload), kind) + payload


class TestAudioTools(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which("ffmpeg"):
            raise unittest.SkipTest("没有 ffmpeg")
        cls.src_tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.src_tmp.cleanup)
        cls.sample = os.path.join(cls.src_tmp.name, "sample.m4a")
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
             "-c:a", "aac", "-b:a", "64k", cls.sample],
            check=True, capture_output=True)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dist = os.path.join(tmp.name, "dist")
        self.audio = os.path.join(self.dist, "audio")
        self.bvid = "BV0000000001"
        self.dir = os.path.join(self.audio, self.bvid)
        os.makedirs(self.dir)
        self.part = os.path.join(self.dir, "p000.m4a")
        shutil.copy2(self.sample, self.part)
        self.original = read(self.part)
        self.sys_tmp = os.path.join(tmp.name, "system-temp")
        os.mkdir(self.sys_tmp)
        for target, name, value in (
                (resplit_audio, "DIST", self.dist),
                (resplit_audio, "AUDIO_DIR", self.audio),
                (resplit_audio, "SEG", 1),
                (tempfile, "tempdir", self.sys_tmp)):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def assert_original_intact(self):
        self.assertEqual(os.listdir(self.dir), ["p000.m4a"])
        self.assertEqual(read(self.part), self.original)
        self.assertEqual(os.listdir(self.dist), ["audio"])

    def assert_faststart(self, path):
        order = atoms(path)
        self.assertLess(order.index(b"moov"), order.index(b"mdat"))

    def test_resplit_success(self):
        parts = resplit_audio.resplit_bvid(self.bvid)
        self.assertGreater(len(parts), 1)
        self.assertEqual(sorted(os.listdir(self.dir)), [p["file"] for p in parts])
        self.assertAlmostEqual(sum(p["dur"] for p in parts), 4, delta=1)
        for p in parts:
            self.assert_faststart(os.path.join(self.dir, p["file"]))
        self.assertEqual(os.listdir(self.dist), ["audio"])

    def test_resplit_duration_mismatch_keeps_original(self):
        real_probe = resplit_audio.probe

        def probe(path):
            if os.path.basename(path).startswith("p") and not (
                    path == self.part and read(path) == self.original):
                return 0.1
            return real_probe(path)

        with mock.patch.object(resplit_audio, "probe", probe):
            with self.assertRaisesRegex(RuntimeError, "时长不守恒"):
                resplit_audio.resplit_bvid(self.bvid)
        self.assert_original_intact()

    def test_resplit_remux_failure_keeps_original(self):
        with mock.patch.object(faststart, "moov_first", return_value=False),                 mock.patch.object(faststart, "remux", side_effect=RuntimeError("remux failed")):
            with self.assertRaisesRegex(RuntimeError, "remux failed"):
                resplit_audio.resplit_bvid(self.bvid)
        self.assert_original_intact()

    def test_moov_detection_follows_box_order(self):
        ftyp = box(b"ftyp", b"M4A ")
        cases = [
            (ftyp + box(b"moov") + box(b"mdat", b"audio"), True),
            (ftyp + box(b"mdat", b"audio") + box(b"moov"), False),
            (ftyp + box(b"mdat", b"xxmoovxx") + box(b"moov"), False),
            (ftyp + box(b"free", b"x" * 300000) + box(b"moov") + box(b"mdat"), True),
            (ftyp + box(b"mdat", b"audio", extended=True) + box(b"moov"), False),
            (ftyp + box(b"free", b"audio", extended=True) + box(b"moov") + box(b"mdat"), True),
            (b"", False),
            (ftyp + struct.pack(">I4s", 4, b"free"), False),
            (ftyp + struct.pack(">I4s", 1000, b"moov"), False),
        ]
        path = os.path.join(self.dist, "check.m4a")
        self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
        for i, (data, expected) in enumerate(cases):
            with self.subTest(case=i):
                with open(path, "wb") as f:
                    f.write(data)
                self.assertEqual(faststart.moov_first(path), expected)

    def test_faststart_independent_of_system_temp_filesystem(self):
        order = atoms(self.part)
        self.assertLess(order.index(b"mdat"), order.index(b"moov"))
        real_replace = os.replace

        def replace(src, dst):
            if os.path.dirname(os.path.abspath(src)) == self.sys_tmp:
                raise OSError(18, "Invalid cross-device link")
            return real_replace(src, dst)

        with mock.patch.object(faststart.os, "replace", side_effect=replace):
            faststart.remux(self.part)
        self.assert_faststart(self.part)
        self.assertEqual(os.listdir(self.dir), ["p000.m4a"])

    def test_faststart_overlapping_calls_use_separate_files(self):
        second = os.path.join(self.dir, "p001.m4a")
        shutil.copy2(self.sample, second)
        real_run = subprocess.run
        outputs = []

        # 排除跨文件系统因素，只验证两次重封装不会互相覆盖临时文件
        def replace(src, dst):
            data = read(src)
            with open(dst, "wb") as f:
                f.write(data)
            os.remove(src)

        def run(cmd, **kw):
            outputs.append(cmd[-1])
            result = real_run(cmd, **kw)
            if len(outputs) == 1:
                faststart.remux(second)
            return result

        with mock.patch.object(faststart.subprocess, "run", side_effect=run), \
                mock.patch.object(faststart.os, "replace", side_effect=replace):
            faststart.remux(self.part)
        self.assertEqual(len(outputs), 2)
        self.assertNotEqual(outputs[0], outputs[1])
        self.assert_faststart(self.part)
        self.assert_faststart(second)
        self.assertEqual(sorted(os.listdir(self.dir)), ["p000.m4a", "p001.m4a"])

    def test_faststart_preserves_permissions(self):
        if os.name == "nt":
            self.skipTest("仅检查 POSIX 权限")
        os.chmod(self.part, 0o644)
        faststart.remux(self.part)
        self.assertEqual(os.stat(self.part).st_mode & 0o777, 0o644)

    def test_resplit_replacement_failure_restores_original(self):
        real_replace = os.replace
        failed = []

        def replace(src, dst):
            if (not failed and os.path.basename(os.path.dirname(src)) == "staged"
                    and os.path.basename(src) == "p001.m4a"):
                failed.append(True)
                raise OSError("replace failed")
            return real_replace(src, dst)

        with mock.patch.object(resplit_audio.os, "replace", side_effect=replace):
            with self.assertRaisesRegex(OSError, "replace failed"):
                resplit_audio.resplit_bvid(self.bvid)
        self.assert_original_intact()

    def test_faststart_failure_keeps_original_and_cleans_temp(self):
        seen = []

        def run(cmd, **kw):
            seen.append(cmd[-1])
            with open(cmd[-1], "wb") as f:
                f.write(b"partial")
            return subprocess.CompletedProcess(cmd, 1, "", "failed")

        with mock.patch.object(faststart.subprocess, "run", side_effect=run):
            with self.assertRaisesRegex(RuntimeError, "ffmpeg 失败"):
                faststart.remux(self.part)
        self.assertEqual(read(self.part), self.original)
        self.assertTrue(seen)
        self.assertFalse(os.path.exists(seen[0]))
        self.assertEqual(os.listdir(self.dir), ["p000.m4a"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
