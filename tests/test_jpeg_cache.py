# SPDX-License-Identifier: AGPL-3.0-only
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import ANY, patch

import phototek
from extensions import slideshow
from tests.test_jpeg import JPEG


class JpegCacheTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "archive"
        self.card = Path(temp.name) / "card"
        self.card.mkdir()
        self.raw = self.card / "photo.DNG"
        self.raw.write_bytes(b"raw data")
        self.digest = phototek.sha256(self.raw)
        self.sidecar = self.root / "metadata" / f"{self.digest}.json"
        self.preview = self.root / "previews" / f"{self.digest}.jpg"
        self.cached = self.root / "jpeg-cache" / f"{self.digest}.jpg"
        self.tags = {"File:FileType": "DNG", "IFD0:Model": "LEICA M MONOCHROM (Typ 246)",
                     "IFD0:Orientation": 6}
        self.enterContext(patch("phototek.shutil.which", return_value="exiftool"))
        self.enterContext(patch("phototek.read_tags", return_value=self.tags))
        self.render = self.enterContext(patch("phototek.render_jpeg", return_value=(JPEG, 12, 8)))

    def run_cli(self, *args, expected=0):
        with (patch.object(sys, "argv", ["phototek", *map(str, args)]),
              redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err):
            result = phototek.main()
        self.assertEqual(result, expected, err.getvalue())
        return out.getvalue() + err.getvalue()

    def photo(self):
        return json.loads(self.sidecar.read_bytes())

    def slide(self):
        return slideshow.select_slides(slideshow.parse_args([str(self.root)]))[0]

    def test_typ_246_automatic_render_and_resume(self):
        self.run_cli(self.card, self.root, "--meta", "city=Brussels")
        record = self.photo()
        self.render.assert_called_once_with(self.root / record["original"], ANY, phototek.JpegCache())
        self.assertEqual(record["custom"], {"city": "Brussels"})
        self.assertEqual(record["tags"], self.tags)
        self.assertEqual(self.cached.read_bytes(), JPEG)
        self.assertEqual(record["jpeg_cache"], {
            "path": f"jpeg-cache/{self.digest}.jpg", "width": 12, "height": 8,
            "max_size": 3840, "quality": 92, "bytes": len(JPEG),
        })
        with closing(sqlite3.connect(self.root / "metadata/cache.sqlite3")) as db:
            self.assertEqual(json.loads(db.execute("SELECT data FROM photos").fetchone()[0]), record)
        self.assertIn(f'src="jpeg-cache/{self.digest}.jpg"', (self.root / "index.html").read_text())
        self.assertFalse(self.preview.exists())
        self.assertEqual((self.slide().path, self.slide().orientation), (self.cached, 1))
        with patch("phototek.sha256", side_effect=AssertionError("rehashed unchanged file")):
            self.assertIn("skipped 1 unchanged", self.run_cli(self.card, self.root))
        self.render.assert_called_once()
        self.cached.unlink()
        self.assertIn("skipped 1 unchanged", self.run_cli(self.card, self.root))
        self.assertEqual(self.render.call_count, 2)
        self.assertTrue(self.cached.exists())

    def test_model_matching(self):
        for tags in ({"IFD0:UniqueCameraModel": "Leica M Monochrom (Typ 246)"},
                     {"IFD0:Model": "M MONOCHROME (Type 246)"},
                     {"IFD0:Make": "LEICA CAMERA AG", "IFD0:Model": "Typ 246"}):
            self.assertTrue(phototek.is_typ_246(tags))
        for model in ("LEICA M11 Monochrom", "LEICA M (Typ 240)", "Leica 1246", "Other 246"):
            self.assertFalse(phototek.is_typ_246({"IFD0:Model": model}))

    def test_auto_cache_is_scoped_to_the_card_and_respects_custom_settings(self):
        self.run_cli(self.card, self.root, "--no-jpeg-cache")
        other = self.card.parent / "other"
        other.mkdir()
        (other / "other.DNG").write_bytes(b"second photo")
        self.run_cli(other, self.root)
        self.assertFalse(self.cached.exists())
        self.run_cli("--jpeg-cache", self.root, "--camera", "246", "--jpeg-size", "4096")
        self.render.reset_mock()
        self.run_cli(self.card, self.root)
        self.render.assert_not_called()
        self.assertEqual(self.photo()["jpeg_cache"]["max_size"], 4096)

    def test_automatic_decode_failure_keeps_completed_import(self):
        self.render.side_effect = ValueError("decode failure")
        log = self.run_cli(self.card, self.root)
        self.assertIn("JPEG cache failed: decode failure", log)
        self.assertIn("Processed 1, skipped 0 unchanged, failed 0.", log)
        self.assertFalse(self.cached.exists())
        self.assertNotIn("jpeg_cache", self.photo())
        self.render.side_effect = None
        self.assertIn("skipped 1 unchanged", self.run_cli(self.card, self.root))
        self.assertTrue(self.cached.is_file())

    def test_optional_renderer_and_automatic_retry(self):
        self.run_cli(self.card, self.root, "--no-jpeg-cache")
        self.render.assert_not_called()
        self.preview.write_bytes(JPEG)
        self.render.side_effect = ImportError("rawpy")
        self.assertIn("pip install rawpy Pillow", self.run_cli(self.card, self.root))
        self.assertNotIn("jpeg_cache", self.photo())
        self.assertEqual(self.slide().path, self.preview)
        self.render.side_effect = None
        self.assertIn("skipped 1 unchanged", self.run_cli(self.card, self.root))
        self.assertEqual(self.slide().path, self.cached)
        self.assertEqual(self.preview.read_bytes(), JPEG)

    def test_archive_only_settings_force_and_failure(self):
        self.tags["IFD0:Model"] = "LEICA M11 Monochrom"
        self.run_cli(self.card, self.root)
        self.card.rename(self.card.with_name("unmounted"))
        self.run_cli("--jpeg-cache", self.root, "--camera", "246")
        self.render.assert_not_called()
        cmd = ("--jpeg-cache", self.root, "--camera", "m11", "--jpeg-size", "0")
        self.run_cli(*cmd)
        self.assertEqual(self.photo()["jpeg_cache"]["max_size"], 0)
        self.assertIn("skipped 1 cached", self.run_cli(*cmd))
        self.run_cli(*cmd, "--force")
        self.assertEqual(self.render.call_count, 2)
        self.run_cli(*cmd, "--jpeg-quality", "95")
        self.assertEqual(self.photo()["jpeg_cache"]["quality"], 95)
        self.assertEqual(self.render.call_count, 3)
        before = self.sidecar.read_bytes()
        self.render.side_effect = ValueError("decode failure")
        self.assertIn("decode failure", self.run_cli(*cmd, expected=1))
        self.assertEqual(self.sidecar.read_bytes(), before)
        self.assertEqual(self.cached.read_bytes(), JPEG)
        (self.root / self.photo()["original"]).write_bytes(b"changed")
        self.assertIn("SHA-256", self.run_cli(*cmd, "--force", expected=1))
        self.assertEqual(self.render.call_count, 4)

    def test_missing_truncated_or_unsafe_cache_uses_the_embedded_preview(self):
        self.run_cli(self.card, self.root)
        self.preview.write_bytes(JPEG)
        self.cached.write_bytes(JPEG[:10])
        self.assertEqual(self.slide().path, self.preview)
        self.assertEqual(self.slide().orientation, 6)
        self.run_cli("--rebuild", self.root)
        self.assertIn(f'src="previews/{self.digest}.jpg"', (self.root / "index.html").read_text())
        self.run_cli("--jpeg-cache", self.root)
        self.assertEqual(self.slide().path, self.cached)
        outside = self.root.parent / "outside.jpg"
        self.cached.rename(outside)
        self.cached.symlink_to(outside)
        self.assertEqual(self.slide().path, self.preview)
        self.assertEqual(phototek.sheet_entry(self.photo(), self.root)["rotation"], 90)
        record = self.photo()
        record["jpeg_cache"]["path"] = "../outside.jpg"
        self.sidecar.write_text(json.dumps(record))
        self.assertEqual(self.slide().path, self.preview)
        self.assertIsNone(phototek.cached_jpeg(self.root, record))

    def test_invalid_args(self):
        for args in (("--jpeg-cache", self.root, "--jpeg-quality", "101"),
                     ("--jpeg-cache", self.root, "--jpeg-size", "-1"),
                     ("--rebuild", self.root, "--camera", "246"),
                     ("--jpeg-cache", self.root, "--no-jpeg-cache")):
            with self.subTest(args=args), self.assertRaises(SystemExit) as exc:
                self.run_cli(*args)
            self.assertEqual(exc.exception.code, 2)


