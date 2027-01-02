# SPDX-License-Identifier: AGPL-3.0-only
import base64
import io
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import phototek


# A generated 12 x 8 gray JPEG with no EXIF or embedded thumbnail.
JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRof"
    "Hh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/wAALCAAIAAwBAREA/8QAFAAB"
    "AAAAAAAAAAAAAAAAAAAAAP/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AD//Z"
)


@unittest.skipUnless(shutil.which("exiftool"), "JPEG tests require ExifTool")
class JpegTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.card = Path(temp.name) / "card"
        self.card.mkdir()
        self.output = Path(temp.name) / "archive"

    def run_import(self, expected=0, **credits):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as errors:
            result = phototek.archive(self.card, self.output, {"trip": "Paris"}, **credits)
        self.assertEqual(result, expected, errors.getvalue())
        return (self.output / "index.html").read_text(encoding="utf-8")

    def test_camera_jpeg_orientation_credits_and_rebuild(self):
        source = self.card / "IMG_0001.JPG"
        source.write_bytes(JPEG)
        subprocess.run([
            "exiftool", "-overwrite_original", "-Model=NIKON Z 6",
            "-LensModel=NIKKOR Z 50mm f/1.8 S", "-Orientation#=6",
            "-DateTimeOriginal=2024:02:29 15:06:07", "-Artist=Camera artist", source,
        ], check=True, stdout=subprocess.DEVNULL)
        original = source.read_bytes()
        digest = phototek.sha256(source)
        path = f"2024/02/29/{digest[:16]}_IMG_0001.JPG"
        preview = f"previews/{digest}.jpg"

        sheet = self.run_import()
        self.assertIn(f'src="{path}"', sheet)
        self.assertNotIn("rotate(90deg)", sheet)
        self.assertIn("NIKON Z 6", sheet)
        self.assertIn("NIKKOR Z 50mm f/1.8 S", sheet)
        self.assertFalse((self.output / preview).exists())

        sheet = self.run_import(author="Fallback", license_text="CC BY-SA 4.0")
        self.assertIn(f'src="{preview}"', sheet)
        self.assertIn(f'download href="{path}"', sheet)
        self.assertIn("Camera artist · CC BY-SA 4.0", sheet)
        tags = phototek.read_tags(self.output / preview)
        self.assertEqual(tags["IFD0:Artist"], "Camera artist")
        self.assertEqual(tags["IFD0:Orientation"], 6)
        self.assertEqual(tags["XMP-xmpRights:UsageTerms"], "CC BY-SA 4.0")
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual((self.output / path).read_bytes(), original)

        (self.output / preview).unlink()
        self.assertEqual(self.run_import(), sheet)
        self.assertTrue((self.output / preview).is_file())
        self.assertEqual(phototek.archive(None, self.output, {}), 0)
        self.assertEqual((self.output / "index.html").read_text(encoding="utf-8"), sheet)
        with closing(sqlite3.connect(self.output / "metadata/cache.sqlite3")) as db:
            rows = db.execute("SELECT data FROM photos").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(json.loads(rows[0][0])["custom"], {"trip": "Paris"})

    def test_no_exif_uses_mtime_and_original_with_escaped_url(self):
        folder = self.card / "DCIM"
        folder.mkdir()
        source = folder / "test #1.JpEg"
        source.write_bytes(JPEG)
        stamp = datetime(2023, 10, 12, 14, 30).timestamp()
        os.utime(source, (stamp, stamp))
        sheet = self.run_import()
        digest = phototek.sha256(source)
        path = f"2023/10/12/{digest[:16]}_{source.name}"
        self.assertEqual((self.output / path).read_bytes(), JPEG)
        self.assertIn(f'src="{quote(path)}"', sheet)
        self.assertIn("Unknown camera", sheet)
        self.assertEqual(self.run_import(), sheet)

    def test_invalid_jpg_does_not_block_valid_jpeg(self):
        (self.card / "broken.jpg").write_bytes(b"not an image")
        (self.card / "good.jpeg").write_bytes(JPEG)
        sheet = self.run_import(expected=1, author="Photographer")
        self.assertEqual(sheet.count("<article>"), 1)
        self.assertIn("good.jpeg", sheet)
        self.assertNotIn("broken.jpg", sheet)
        preview = next((self.output / "previews").glob("*.jpg"))
        self.assertEqual(phototek.read_tags(preview)["IFD0:Artist"], "Photographer")

    @unittest.skipUnless(os.environ.get("PHOTOTEK_SAMPLES"), "see samples/README.md")
    def test_mixed_card_keeps_both_halves_of_a_raw_jpeg_pair(self):
        sample = Path(os.environ["PHOTOTEK_SAMPLES"]) / "L1000713.DNG"
        shutil.copyfile(sample, self.card / sample.name)
        (self.card / "L1000713.JPG").write_bytes(JPEG)
        sheet = self.run_import()
        self.assertEqual(sheet.count("<article>"), 2)
        self.assertIn("<h2>L1000713.JPG</h2>", sheet)
        self.assertIn("<h2>L1000713.DNG</h2>", sheet)
        self.assertEqual(self.run_import(), sheet)
