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
from struct import pack
from urllib.parse import quote

import phototek


# A generated 12 x 8 gray JPEG with no EXIF or embedded thumbnail.
JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRof"
    "Hh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/wAALCAAIAAwBAREA/8QAFAAB"
    "AAAAAAAAAAAAAAAAAAAAAP/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AD//Z"
)


def jpeg_with_ifd(directory):
    """Insert a little-endian EXIF directory after the JPEG start marker."""
    app1 = b"Exif\0\0II*\0" + pack("<I", 8) + directory
    return JPEG[:2] + b"\xff\xe1" + pack(">H", len(app1) + 2) + app1 + JPEG[2:]


def leica_with_bad_makernotes():
    # Leica S2 and M cameras can store MakerNotes in a trailer after the JPEG.
    # Tag 0x0301 (UnknownBlock) points beyond the file. IFD0 is out of order.
    notes = b"LEICA\0\x02\xff" + pack("<HHHIII", 1, 0x0301, 7, 8, 99999, 0)
    make = b"Leica Camera AG\0"
    # TIFF offsets after IFD0 (4 entries) and ExifIFD (1 entry) are 62 and 80.
    trailer = 80 + len(make) + len(JPEG) - 2
    directory = (
        pack("<H", 4)
        + pack("<HHII", 0x0112, 3, 1, 6)  # Orientation
        + pack("<HHII", 0x010f, 2, len(make), 80)
        + pack("<HHI4s", 0x0110, 2, 3, b"S2")
        + pack("<HHIII", 0x8769, 4, 1, 62, 0)  # ExifIFD
        + pack("<HHHIII", 1, 0x927c, 7, len(notes), trailer, 0)  # MakerNote
        + make
    )
    return jpeg_with_ifd(directory) + notes


@unittest.skipUnless(shutil.which("exiftool"), "JPEG tests require ExifTool")
class JpegTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.card = Path(temp.name) / "card"
        self.card.mkdir()
        self.output = Path(temp.name) / "archive"

    def run_import(self, expected=0, **credits):
        with redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as errors:
            result = phototek.archive(self.card, self.output, {"trip": "Paris"}, **credits)
        self.assertEqual(result, expected, errors.getvalue())
        self.summary = output.getvalue().splitlines()[-1]
        return (self.output / "index.html").read_text(encoding="utf-8")

    def test_leica_makernotes_allow_credited_preview_and_resume(self):
        source = self.card / "L1001449.JPG"
        original = leica_with_bad_makernotes()
        source.write_bytes(original)
        digest = phototek.sha256(source)
        credits = dict(author="Photographer", license_text="CC BY-SA 4.0")
        sheet = self.run_import(**credits)
        self.assertEqual(self.summary, "Processed 1, skipped 0 unchanged, failed 0.")
        record = json.loads((self.output / "metadata" / f"{digest}.json").read_bytes())
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual((self.output / record["original"]).read_bytes(), original)
        self.assertNotIn("IFD0:Artist", record["tags"])
        self.assertEqual(record["author"], "Photographer")
        preview = f"previews/{digest}.jpg"
        self.assertIn(f'src="{preview}"', sheet)
        tags = phototek.read_tags(self.output / preview)
        self.assertEqual(tags["IFD0:Orientation"], 6)
        self.assertEqual(tags["IFD0:Artist"], "Photographer")
        self.assertEqual(tags["XMP-xmpRights:UsageTerms"], "CC BY-SA 4.0")
        self.run_import(**credits)
        self.assertEqual(self.summary, "Processed 0, skipped 1 unchanged, failed 0.")

    def test_non_minor_exif_write_error_still_fails(self):
        # A bad offset in IFD0 ImageDescription is a hard error, unlike MakerNotes.
        source = self.card / "broken.JPG"
        source.write_bytes(jpeg_with_ifd(pack("<HHHIII", 1, 0x010e, 2, 8, 99999, 0)))
        self.run_import(expected=1, author="Photographer")
        self.assertEqual(self.summary, "Processed 0, skipped 0 unchanged, failed 1.")
        self.assertFalse(any((self.output / "previews").iterdir()))
        self.assertFalse(any((self.output / "metadata").glob("*.json")))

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

    def test_repeated_checksum_prefixes_collapse_on_import(self):
        source = self.card / "IMG_0001.JpEg"
        source.write_bytes(JPEG)
        prefix = phototek.sha256(source)[:16] + "_"
        source.rename(self.card / f"{prefix.upper()}{prefix}{source.name}")

        sheet = self.run_import()
        archived, = self.output.rglob("*.JpEg")
        self.assertEqual(archived.name, prefix + source.name)
        self.assertEqual(archived.read_bytes(), JPEG)
        self.assertIn(f"<h2>{source.name}</h2>", sheet)
        self.assertIn(f'src="{archived.relative_to(self.output)}"', sheet)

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
    def test_mixed_card_only_pairs_matching_captures(self):
        sample = Path(os.environ["PHOTOTEK_SAMPLES"]) / "L1000713.DNG"
        shutil.copyfile(sample, self.card / sample.name)
        camera_jpeg = self.card / "L1000713.JPG"
        camera_jpeg.write_bytes(JPEG)
        sheet = self.run_import()
        self.assertEqual(sheet.count("<article>"), 2)
        self.assertIn("<h2>L1000713.JPG</h2>", sheet)
        self.assertIn("<h2>L1000713.DNG</h2>", sheet)
        self.assertEqual(self.run_import(), sheet)

        # A camera pair has the same capture time and camera model.
        with tempfile.TemporaryDirectory() as temp:
            self.output = Path(temp) / "paired"
            subprocess.run(["exiftool", "-overwrite_original", "-TagsFromFile", sample,
                            "-Model", "-DateTimeOriginal", camera_jpeg],
                           check=True, stdout=subprocess.DEVNULL)
            sheet = self.run_import()
            self.assertEqual(sheet.count("<article>"), 1)
            self.assertIn(f'src="previews/{phototek.sha256(sample)}.jpg"', sheet)
            for path in (sample, camera_jpeg):
                archived = f"2026/11/21/{phototek.sha256(path)[:16]}_{path.name}"
                self.assertIn(f'download href="{archived}"', sheet)
                self.assertEqual(phototek.sha256(self.output / archived), phototek.sha256(path))
            self.assertEqual(self.run_import(), sheet)
