# SPDX-License-Identifier: AGPL-3.0-only
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from extensions import slideshow


class SlideshowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "my archive"
        (self.root / "metadata").mkdir(parents=True)
        (self.root / "previews").mkdir()

    def photo(self, number, name, taken="2025-01-01T10:00:00", *, preview=True, **fields):
        digest = f"{number:064x}"
        original = f"{taken[:10].replace('-', '/')}/{digest[:16]}_{name}"
        kind = "DNG" if name.endswith(".DNG") else "JPEG"
        if preview:
            (self.root / "previews" / f"{digest}.jpg").touch()
        if kind == "JPEG":
            path = self.root / original
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        photo = dict(sha256=digest, filename=name, taken_at=taken, original=original,
                     tags={"File:FileType": kind}, author="", license="", custom={})
        photo.update(fields)
        sidecar = self.root / "metadata" / f"{digest}.json"
        sidecar.write_text(json.dumps(photo), encoding="utf-8")
        return sidecar

    def select(self, *args):
        return slideshow.select_slides(slideshow.parse_args([str(self.root), *args]))

    def test_extensions_are_discovered_without_importing_them(self):
        commands = self.root.parent / "extensions"
        commands.mkdir()
        shutil.copy(Path(slideshow.__file__).with_name("__main__.py"), commands)
        (commands / "other.py").write_text("raise SystemExit(99)")
        (commands / "_private.py").write_text("raise SystemExit(99)")
        (commands / "example.py").write_text("import sys\nprint(*sys.argv[1:], sep='\\n')")
        listing = subprocess.check_output([sys.executable, commands], text=True)
        self.assertIn("example", listing)
        self.assertIn("other", listing)
        self.assertNotIn("_private", listing)
        args = [str(self.root), "--option", "two words"]
        output = subprocess.check_output([sys.executable, commands, "example", *args], text=True)
        self.assertEqual(output.splitlines(), args)

    def test_listing_works_with_just_the_script_and_an_archive(self):
        self.photo(1, "late.DNG", "2025-02-01T00:00:00")
        self.photo(2, "early.DNG")
        script = shutil.copy(slideshow.__file__, self.root.parent)
        # The launcher must never discover commands inside the archive.
        (self.root / "slideshow.py").write_text("raise SystemExit(99)")

        def snapshot():
            return {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

        before = snapshot()
        for command in ([script], [Path(slideshow.__file__).parent, "slideshow"]):
            result = subprocess.run([sys.executable, "-S", *command, self.root, "--list"],
                                    cwd=self.root, capture_output=True, text=True, check=True)
            self.assertEqual([line.split("\t")[1] for line in result.stdout.splitlines()],
                             ["early.DNG", "late.DNG"])
        self.assertEqual(before, snapshot())

    def test_filters_combine_and_include_both_dates(self):
        tags = {"IFD0:Model": "Leica M11", "ExifIFD:Copy1:LensModel": "Summicron 50",
                "IFD0:Orientation": 6}
        fields = dict(tags=tags, author="Zoë", license="CC BY-SA 4.0", custom={"city": "Liège", "trip": "1"})
        self.photo(1, "start.DNG", **fields)
        self.photo(2, "end.DNG", "2025-01-31T23:59:59", **fields)
        self.photo(3, "after.DNG", "2025-02-01T00:00:00", **fields)
        self.photo(4, "before.DNG", "2024-12-31T23:59:59", **fields)
        slides = self.select("--from", "2025-01-01", "--to", "2025-01-31", "--camera", "m11",
                             "--lens", "CRON", "--author", "ZOË", "--meta", "city=Liège", "--meta", "trip=1")
        self.assertEqual([s.filename for s in slides], ["start.DNG", "end.DNG"])
        self.assertEqual(slides[0].orientation, 6)
        self.assertEqual(slides[0].credit, "Zoë · CC BY-SA 4.0")
        for options in (("--camera", "M10"), ("--lens", "35"), ("--author", "Ana"),
                        ("--meta", "city=Liège", "--meta", "trip=2"), ("--meta", "city=liège")):
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, "no displayable"):
                self.select(*options)

    def test_shuffle_before_limit(self):
        self.photo(1, "first.DNG")
        self.photo(2, "second.DNG")
        self.assertEqual(self.select("--limit", "1")[0].filename, "first.DNG")
        with patch.object(slideshow.random, "shuffle", side_effect=lambda items: items.sort(
                key=lambda s: s.filename, reverse=True)):
            self.assertEqual([s.filename for s in self.select("--shuffle", "--limit", "1")], ["second.DNG"])

    def test_jpeg_fallback_and_credited_preview(self):
        self.photo(1, "a.JpEg", preview=False)
        self.photo(2, "b.JPG")
        first, second = self.select()
        self.assertEqual(first.path, self.root / "2025/01/01/0000000000000000_a.JpEg")
        self.assertEqual(second.path, self.root / "previews" / f"{2:064x}.jpg")

    def test_bad_records_and_outside_paths_are_skipped(self):
        self.photo(1, "good.DNG")
        self.photo(2, "missing.DNG", preview=False)
        self.photo(3, "mismatch.DNG", sha256="wrong")
        self.photo(4, "invalid.DNG").write_text("{")
        outside = self.root.parent / "outside.jpg"
        outside.touch()
        self.photo(5, "absolute.jpg", preview=False, original=str(outside))
        self.photo(6, "relative.jpg", preview=False, original="../outside.jpg")
        self.photo(7, "link.DNG", preview=False)
        (self.root / "previews" / f"{7:064x}.jpg").symlink_to(outside)
        (self.root / "metadata" / "unrelated.json").write_text("{}")
        with redirect_stderr(io.StringIO()) as errors:
            self.assertEqual([s.filename for s in self.select()], ["good.DNG"])
        self.assertEqual(errors.getvalue().count("Skipping"), 6)

    def test_invalid_options(self):
        for options in ([], ["--interval", "0"], ["--limit", "-1"], ["--meta", "abc"],
                        ["--from", "2025-01-01", "--to", "2024-01-01"]):
            with self.subTest(options=options), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                slideshow.parse_args(["archive", *options] if options else [])

    def test_monitor_selection(self):
        self.assertEqual(slideshow.monitor_index("primary", 3, 1), 1)
        self.assertEqual(slideshow.monitor_index("external", 3, 1), 0)
        self.assertEqual(slideshow.monitor_index("2", 3, 1), 2)
        for option in ("external", "1", "-1", "unknown"):
            self.assertIsNone(slideshow.monitor_index(option, 1, 0))