@unittest.skipUnless(os.environ.get("PHOTOTEK_SAMPLES") and find_spec("rawpy") and find_spec("PIL"),
                     "requires Leica samples, rawpy and Pillow")
class RawDevelopmentTests(unittest.TestCase):
    def test_render_monochrome_sensor_and_embed_credits(self):
        from PIL import Image

        source = Path(os.environ["PHOTOTEK_SAMPLES"]) / "L1000713.DNG"
        digest = phototek.sha256(source)
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()):
            card, root = Path(temp) / "card", Path(temp) / "archive"
            card.mkdir()
            shutil.copyfile(source, card / source.name)
            self.assertEqual(phototek.archive(card, root, {}, "Alexandre Dulaunoy", "CC BY-SA 4.0"), 0)
            self.assertFalse((root / "jpeg-cache").exists())
            preview = root / "previews" / f"{digest}.jpg"
            saved = preview.read_bytes()
            # Rendering must work without the card or the camera JPEG.
            card.rename(card.with_name("removed"))
            preview.unlink()
            self.assertEqual(phototek.archive(None, root, {}, jpeg_cache=phototek.JpegCache()), 0)
            photo = json.loads((root / "metadata" / f"{digest}.json").read_bytes())
            self.assertEqual(phototek.sha256(root / photo["original"]), digest)
            path = root / photo["jpeg_cache"]["path"]
            with Image.open(path) as image, Image.open(io.BytesIO(saved)) as embedded:
                image.load()
                self.assertEqual(image.format, "JPEG")
                self.assertEqual(image.width, 3840)
                self.assertGreater(image.width, embedded.width)
                self.assertEqual(image.size, (photo["jpeg_cache"]["width"], photo["jpeg_cache"]["height"]))
                self.assertLess(image.convert("L").getextrema()[0], 100)
                self.assertGreater(image.convert("L").getextrema()[1], 200)
            tags = phototek.read_tags(path)
            self.assertEqual(tags["IFD0:Artist"], "Alexandre Dulaunoy")
            self.assertEqual(tags["XMP-xmpRights:UsageTerms"], "CC BY-SA 4.0")
