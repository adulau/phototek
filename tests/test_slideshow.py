# SPDX-License-Identifier: AGPL-3.0-only
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from extensions import slideshow
from tests.test_jpeg import JPEG, jpeg_with_ifd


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

    def test_one_slide_uses_largest_version_and_its_orientation(self):
        digest = f"{1:064x}"
        cache = self.root / "jpeg-cache" / f"{digest}.jpg"
        cache.parent.mkdir()
        cache.write_bytes(JPEG)
        self.photo(1, "A.DNG", author="Alice", tags={
            "File:FileType": "DNG", "IFD0:Model": "Leica", "IFD0:Orientation": 6,
        }, jpeg_cache={"path": f"jpeg-cache/{digest}.jpg", "bytes": len(JPEG),
                       "width": 12, "height": 8})
        embedded = self.root / "previews" / f"{digest}.jpg"
        embedded.write_bytes(JPEG)
        self.photo(2, "a.JpEg", preview=False, tags={
            "File:FileType": "JPEG", "IFD0:Model": "LEICA", "IFD0:Orientation": 3,
            "File:ImageWidth": 4000, "File:ImageHeight": 3000,
        })
        slide, = self.select()
        self.assertEqual((slide.filename, slide.credit), ("A.DNG", "Alice"))
        self.assertEqual((slide.path.name, slide.orientation), ("0000000000000000_a.JpEg", 3))
        self.assertEqual((slide.fallback.path, slide.fallback.orientation), (cache, 1))
        self.assertEqual((slide.fallback.fallback.path, slide.fallback.fallback.orientation), (embedded, 6))

    def test_imported_cache_joins_its_dng_before_limit_and_shuffle(self):
        raw = self.photo(1, "A.DNG")
        self.photo(2, raw.stem + ".jpg", "2026-03-04T12:00:00", preview=False,
                   tags={"File:FileType": "JPEG", "File:ImageWidth": 3840, "File:ImageHeight": 2567})
        self.photo(3, "B.DNG", "2026-04-04T12:00:00")
        first, second = self.select("--limit", "2")
        self.assertEqual([first.filename, second.filename], ["A.DNG", "B.DNG"])
        self.assertTrue(first.path.name.endswith(raw.stem + ".jpg"))
        self.assertEqual(len(self.select("--shuffle")), 2)
        self.assertEqual([s.filename for s in self.select("--from", "2026-01-01")], ["B.DNG"])
        self.assertEqual(self.select("--to", "2025-01-01")[0].path, first.path)

    def test_preview_resolution_comes_from_jpeg_header_not_sensor(self):
        raw = self.photo(1, "A.DNG", tags={"File:FileType": "DNG",
                                          "File:ImageWidth": 6000, "File:ImageHeight": 4000})
        preview = self.root / "previews" / f"{raw.stem}.jpg"
        preview.write_bytes(JPEG)  # 12 x 8
        self.photo(2, "A.JPG", tags={"File:FileType": "JPEG", "File:ImageWidth": 10, "File:ImageHeight": 8})
        slide, = self.select()
        self.assertEqual(slide.path, preview)
        preview.write_bytes(JPEG[:10])
        slide, = self.select()
        self.assertEqual(slide.path, self.root / "previews" / f"{2:064x}.jpg")

    def test_camera_jpeg_can_supply_the_only_image_for_a_dng(self):
        self.photo(1, "0000000000000000_A.DNG", preview=False)
        self.photo(2, "A.JPG", preview=False)
        slide, = self.select()
        self.assertEqual(slide.filename, "0000000000000000_A.DNG")
        self.assertEqual(slide.path.name, "0000000000000000_A.JPG")

    def test_unrelated_files_with_the_same_number_stay_separate(self):
        def camera(model, serial):
            return {"IFD0:Model": model, "ExifIFD:SerialNumber": serial}

        self.photo(1, "A.DNG", tags=camera("M11", "123"))
        self.photo(2, "A.JPG", tags=camera("M11", "456"))
        self.photo(3, "A.JPG", tags=camera("M10", "123"))
        self.photo(4, "A.JPG", "2025-01-01T10:00:01", tags=camera("M11", "123"))
        self.assertEqual(len(self.select()), 4)

    def test_missing_dng_serial_does_not_join_conflicting_jpegs(self):
        self.photo(1, "A.DNG", tags={"IFD0:Model": "M11"})
        self.photo(2, "A.JPG", tags={"IFD0:Model": "M11", "ExifIFD:SerialNumber": "123"})
        self.photo(3, "A.JPG", tags={"IFD0:Model": "M11", "IFD0:CameraSerialNumber": "456"})
        slides = self.select()
        self.assertCountEqual([s.path.stem for s in slides], [f"{i:064x}" for i in (1, 2, 3)])
        self.assertTrue(all(s.fallback is None for s in slides))

        # With one known serial, both JPEGs can safely supply the same slide.
        self.photo(3, "A.JPG", tags={"IFD0:Model": "M11", "IFD0:CameraSerialNumber": "123"})
        slide, = self.select()
        self.assertEqual(slide.filename, "A.DNG")
        self.assertIsNotNone(slide.fallback.fallback)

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

    def kit_command(self, target, *options):
        return subprocess.run([sys.executable, "-S", Path(slideshow.__file__).parent, "slideshow",
                               self.root, "--pi-kit", target, *options],
                              text=True, capture_output=True, cwd=self.root.parent)

    def test_pi_kit_filters_pairs_and_plays_after_moving(self):
        tags = {"IFD0:Model": "Leica", "IFD0:Orientation": 6, "ExifIFD:LensModel": "Summicron",
                "EXIF:GPS": "private location", "ExifIFD:SerialNumber": "private camera"}
        fields = dict(tags=tags, custom={"edit": "Wall", "notes": "private notes"},
                      author="Zoë", license="CC BY-SA 4.0")
        raw = self.photo(1, "A.DNG", **fields, jpeg_cache={
            "path": f"jpeg-cache/{1:064x}.jpg", "bytes": len(JPEG), "width": 12, "height": 8})
        cache = self.root / "jpeg-cache" / f"{raw.stem}.jpg"
        cache.parent.mkdir()
        cache.write_bytes(JPEG)
        # Same resolution, different bytes. The rendered copy should win the tie.
        for n, name in [(2, "A.JPG"), (3, "B.DNG")]:
            record = self.photo(n, name, **fields)
            (self.root / "previews" / f"{record.stem}.jpg").write_bytes(JPEG + name.encode())
        self.photo(4, "private.DNG", tags=tags, author="Zoë")
        self.photo(5, "late.DNG", "2025-02-01T10:00:00", **fields)
        (self.root / "metadata/cache.sqlite3").write_bytes(b"private database")
        old = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        kit = self.root.parent / "Studio kit"
        result = self.kit_command(kit, "--camera", "LEICA", "--lens", "cron", "--author", "zoë",
                                  "--meta", "edit=Wall", "--to", "2025-01-31", "--interval", "8")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(old, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})
        self.assertEqual(sorted(p.read_bytes() for p in kit.rglob("*.jpg")), [JPEG, JPEG + b"B.DNG"])
        self.assertEqual({p.name for p in kit.rglob("*.json")}, {"playlist.json"})
        self.assertFalse(any(p.suffix.lower() in (".dng", ".sqlite3", ".html") for p in kit.rglob("*")))
        playlist = (kit / "show/playlist.json").read_text()
        self.assertNotIn("private", playlist)
        self.assertNotIn(str(self.root), playlist)
        self.assertEqual((kit / "play.sh").read_bytes(),
                         (Path(slideshow.__file__).parents[1] / "manual/raspberry-pi/play.sh").read_bytes())
        self.assertFalse((kit / "fonts").exists())

        self.root.rename(self.root.parent / "offline")
        moved = kit.rename(self.root.parent / "On the Pi")
        frames = subprocess.check_output(["sh", moved / "play.sh", "--list"], cwd=moved.parent,
                                         text=True, stderr=subprocess.PIPE)
        self.assertEqual(frames, (moved / "frames.txt").read_text())
        self.assertEqual([line.split("\t")[1] for line in frames.splitlines()], ["A.DNG", "B.DNG"])
        first, second = slideshow.select_slides(slideshow.parse_args([str(moved / "show")]))
        self.assertEqual((first.orientation, second.orientation), (1, 6))
        self.assertEqual(second.credit, "Zoë · CC BY-SA 4.0")

    def test_steidl_folder_and_zip_carry_the_manual_fonts_and_license(self):
        record = self.photo(1, "A.DNG", author="Zoë")
        (self.root / "previews" / f"{record.stem}.jpg").write_bytes(JPEG)
        fonts = Path(slideshow.__file__).parents[1] / "manual" / "fonts"
        files = {name: (fonts / name).read_bytes()
                 for name in ("Lexend-Regular.ttf", "Literata-Regular.ttf", "OFL.txt")}
        folder = self.root.parent / "Gallery on USB"
        packed = self.root.parent / "Away.zip"
        for target in (folder, packed):
            result = self.kit_command(target, "--theme", "steidl", "--captions")
            self.assertEqual(result.returncode, 0, result.stderr)
        with zipfile.ZipFile(packed) as archive:
            archive.extractall(self.root.parent)
        self.root.rename(self.root.parent / "offline")
        for kit in (folder, self.root.parent / "Gallery"):
            self.assertEqual({p.name: p.read_bytes() for p in (kit / "fonts").iterdir()}, files)
            self.assertIn("--theme steidl", (kit / "play.sh").read_text())
            self.assertIn("--captions", (kit / "play.sh").read_text())
            self.assertIn("fonts/OFL.txt", (kit / "README.txt").read_text())
            frames = subprocess.check_output(["sh", kit / "play.sh", "--list"], stderr=subprocess.PIPE)
            self.assertEqual(frames, (kit / "frames.txt").read_bytes())

    def test_standalone_steidl_lists_without_fonts_and_fails_export_cleanly(self):
        record = self.photo(1, "A.DNG")
        (self.root / "previews" / f"{record.stem}.jpg").write_bytes(JPEG)
        script = shutil.copy(slideshow.__file__, self.root.parent)
        command = [sys.executable, "-S", script, self.root, "--theme", "steidl"]
        self.assertIn("A.DNG", subprocess.check_output([*command, "--list"], text=True))
        target = self.root.parent / "Away.zip"
        result = subprocess.run([*command, "--pi-kit", target], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn("manual/fonts/", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertFalse(target.exists())

    def test_pi_kit_measures_jpegs_and_ignores_stale_dimensions(self):
        raw = self.photo(1, "A.DNG", preview=False, jpeg_cache={
            "path": f"jpeg-cache/{1:064x}.jpg", "bytes": len(JPEG), "width": 3840, "height": 2560})
        cache = self.root / "jpeg-cache" / f"{raw.stem}.jpg"
        cache.parent.mkdir()
        cache.write_bytes(JPEG)
        companion = self.photo(2, "A.JPG", tags={"IFD0:Orientation": 8})
        # A 13 x 8 JPEG fits the same two 8 x 8 blocks as the 12 x 8 fixture.
        bigger = JPEG.replace(b"\x00\x08\x00\x0c", b"\x00\x08\x00\x0d")
        (self.root / "previews" / f"{companion.stem}.jpg").write_bytes(bigger)
        kit = self.root.parent / "Gallery"
        result = self.kit_command(kit)
        self.assertEqual(result.returncode, 0, result.stderr)
        slide, = slideshow.select_slides(slideshow.parse_args([str(kit / "show")]))
        self.assertEqual((slide.path.read_bytes(), slide.orientation), (bigger, 8))

    def test_zipped_pi_kit_freezes_shuffle_and_uses_fallback(self):
        # A truncated render with an EXIF thumbnail must not displace a usable camera JPEG.
        broken = jpeg_with_ifd(JPEG)[:-2]
        raw = self.photo(1, "A.DNG", preview=False, jpeg_cache={
            "path": f"jpeg-cache/{1:064x}.jpg", "bytes": len(broken)})
        cache = self.root / "jpeg-cache" / f"{raw.stem}.jpg"
        cache.parent.mkdir()
        cache.write_bytes(broken)
        self.photo(2, "A.JPG", preview=False, tags={"IFD0:Orientation": 3})
        self.root.joinpath("2025/01/01/0000000000000000_A.JPG").write_bytes(JPEG)
        for n in (3, 4):
            record = self.photo(n, "duplicate.DNG", f"2025-01-0{n}T00:00:00")
            (self.root / "previews" / f"{record.stem}.jpg").write_bytes(JPEG + bytes([n]))
        target = self.root.parent / "delivery.zip"
        args = slideshow.parse_args([str(self.root), "--pi-kit", str(target), "--shuffle", "--limit", "2",
                                     "--captions", "--monitor", "external", "--interval", "3.5"])
        with patch.object(slideshow.random, "shuffle", side_effect=lambda photos: photos.sort(
                key=lambda photo: photo.digest, reverse=True)):
            selection = slideshow.select_slides(args)
        with redirect_stdout(io.StringIO()):
            slideshow.export_pi_kit(args, selection)
        with zipfile.ZipFile(target) as packed:
            self.assertTrue(all(name.startswith("Gallery/") for name in packed.namelist()))
            packed.extractall(self.root.parent)
        kit = self.root.parent / "Gallery"
        self.assertIn("--monitor external --interval 3.5 --captions", (kit / "play.sh").read_text())
        self.assertEqual([p.read_bytes() for p in sorted(kit.rglob("*.jpg"))], [JPEG + b"\x04", JPEG + b"\x03"])
        frames = subprocess.check_output([sys.executable, "-S", kit / "slideshow.py", kit / "show", "--list"])
        self.assertEqual(frames, (kit / "frames.txt").read_bytes())
        self.assertTrue(frames.startswith(b"2025-01-04"))

        fallback = self.root.parent / "fallback"
        result = self.kit_command(fallback, "--limit", "1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Skipping unreadable JPEG", result.stderr)
        slide, = slideshow.select_slides(slideshow.parse_args([str(fallback / "show")]))
        self.assertEqual((slide.path.read_bytes(), slide.orientation), (JPEG, 3))

    def test_pi_kit_rejects_bad_destinations_and_never_leaves_a_partial_show(self):
        record = self.photo(1, "good.DNG")
        (self.root / "previews" / f"{record.stem}.jpg").write_bytes(JPEG)
        self.photo(2, "broken.DNG")
        folder = self.root.parent / "Gallery"
        output = self.root.parent / "show.zip"
        output.write_bytes(b"previous")
        link = self.root.parent / "redirect"
        link.symlink_to(self.root, target_is_directory=True)
        for path, opts in [(folder, ()), (folder, ("--meta", "missing=yes")), (output, ("--limit", "1")),
                           (link / "kit", ()), (self.root / "new/kit.zip", ()), (folder, ("--list",)),
                           (folder, ("--list-monitors",)), (folder, ("--monitor", "1; exit"))]:
            with self.subTest(path=path, opts=opts):
                result = self.kit_command(path, *opts)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("Traceback", result.stderr)
        self.assertFalse(folder.exists())
        self.assertFalse((self.root / "kit").exists())
        self.assertFalse((self.root / "new").exists())
        self.assertEqual(output.read_bytes(), b"previous")
        self.assertFalse(list(self.root.parent.glob(".phototek-*")))

    def test_invalid_options(self):
        for options in ([], ["--interval", "0"], ["--limit", "-1"], ["--meta", "abc"], ["--theme", "unknown"],
                        ["--from", "2025-01-01", "--to", "2024-01-01"]):
            with self.subTest(options=options), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                slideshow.parse_args(["archive", *options] if options else [])

    def test_monitor_selection(self):
        self.assertEqual(slideshow.monitor_index("primary", 3, 1), 1)
        self.assertEqual(slideshow.monitor_index("external", 3, 1), 0)
        self.assertEqual(slideshow.monitor_index("2", 3, 1), 2)
        for option in ("external", "1", "-1", "unknown"):
            self.assertIsNone(slideshow.monitor_index(option, 1, 0))
