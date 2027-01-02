# SPDX-License-Identifier: AGPL-3.0-only
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from extensions import pdf, slideshow
from tests.test_jpeg import JPEG

MATERIALS = ("--printer", "Epson P700", "--ink", "UltraChrome PRO10",
             "--transparency", "Fixxons", "--paper", "Arches Platine")


class ArchiveFixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "my archive"
        for folder in ("metadata", "previews", "jpeg-cache"):
            (self.root / folder).mkdir(parents=True)
        self.output = self.root.parent / "my sheet.pdf"
        self.config = self.root.parent / "config"
        self.enterContext(patch.dict(os.environ, XDG_CONFIG_HOME=str(self.config)))

    def add(self, number, name, taken="2025-01-02T14:00:00", *, preview=JPEG, **values):
        digest = f"{number:064x}"
        data = dict(sha256=digest, filename=name, taken_at=taken, original=f"{digest[:16]}_{name}",
                    author="Zoë", license="CC BY-SA 4.0", custom={"city": "Liège", "trip": "1"},
                    tags={"IFD0:Model": "Leica M11", "ExifIFD:Copy1:LensModel": "Summicron 50"})
        data.update(values)
        (self.root / "metadata" / f"{digest}.json").write_text(json.dumps(data))
        if preview is not None:
            (self.root / "previews" / f"{digest}.jpg").write_bytes(preview)
        return digest

    def args(self, *options):
        return pdf.parse_args([str(self.root), str(self.output), *options])


