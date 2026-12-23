"""Opt-in full-resolution integration test. Run: python3 cm/test_integration.py"""
import json
import os
import subprocess as sp
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from render import HERE, digest, render


@unittest.skipUnless(__name__ == "__main__", "run this file directly for the video test")
class CaseStudy(unittest.TestCase):
    def test_revisions(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            data = json.loads((HERE / "example.json").read_text(encoding="utf-8"))
            movie = root / "edit.mp4"
            clean = root / "full.mp4"
            cache = root / "night-v1" / "ja"

            def edit(expected, nodes):
                result = render(data, "ja", root, movie)
                print("redraw", result["redraw"], result["ranges"], result["changed_nodes"], flush=True)
                self.assertEqual(result["ranges"], expected)
                self.assertEqual(result["changed_nodes"], nodes)
                return result["rgb_sha256"]

            def compare(hashes):
                # Independent all-frame run, no cache reads, different thread count.
                with patch.dict(os.environ, OMP_NUM_THREADS="2"):
                    reference = render(data, "ja", root, clean, full=True)
                self.assertEqual(hashes, reference["rgb_sha256"])
                self.assertEqual(digest(movie.read_bytes()), digest(clean.read_bytes()))

            original = edit([[0, 383]], None)
            data["en"]["headline"] = "Only English changed"
            self.assertEqual(edit([], []), original)

            data["ja"]["headline"] = "夜勤の報酬、変わった？"
            title = edit([[0, 83]], ["headline"])
            self.assertEqual(title[84:], original[84:])
            self.assertNotEqual(title[83], original[83])
            compare(title)

            data["parking_yen"][1] = 1500
            paid = edit([[106, 383]], ["change", "f1", "fee1", "takehome"])
            self.assertEqual(title[:106], paid[:106])
            for i in (120, 192, 308):
                self.assertNotEqual(title[i], paid[i])
            compare(paid)

            with (cache / "003.rgb").open("r+b") as stream:
                stream.seek(12345)
                value = stream.read(1)[0]
                stream.seek(12345)
                stream.write(bytes([value ^ 1]))
            (cache / "278.rgb").write_bytes(b"truncated")
            expected = [[3, 3], [278, 278]]
            self.assertEqual(render(data, "ja", root, None, plan=True)["ranges"], expected)
            # Two clients contend for the same damaged cache. Only one should draw.
            doc = root / "edit.json"
            doc.write_text(json.dumps(data))
            args = [sys.executable, str(HERE / "render.py"), "--input", str(doc),
                    "--cache", str(root), "--output", str(movie)]
            clients = [sp.Popen(args, stdout=sp.PIPE) for _ in range(2)]
            reports = []
            for client in clients:
                out, _ = client.communicate(timeout=180)
                self.assertEqual(client.returncode, 0)
                reports.append(json.loads(out))
            self.assertEqual(sorted(r["ranges"] for r in reports), [[], expected])
            self.assertEqual(reports[0]["sequence_id"], reports[1]["sequence_id"])
            self.assertEqual(json.loads((cache / "index.json").read_text())["rgb_sha256"], paid)
            self.assertEqual(digest(movie.read_bytes()), digest(clean.read_bytes()))
            print("Concurrent repair and clean reference match", flush=True)


if __name__ == "__main__":
    unittest.main()
