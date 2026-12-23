"""Fast tests for the real dependency graph and the cache failure paths."""
import json
import os
import shutil
import subprocess as sp
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import render as cm

EXAMPLE = json.loads((cm.HERE / "example.json").read_text(encoding="utf-8"))


class Graph(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.work = Path(tmp.name)
        cls.engine = cm.build(cls.work)
        records = cm.masks(EXAMPLE, "ja")
        cls.nodes = {k: cm.digest(v) for k, v in records.items()}
        (cls.work / "glyphs.bin").write_bytes(b"".join(records.values()))
        cls.plan = sp.check_output(["./night", "--plan"], cwd=cls.work, text=True)
        cls.base = cm.frame_keys(cls.plan, cls.engine, cls.nodes)

    def delta(self, data, lang="ja"):
        nodes = {k: cm.digest(v) for k, v in cm.masks(data, lang).items()}
        keys = cm.frame_keys(self.plan, self.engine, nodes)
        return cm.ranges(i for i, pair in enumerate(zip(self.base, keys)) if pair[0] != pair[1])

    def test_timing_and_derived_values(self):
        doc = deepcopy(EXAMPLE)
        doc["fixed_yen"] = 26000
        self.assertEqual(self.delta(doc), [[85, 247]])
        doc = deepcopy(EXAMPLE)
        doc["ja"]["status"][2] = "再確認"
        self.assertEqual(self.delta(doc), [[271, 383]])
        doc["ja"]["headline"] = "夜勤の報酬、変わった？"
        self.assertEqual(self.delta(doc), [[0, 83], [271, 383]])
        doc = deepcopy(EXAMPLE)
        doc["parking_yen"][1] = 1500
        self.assertEqual(self.delta(doc), [[106, 383]])
        doc = deepcopy(EXAMPLE)
        doc["ja"]["sign"] = "料金表示"
        self.assertEqual(self.delta(doc), [[0, 383]])

    def test_locale_and_build(self):
        doc = deepcopy(EXAMPLE)
        doc["en"]["headline"] = "A different headline"
        self.assertEqual(self.delta(doc), [])
        self.assertEqual(self.delta(doc, "en"), [[0, 383]])
        other = cm.frame_keys(self.plan, "another binary", self.nodes)
        self.assertTrue(all(a != b for a, b in zip(self.base, other)))

    def test_incomplete_plan_or_input(self):
        for bad in ("", self.plan[:-150], self.plan.replace("headline", "typo", 1),
                    self.plan.replace("headline", "headline headline", 1)):
            with self.assertRaises(ValueError):
                cm.frame_keys(bad, self.engine, self.nodes)
        for invalid in ({"parking_yen": [0, True, None, 0]}, {"fixed_yen": 500},
                        {"dates": ["02/31"] * 4}, {"maximum_yen": [1000, 32000]},
                        {"misspelled": "unknown"},
                        {"ja": {**EXAMPLE["ja"], "change": "{fee.__class__}"}}):
            with self.assertRaises(ValueError):
                cm.masks({**EXAMPLE, **invalid}, "ja")

    def test_binary_rejects_invalid_requests(self):
        with tempfile.TemporaryDirectory() as folder:
            binary = self.work / "night"
            (Path(folder) / "glyphs.bin").write_bytes(cm.masks(EXAMPLE, "ja")["brand"])
            for args in (["--plan"], ["--render", "0"], ["--render", "-1"],
                         ["--render", "384"], ["--render", "3", "3"], ["--render", "2", "1"]):
                proc = sp.run([binary, *args], cwd=folder, capture_output=True)
                self.assertIn(proc.returncode, (1, 2))
                self.assertEqual(proc.stdout, b"")

    def test_absolute_time_and_order(self):
        def run(threads, *ids):
            return sp.check_output(["./night", "--render", *map(str, ids)], cwd=self.work,
                                   env=dict(os.environ, OMP_NUM_THREADS=str(threads)))

        frames = (0, 83, 84, 107, 200, 287, 383)
        self.assertEqual(run(4, *frames), b"".join(run(1, i) for i in frames))

    def test_rejected_export_does_not_publish(self):
        def copy_build(work):
            shutil.copy(self.work / "night", work)
            return self.engine

        def fail_after_render(movie, produce):
            movie.write_bytes(b"broken output")
            produce(lambda i, rgb: None)
            raise RuntimeError("encoder failed")

        def fake_draw(work, indices, emit):
            emit(0, bytes(cm.SIZE))

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            dest = root / "old.mp4"
            dest.write_bytes(b"keep me")
            with patch.object(cm, "build", copy_build), patch.object(cm, "draw", fake_draw), \
                    patch.object(cm, "encode", fail_after_render), self.assertRaises(RuntimeError):
                cm.render(EXAMPLE, "ja", root, dest)
            self.assertEqual(dest.read_bytes(), b"keep me")
            self.assertEqual(list((root / "night-v1" / "ja").iterdir()), [])


class Cache(unittest.TestCase):
    def test_key_binding_and_corruption(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(cm, "SIZE", 3):
            file = Path(folder) / "000.rgb"
            key = bytes(32)
            payload = key + cm.checksum(key, b"RGB") + b"RGB"
            file.write_bytes(payload)
            self.assertEqual(cm.cached(file, key), b"RGB")
            self.assertIsNone(cm.cached(file, b"Z" * 32))
            for broken in (payload[:-1], payload + b"x", payload[:-1] + b"b"):
                file.write_bytes(broken)
                self.assertIsNone(cm.cached(file, key))

    def test_index_is_only_a_hint(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "index.json").write_text("malformed")
            self.assertIsNone(cm.changes(root, {}, "engine")["changed_nodes"])


if __name__ == "__main__":
    unittest.main()