class PdfProfileTests(ArchiveFixture):
    def command(self, *args, check=True):
        return subprocess.run([sys.executable, "-S", pdf.__file__, *args],
                              text=True, capture_output=True, check=check)

    def test_save_list_and_replace_without_an_archive_or_renderer(self):
        self.assertIn("No saved", self.command("profiles", "list").stdout)
        self.assertFalse(self.config.exists())
        save = ("profiles", "save", "Liège studio", *MATERIALS, "--strength")
        self.command(*save, "1.35")
        self.command("profiles", "save", "cotton", *MATERIALS[:-1], "Cotton rag", "--strength", "2")
        result = self.command(*save, "1.5", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--replace", result.stderr)
        listing = self.command("profiles", "list").stdout
        for value in ("Liège studio", "1.35", *MATERIALS[1::2], "cotton", "Cotton rag"):
            self.assertIn(value, listing)
        self.command(*save, "1.5", "--replace")
        with redirect_stderr(io.StringIO()):
            self.assertEqual(self.args("--cyanotype-profile", "Liège studio").cyanotype_strength, 1.5)
            self.assertEqual(self.args("--cyanotype-profile", "cotton").cyanotype_strength, 2)

    def test_reject_invalid_names_materials_and_strengths(self):
        for options in (("../outside", *MATERIALS), ("  ", *MATERIALS), ("test", *MATERIALS[:-2]),
                        ("test", *MATERIALS[:-1], " ")):
            with self.subTest(options=options):
                result = self.command("profiles", "save", *options, "--strength", "1.4", check=False)
                self.assertNotEqual(result.returncode, 0)
        for value in ("0.99", "3.01", "nan", "inf"):
            with self.subTest(value=value):
                result = self.command("profiles", "save", "test", *MATERIALS, "--strength", value, check=False)
                self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.config.exists())

    def test_unknown_or_broken_profile_never_falls_back_to_auto(self):
        self.add(1, "street.DNG")
        self.output.write_bytes(b"old proof")
        command = (self.root, self.output, "--cyanotype-profile", "studio")
        result = self.command(*command, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unknown cyanotype profile", result.stderr)
        self.command("profiles", "save", "studio", *MATERIALS, "--strength", "1.35")
        path = self.config / "phototek" / "cyanotype" / "studio.json"
        profile = json.loads(path.read_text())
        for contents in ("{", "[]", json.dumps(dict(profile, strength=True)),
                         json.dumps(dict(profile, strength=4)), json.dumps(dict(profile, ink=None))):
            with self.subTest(contents=contents):
                path.write_text(contents)
                result = self.command(*command, check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(str(path), result.stderr)
                self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(self.output.read_bytes(), b"old proof")
        self.command("profiles", "save", "working", *MATERIALS, "--strength", "1.5")
        listing = self.command("profiles", "list", check=False)
        self.assertNotEqual(listing.returncode, 0)
        self.assertIn(str(path), listing.stderr)
        self.assertIn("working", listing.stdout)


class PdfSelectionTests(ArchiveFixture):
    def test_standalone_filters_pairing_and_listing_match_slideshow(self):
        digest = self.add(1, "street.DNG")
        self.add(2, "STREET.JPG")
        self.add(3, digest + ".jpg", "2026-04-04T00:00:00", tags={})
        self.add(4, "later.DNG", "2025-01-31T23:59:59")
        self.add(5, "earlier.DNG", "2025-01-01T23:59:59")
        self.add(6, "different.DNG", custom={"trip": "2", "city": "Liège"})
        self.add(7, "excluded.DNG", author="Bob")
        options = ["--from", "2025-01-02", "--to", "2025-01-31", "--camera", "m11", "--lens", "CRON",
                   "--author", "ZOË", "--meta", "city=Liège", "--meta", "trip=1", "--limit", "2"]
        photos = pdf.select_photos(self.args(*options))
        self.assertEqual(len(photos[0].sources), 3)
        self.assertEqual([p.filename for p in photos], ["street.DNG", "later.DNG"])
        self.assertEqual([p.filename for p in photos],
                         [s.filename for s in slideshow.select_slides(self.args(*options))])
        script = shutil.copy(pdf.__file__, self.root.parent)
        # No PyPI packages, importer, slideshow, SQLite or HTML are present.
        result = subprocess.check_output([sys.executable, "-S", script, self.root, *options,
                                          "--template", "steidl", "--list"], text=True)
        self.assertEqual([line.split("\t")[1] for line in result.splitlines()], ["street.DNG", "later.DNG"])
        self.assertFalse(self.output.exists())

    def test_ambiguous_pairs_and_damaged_sidecars(self):
        self.add(1, "A.DNG", tags={})
        self.add(2, "A.jpg", tags={"ExifIFD:SerialNumber": "1"})
        self.add(3, "A.JPG", tags={"ExifIFD:SerialNumber": "2"})
        self.add(4, "wrong.DNG", sha256="wrong")
        self.add(5, "invalid.DNG", author=None)
        self.add(6, "empty.DNG", preview=None)
        self.add(7, "outside.JPG", preview=None, original="../outside.jpg")
        (self.root.parent / "outside.jpg").write_bytes(JPEG)
        digest = self.add(8, "link.DNG", preview=None)
        (self.root / "previews" / f"{digest}.jpg").symlink_to(self.root.parent / "outside.jpg")
        with redirect_stderr(io.StringIO()) as errors:
            photos = pdf.select_photos(self.args())
        self.assertCountEqual([p.filename for p in photos], ["A.DNG", "A.jpg", "A.JPG"])
        self.assertEqual(errors.getvalue().count("Skipping"), 5)

    def test_protect_archive_and_existing_output(self):
        self.add(1, "A.DNG")
        self.output.write_bytes(b"old proof")
        with self.assertRaisesRegex(ValueError, "no displayable"):
            pdf.select_photos(self.args("--camera", "Other"))
        link = self.root.parent / "link"
        link.symlink_to(self.root, target_is_directory=True)
        for target in [self.root / "proof.pdf", link / "proof.pdf", self.root.parent / "other.jpg"]:
            args = self.args()
            args.output = target
            with self.assertRaises(ValueError):
                pdf.write_sheet(args, pdf.select_photos(args))
            self.assertFalse(target.exists())
        with patch.object(pdf, "render", side_effect=OSError("disk full")), self.assertRaises(OSError):
            pdf.write_sheet(self.args(), pdf.select_photos(self.args()))
        self.assertEqual(self.output.read_bytes(), b"old proof")

    def test_invalid_options(self):
        for options in (["archive"], ["--format", "A6"], ["--per-page", "0"], ["--limit", "-1"],
                        ["--format", "A5", "--per-page", "25"], ["--style", "bad"], ["--meta", "bad"],
                        ["--negative", "--cyanotype"], ["--cyanotype-strength", "1.5"],
                        ["--cyanotype-profile", "studio", "--negative"],
                        ["--cyanotype-profile", "studio", "--cyanotype-test"],
                        ["--cyanotype-profile", "studio", "--cyanotype-strength", "1.5"],
                        ["--mirror"], ["--negative", "--mirror"],
                        ["--negative", "--cyanotype-test"], ["--cyanotype-test", "--cyanotype-strength", "1.5"],
                        ["--cyanotype-test", "--style", "raw"], ["--cyanotype-test", "--style", "rotated"],
                        ["--cyanotype-test", "--template", "steidl"],
                        ["--test-strengths", "1,2"],
                        ["--cyanotype", "--cyanotype-strength", "0.9"],
                        ["--cyanotype", "--cyanotype-strength", "3.1"],
                        ["--cyanotype", "--cyanotype-strength", "nan"],
                        ["--from", "2026-01-01", "--to", "2025-12-31"]):
            with self.subTest(options=options), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                self.args(*options)

    def test_comparison_requires_distinct_printable_strengths(self):
        for values in ("1", "1,1.0", "0.9,2", "1,3.01", "1,nan", "1,inf", "1,,2", "1,1.001"):
            with self.subTest(values=values), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                self.args("--cyanotype-test", "--test-strengths", values)

    def test_photo_selection_uses_grouped_filename_or_digest_and_respects_filters(self):
        first = self.add(1, "same.DNG")
        self.add(2, "same.JPG")
        second = self.add(3 << 252, "same.DNG", "2026-02-01T10:00:00")
        with self.assertRaisesRegex(ValueError, "multiple"):
            pdf.select_photos(self.args("--photo", "same.DNG"))
        match, = pdf.select_photos(self.args("--photo", "SAME.dng", "--to", "2025-12-31"))
        self.assertEqual(match.digest, first)
        self.assertEqual(len(match.sources), 2)
        for key in (second, second[:16]):
            match, = pdf.select_photos(self.args("--photo", key, "--cyanotype-test"))
            self.assertEqual(match.digest, second)
        with self.assertRaisesRegex(ValueError, "no displayable"):
            pdf.select_photos(self.args("--photo", second, "--to", "2025-12-31"))

    def test_paper_defaults_and_override(self):
        for paper, capacity in zip(("A1", "A2", "A3", "A4", "A5"), (96, 48, 24, 12, 6)):
            args = self.args("--format", paper)
            self.assertEqual(pdf.layout(args, 1000).per_page, capacity)
            self.assertEqual(pdf.layout(args, 3).per_page, 3)
            args.per_page = 7
            self.assertEqual(pdf.layout(args, 1000).per_page, 7)


@unittest.skipUnless(find_spec("PIL") and find_spec("reportlab") and
                     all(shutil.which(command) for command in ("pdfinfo", "pdftotext", "pdftoppm")),
                     "requires Pillow, ReportLab and Poppler tools")
class PdfPrintTests(ArchiveFixture):
    def write(self, *options):
        args = self.args(*options)
        return pdf.write_sheet(args, pdf.select_photos(args))

    def text(self):
        return subprocess.check_output(["pdftotext", "-layout", self.output, "-"],
                                       text=True, stderr=subprocess.PIPE)

    def pixels(self, page=1):
        from PIL import Image
        data = subprocess.check_output(["pdftoppm", "-f", str(page), "-r", "72", "-singlefile", "-png", self.output],
                                       stderr=subprocess.PIPE)
        return Image.open(io.BytesIO(data)).convert("RGB")

    @staticmethod
    def jpeg(size, colour):
        from PIL import Image
        data = io.BytesIO()
        Image.new("RGB", size, colour).save(data, format="JPEG")
        return data.getvalue()

    def test_real_page_sizes_and_landscape(self):
        self.add(1, "A.DNG")
        for paper, mm in (("A1", (594, 841)), ("A2", (420, 594)), ("A3", (297, 420)),
                          ("A4", (210, 297)), ("A5", (148, 210))):
            self.write("--format", paper.lower())
            info = subprocess.check_output(["pdfinfo", self.output], text=True)
            match = re.search(r"Page size:\s+([\d.]+) x ([\d.]+) pts", info)
            for dimension, expected in zip(match.groups(), mm):
                self.assertAlmostEqual(float(dimension) * 25.4 / 72, expected, places=2)
        self.write("--format", "A5", "--landscape")
        self.assertEqual(self.pixels().size, (596, 420))

    def test_pagination_captions_and_skipping_broken_images(self):
        for number in range(1, 6):
            self.add(number, f"frame{number}.DNG")
        self.add(6, "frame1.JPG")
        self.add(7, "broken.DNG", preview=b"not a JPEG")
        with redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(self.write("--per-page", "2", "--title", "Liège proofs"), (5, 3))
        self.assertIn("Skipping broken.DNG", errors.getvalue())
        pages = self.text().split("\f")[:-1]
        self.assertEqual(len(pages), 3)
        self.assertEqual([re.findall(r"frame\d.DNG", page) for page in pages],
                         [["frame1.DNG", "frame2.DNG"], ["frame3.DNG", "frame4.DNG"], ["frame5.DNG"]])
        for page in pages:
            self.assertIn("Liège proofs", page)
            self.assertIn("Zoë", page)
            self.assertNotIn(".JPG", page)

    @unittest.skipUnless(shutil.which("pdffonts"), "requires pdffonts")
    def test_steidl_embeds_both_fonts_and_labels_across_pages(self):
        for i in range(1, 4):
            self.add(i, f"frame{i}.DNG", preview=self.jpeg((180, 120), "gray"))
        self.add(4, "frame1.JPG")
        self.assertEqual(self.write("--template", "steidl", "--per-page", "2", "--landscape",
                                    "--title", "Liège proofs"), (3, 2))
        fonts = subprocess.check_output(["pdffonts", self.output], text=True)
        for family in ("Lexend", "Literata"):
            # Embedded subset with Unicode mapping for searchable captions.
            self.assertRegex(fonts, rf"{family}-Regular\s+TrueType\s+\S+\s+yes\s+yes\s+yes")
        pages = self.text().split("\f")[:-1]
        self.assertEqual(len(pages), 2)
        for i, page in enumerate(pages, 1):
            self.assertRegex(page, rf"Page\s+{i:02d}")
            self.assertEqual(page.count("Zoë · CC BY-SA 4.0"), 1)
            for value in ("Liège proofs", "2025-01-02", "Leica M11", "Summicron 50"):
                self.assertIn(value, page)
            self.assertNotIn(".JPG", page)
        self.assertRegex(pages[1], r"03\s+frame3.DNG")

    def test_steidl_keeps_camera_and_lens_on_a_small_sheet(self):
        camera = "LEICA M MONOCHROM (Typ 246)"
        lens = "Summicron-M 1:2/35 ASPH."
        self.add(1, "L1000228.DNG", preview=self.jpeg((180, 120), "gray"),
                 tags={"IFD0:Model": camera, "ExifIFD:LensModel": lens})
        self.write("--template", "steidl", "--format", "A5", "--per-page", "4")
        text = self.text()
        self.assertIn(camera, text)
        self.assertIn(lens, text)

    def test_standalone_steidl_needs_only_local_fonts(self):
        self.add(1, "street.DNG")
        self.add(2, "river.DNG", author="Renée")
        script = shutil.copy(pdf.__file__, self.root.parent)
        command = [sys.executable, script, self.root, self.output, "--format", "A5", "--negative"]
        subprocess.run(command, capture_output=True, check=True)
        original = self.output.read_bytes()
        command.extend(["--style", "steidl"])
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn("manual/fonts/", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(self.output.read_bytes(), original)
        fonts = self.root.parent / "fonts"
        fonts.mkdir()
        for family in ("Lexend", "Literata"):
            shutil.copy(Path(pdf.__file__).parents[1] / "manual" / "fonts" / f"{family}-Regular.ttf", fonts)
        subprocess.run(command, capture_output=True, check=True)
        text = self.text()
        for value in ("NEGATIVE", "Zoë", "Renée"):
            self.assertIn(value, text)

    def test_largest_jpeg_cache_orientation_and_fallback(self):
        digest = f"{1:064x}"
        cache = self.root / "jpeg-cache" / f"{digest}.jpg"
        cache.write_bytes(self.jpeg((120, 80), "blue"))
        self.add(1, "A.DNG", tags={"IFD0:Orientation": 6}, jpeg_cache={
            "path": f"jpeg-cache/{digest}.jpg", "bytes": cache.stat().st_size})
        self.add(2, "A.JPG", tags={}, preview=self.jpeg((60, 40), "green"))

        def image_size():
            photo, = pdf.select_photos(self.args())
            return pdf.load_image(photo, 200, 200, False).size

        self.assertEqual(image_size(), (120, 80))
        cache.write_bytes(b"corrupt".ljust(cache.stat().st_size, b" "))
        self.assertEqual(image_size(), (60, 40))
        cache.write_bytes(self.jpeg((160, 90), "blue") + b"bad size")
        (self.root / "previews" / f"{2:064x}.jpg").write_bytes(b"bad")
        self.assertEqual(image_size(), (8, 12))

    def test_raw_template_is_a_black_three_by_four_sheet_without_text(self):
        for i in range(13):
            self.add(i, f"frame{i:02}.DNG", preview=self.jpeg((180, 120), "white"))
        self.assertEqual(self.write("--style", "raw", "--format", "A4", "--title", "Hidden"), (13, 2))
        self.assertFalse(self.text().strip())
        image = self.pixels()

        def white_runs(pixels):
            light = [p[0] > 200 for p in pixels]
            return sum(on and not prev for prev, on in zip([False] + light, light))

        self.assertEqual(white_runs([image.getpixel((x, 100)) for x in range(image.width)]), 3)
        self.assertEqual(white_runs([image.getpixel((100, y)) for y in range(image.height)]), 4)
        self.assertEqual(image.getpixel((0, 0)), (0, 0, 0))
        self.assertEqual(image.getpixel((215, 100)), (0, 0, 0))
        self.assertEqual(image.getpixel((100, 60)), (255, 255, 255))
        self.write("--template", "raw", "--no-crop", "--per-page", "12", "--limit", "1")
        self.assertEqual(self.pixels().getpixel((100, 60)), (0, 0, 0))
        self.assertFalse(self.text().strip())

    def test_negative_raw_template_keeps_black_gutters_and_inverts_photos(self):
        self.add(1, "photo.DNG", preview=self.jpeg((180, 120), "black"))
        self.write("--style", "raw", "--negative", "--per-page", "12")
        image = self.pixels()
        self.assertEqual(image.getpixel((100, 100)), (255, 255, 255))
        self.assertEqual(image.getpixel((300, 100)), (0, 0, 0))
        self.assertEqual(image.getpixel((10, 100)), (0, 0, 0))
        self.assertFalse(self.text().strip())

    def test_cyanotype_curve_preserves_endpoints_and_darkens_midtones(self):
        from PIL import Image
        ramp = Image.frombytes("L", (256, 1), bytes(range(256)))
        reference, _ = pdf.cyanotype_negative(ramp, 1.0)
        stronger, _ = pdf.cyanotype_negative(ramp, 2.0)
        self.assertEqual(reference.tobytes(), bytes(reversed(range(256))))
        values = stronger.tobytes()
        self.assertEqual((values[0], values[127], values[255]), (255, 64, 0))
        self.assertEqual(list(values), sorted(values, reverse=True))
        self.assertEqual(ramp.tobytes(), bytes(range(256)))

    def test_auto_strength_limits_new_near_black_pixels_per_photo(self):
        from PIL import Image
        # Already black areas do not consume the two percent allowance.
        for highlights, level, expected in ((2, 244, 1.80), (3, 244, 1.35), (3, 251, 1.00)):
            pixels = [255] * 30 + [level] * highlights + [100] * (70 - highlights)
            photo = Image.frombytes("L", (10, 10), bytes(pixels))
            result, strength = pdf.cyanotype_negative(photo)
            self.assertEqual(strength, expected)
            self.assertLessEqual(sum(result.histogram()[:4]), 32)
            self.assertEqual(result.tobytes(), pdf.cyanotype_negative(photo, strength)[0].tobytes())

    def test_cyanotype_pdf_is_grayscale_and_standard_negative_stays_in_colour(self):
        self.add(1, "colour.JPG", preview=self.jpeg((180, 120), (40, 100, 190)))
        self.write("--negative", "--style", "raw")
        original = self.pixels().getpixel((290, 420))
        self.assertGreater(max(original) - min(original), 140)
        self.assertIn(b"/DCTDecode", self.output.read_bytes())
        self.write("--cyanotype", "--cyanotype-strength", "1.5", "--style", "raw")
        self.assertNotIn(b"/DCTDecode", self.output.read_bytes())
        image = self.pixels()
        self.assertFalse(self.text().strip())
        self.assertEqual(image.getpixel((1, 1)), (0, 0, 0))
        grey = image.getpixel((290, 420))
        self.assertEqual(len(set(grey)), 1)
        self.assertAlmostEqual(grey[0], 130, delta=3)

    def test_saved_strength_reproduces_manual_mirrored_negative(self):
        self.add(1, "street.DNG", preview=self.jpeg((180, 120), (128, 128, 128)))
        self.add(2, "portrait.JPG", preview=self.jpeg((120, 180), (40, 100, 190)))
        options = ("--style", "raw", "--mirror", "--no-crop", "--per-page", "2")
        self.write("--cyanotype", "--cyanotype-strength", "1.35", *options)
        expected = self.pixels().tobytes()
        self.output = self.root.parent / "using profile.pdf"
        command = [sys.executable, Path(pdf.__file__).parent, "pdf"]
        subprocess.run([*command, "profiles", "save", "studio", *MATERIALS, "--strength", "1.35"],
                       capture_output=True, check=True)
        result = subprocess.run([*command, self.root, self.output, "--cyanotype-profile", "studio", *options],
                                capture_output=True, text=True, check=True)
        self.assertIn("studio", result.stderr)
        self.assertIn("1.35", result.stderr)
        self.assertEqual(self.pixels().tobytes(), expected)
        self.assertFalse(self.text().strip())

    def test_launcher_reports_auto_strength_after_cropping(self):
        from PIL import Image
        # Bright edges should only constrain the strength when they are printed.
        self.add(1, "panorama.jpg", preview=None, original="panorama.jpg")
        photo = Image.new("L", (600, 120), 244)
        photo.paste(100, (180, 0, 420, 120))
        photo.save(self.root / "panorama.jpg", quality=100)
        command = [sys.executable, Path(pdf.__file__).parent, "pdf", self.root, self.output, "--cyanotype"]
        result = subprocess.run([*command, "--style", "raw"], capture_output=True, text=True, check=True)
        self.assertIn("panorama.jpg", result.stderr)
        self.assertIn("1.80", result.stderr)
        self.assertFalse(self.text().strip())
        result = subprocess.run([*command, "--style", "rotated"], capture_output=True, text=True, check=True)
        self.assertIn("1.35", result.stderr)
        self.assertIn("CYANOTYPE", self.text())
        self.assertIn("panorama.jpg", self.text())

    def test_cyanotype_test_sheet_decodes_one_photo_and_labels_each_strength(self):
        self.add(1, "other.DNG", preview=self.jpeg((180, 120), "black"))
        self.add(2, "chosen.DNG", preview=self.jpeg((180, 120), (128, 128, 128)))
        args = self.args("--cyanotype-test", "--photo", "chosen.DNG")
        sheet = pdf.layout(args, 6)
        with patch.object(pdf, "load_image", wraps=pdf.load_image) as load:
            self.assertEqual(self.write("--cyanotype-test", "--photo", "chosen.DNG"), (1, 1))
            load.assert_called_once()
        text = self.text()
        self.assertIn("chosen.DNG", text)
        self.assertNotIn("other.DNG", text)
        self.assertNotIn(b"/DCTDecode", self.output.read_bytes())
        page = self.pixels()
        for slot, strength in enumerate((1, 1.2, 1.4, 1.6, 1.8, 2)):
            self.assertIn(f"{strength:.2f}", text)
            x, y = sheet.centre(slot)
            pixel = page.getpixel((round(x), round(sheet.size[1] - y)))
            expected = round(255 * (127 / 255) ** strength)
            self.assertEqual(pixel, (expected,) * 3)
        # A normal fixed-strength export must reproduce the selected test frame.
        self.write("--photo", "chosen.DNG", "--cyanotype", "--cyanotype-strength", "1.4")
        x, y = sheet.centre(2)
        self.assertEqual(self.pixels().getpixel((290, 420)), page.getpixel((round(x), round(sheet.size[1] - y))))

    def test_custom_cyanotype_test_mirrors_every_page_and_skips_unreadable_source(self):
        self.add(1, "1.DNG", preview=b"broken")
        self.add(2, "2.DNG", preview=self.jpeg((180, 120), (128, 128, 128)))
        self.add(3, "3.DNG", preview=self.jpeg((180, 120), "black"))
        command = [sys.executable, Path(pdf.__file__).parent, "pdf", self.root, self.output,
                   "--cyanotype-test", "--test-strengths", "1.25,1.35,1.45", "--mirror",
                   "--per-page", "2", "--format", "A5", "--landscape"]
        result = subprocess.run(command, capture_output=True, text=True, check=True)
        self.assertIn("Skipping 1.DNG", result.stderr)
        self.assertIn("1 photo, 3 strengths, 2 pages", result.stdout)
        page = self.pixels()
        second = self.pixels(2)
        self.assertGreater(page.getpixel((440, 220))[0], page.getpixel((150, 220))[0])
        self.assertLess(second.getpixel((440, 220))[0], page.getpixel((150, 220))[0])
        self.assertEqual(second.getpixel((150, 220)), (255, 255, 255))
        previous = self.output.read_bytes()
        with redirect_stderr(io.StringIO()), self.assertRaisesRegex(ValueError, "no readable"):
            self.write("--cyanotype-test", "--photo", "1.DNG")
        self.assertEqual(self.output.read_bytes(), previous)

    def test_mirror_reflects_the_whole_cyanotype_sheet_on_every_page(self):
        from PIL import Image
        # Distinguish all four corners, the other frame and the empty last slot.
        photo = Image.new("L", (120, 180), 0)
        photo.paste(80, (60, 0, 120, 90))
        photo.paste(160, (0, 90, 60, 180))
        photo.paste(255, (60, 90, 120, 180))
        photo.save(self.root / "asymmetric.jpg", quality=100)
        for i in (1, 3):
            self.add(i, f"{i}.jpg", preview=None, original="asymmetric.jpg")
        self.add(2, "2.jpg", preview=self.jpeg((120, 180), "gray"))

        def samples(image):
            return [[image.getpixel((round(image.width * x), round(image.height * y)))
                     for x in (0.2, 0.3, 0.7, 0.8)] for y in (0.4, 0.6)]

        for style in ("raw", "grid", "rotated", "steidl"):
            options = ["--cyanotype", "--style", style, "--landscape", "--per-page", "2"]
            if style != "raw":
                options.extend(["--cyanotype-strength", "1.4"])
            with self.subTest(style=style), redirect_stderr(io.StringIO()):
                self.assertEqual(self.write(*options), (3, 2))
                normal = [samples(self.pixels(page)) for page in (1, 2)]
                self.assertEqual(normal[0][0][0], (255, 255, 255))
                self.assertEqual(normal[0][1][1], (0, 0, 0))
                self.assertEqual(self.write(*options, "--mirror"), (3, 2))
                for page, rows in enumerate(normal, 1):
                    image = self.pixels(page)
                    self.assertEqual(samples(image), [row[::-1] for row in rows])
                    if style in ("grid", "rotated"):
                        # The red mark in the page heading moves to the right too.
                        red, green, _ = image.getpixel((image.width - 34, 39))
                        self.assertGreater(red, 2 * green)
                if style == "raw":
                    self.assertFalse(self.text().strip())

    def test_launcher_rotates_prints_and_inverts_only_the_pixels(self):
        self.add(1, "frame.JPG", preview=None, original="photo.jpg")
        (self.root / "photo.jpg").write_bytes(self.jpeg((180, 120), (40, 100, 190)))
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.write()
        positive = self.pixels()
        subprocess.run([sys.executable, Path(pdf.__file__).parent, "pdf", self.root, self.output,
                        "--negative", "--style", "rotated"], capture_output=True, check=True)
        negative = self.pixels()
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})
        self.assertIn("frame.JPG", self.text())
        self.assertEqual(negative.getpixel((1, 1)), (255, 255, 255))
        centre = positive.width // 2, positive.height // 2
        for a, b in zip(positive.getpixel(centre), negative.getpixel(centre)):
            self.assertAlmostEqual(a + b, 255, delta=4)

        def top_edge(image, x):
            return next(y for y in range(100, image.height) if min(image.getpixel((x, y))) < 150)

        self.assertEqual(top_edge(positive, 150), top_edge(positive, 450))
        self.assertGreater(abs(top_edge(negative, 150) - top_edge(negative, 450)), 10)
