# SPDX-License-Identifier: AGPL-3.0-only
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from datetime import datetime
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

import phototek


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.card = Path(temp.name) / "card"
        self.card.mkdir()
        self.output = Path(temp.name) / "archive"
        self.metadata = self.output / "metadata"
        self.tags = {
            "ExifIFD:Copy1:DateTimeOriginal": "2025:03:04 15:06:07",
            "IFD0:Model": "Camera & lens",
        }

    def run_import(self, custom=None, expected=0, **credits):
        with (
            patch("phototek.shutil.which", return_value="exiftool"),
            patch("phototek.read_tags", return_value=self.tags),
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()) as errors,
        ):
            result = phototek.archive(self.card, self.output, custom or {}, **credits)
        self.assertEqual(result, expected, errors.getvalue())
        return errors.getvalue()

    def test_embedded_credits_take_precedence(self):
        (self.card / "photo.dng").touch()
        self.tags.update({
            "IFD0:Artist": " ",
            "XMP-dc:Creator": ["Alice", "Bob"],
            "XMP-xmpRights:UsageTerms": "All rights reserved",
        })
        self.run_import(author="Fallback", license_text="Other terms")
        record = json.loads(next(self.metadata.glob("*.json")).read_text())
        self.assertEqual(record["author"], "Alice, Bob")
        self.assertEqual(record["license"], "All rights reserved")
        self.assertEqual(record["tags"], self.tags)

    def test_fill_only_missing_credits_on_repeat_import(self):
        (self.card / "photo.dng").touch()
        self.tags["IFD0:Artist"] = "Camera artist"
        self.run_import()
        self.run_import(author="Fallback", license_text="CC BY-SA 4.0")
        self.run_import(license_text="Other terms")
        sheet = (self.output / "index.html").read_text()
        self.assertIn("Camera artist · CC BY-SA 4.0", sheet)

    def test_same_filename_different_contents_and_repeat_import(self):
        for folder in ("a", "b"):
            directory = self.card / folder
            directory.mkdir()
            (directory / "L0001.DNG").write_text(folder)
        (self.card / "other.png").write_bytes(b"ignored")
        self.run_import({"trip": "first"})
        self.run_import({"trip": "second"})
        copies = list((self.output / "2025/03/04").glob("*_L0001.DNG"))
        self.assertEqual(len(copies), 2)
        self.assertEqual({p.read_text() for p in copies}, {"a", "b"})
        for path in copies:
            self.assertTrue(path.name.startswith(phototek.sha256(path)[:16]))
        records = list(self.metadata.glob("*.json"))
        self.assertEqual(len(records), 2)
        for record in records:
            self.assertEqual(json.loads(record.read_text())["custom"]["trip"], "first")

    def test_only_a_matching_checksum_prefix_is_removed(self):
        source = self.card / "L0001.DNG"
        source.write_bytes(b"photo")
        digest = phototek.sha256(source)
        name = f"{digest[:16]}_{source.name}"
        source.rename(self.card / name)
        edited = self.card / "edited" / name
        edited.parent.mkdir()
        edited.write_bytes(b"edited photo")
        other = phototek.sha256(edited)

        self.run_import()
        for checksum, filename in [(digest, "L0001.DNG"), (other, name)]:
            with self.subTest(filename=filename):
                record = json.loads((self.metadata / f"{checksum}.json").read_text())
                self.assertEqual(record["filename"], filename)
                self.assertEqual(record["original"], f"2025/03/04/{checksum[:16]}_{filename}")
                self.assertEqual(phototek.sha256(self.output / record["original"]), checksum)

    def test_resume_skips_unchanged_files_even_after_rebuild(self):
        source = self.card / "photo.dng"
        source.write_bytes(b"photo")
        self.run_import(author="Alice", license_text="CC BY-SA 4.0")
        phototek.archive(None, self.output, {})
        with patch("phototek.import_photo", side_effect=AssertionError("reprocessed unchanged photo")):
            self.run_import(author="Alice", license_text="CC BY-SA 4.0")

        # Older archives have photos and sidecars but no source checkpoints.
        with closing(sqlite3.connect(self.metadata / "cache.sqlite3")) as db:
            db.execute("DROP TABLE imports")
        with patch("phototek.sha256", wraps=phototek.sha256) as hashed:
            self.run_import()
            self.assertEqual(hashed.call_count, 2)
            self.run_import()
            self.assertEqual(hashed.call_count, 2)

    def test_resume_processes_only_new_and_changed_files(self):
        source = self.card / "reused.dng"
        source.write_bytes(b"old")
        (self.card / "unchanged.dng").write_bytes(b"unchanged")
        self.run_import()
        stamp = source.stat().st_mtime_ns
        source.write_bytes(b"new")
        os.utime(source, ns=(stamp, stamp + 2_000_000_000))
        new = self.card / "another.dng"
        new.write_bytes(b"another")
        with patch("phototek.import_photo", wraps=phototek.import_photo) as imported:
            self.run_import()
        self.assertCountEqual([call.args[0] for call in imported.call_args_list], [source, new])
        self.assertEqual({p.read_bytes() for p in self.output.rglob("*.dng")},
                         {b"old", b"new", b"unchanged", b"another"})

    def test_resume_after_interrupt_retries_unfinished_file(self):
        for name in ("a.dng", "b.dng"):
            (self.card / name).write_text(name)
        copy = phototek.shutil.copyfileobj
        copied = []

        def interrupt_second(src, out):
            copied.append(Path(src.name))
            if len(copied) == 2:
                out.write(src.read(1))
                self.assertEqual(len(list(self.output.rglob("*.dng"))), 1)
                raise KeyboardInterrupt
            copy(src, out)

        with patch("phototek.shutil.copyfileobj", side_effect=interrupt_second):
            with self.assertRaises(KeyboardInterrupt):
                self.run_import()
        self.assertFalse(list(self.output.rglob("*.part")))
        with patch("phototek.import_photo", wraps=phototek.import_photo) as imported:
            self.run_import()
        self.assertEqual([call.args[0] for call in imported.call_args_list], copied[1:])
        self.assertEqual((self.output / "index.html").read_text().count("<article>"), 2)

    def test_publish_without_hard_links_preserves_conflicting_original(self):
        staged = self.card / "staged"
        dest = self.card / "original"
        staged.write_bytes(b"photo")
        with patch("phototek.os.link", side_effect=OSError("unsupported")):
            phototek.publish_original(staged, dest)
            staged.write_bytes(b"other")
            with self.assertRaises(FileExistsError):
                phototek.publish_original(staged, dest)
        self.assertEqual(dest.read_bytes(), b"photo")

    def test_interrupted_publish_without_hard_links_can_resume(self):
        source = self.card / "photo.dng"
        source.write_bytes(b"photo")
        dest = self.output / source.name
        digest = phototek.sha256(source)
        with patch("phototek.os.link", side_effect=OSError("unsupported")):
            with patch("phototek.os.replace", side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    phototek.copy_original(source, dest, digest)
            self.assertFalse(dest.exists())
            self.assertFalse(list(self.output.glob("*.part")))
            phototek.copy_original(source, dest, digest)
        self.assertEqual(dest.read_bytes(), source.read_bytes())

    def test_interrupt_after_replace_keeps_verified_original(self):
        staged = self.card / "staged"
        dest = self.card / "original"
        staged.write_bytes(b"photo")
        replace = os.replace

        def replace_then_interrupt(src, dst):
            replace(src, dst)
            raise KeyboardInterrupt

        with (patch("phototek.os.link", side_effect=OSError("unsupported")),
              patch("phototek.os.replace", side_effect=replace_then_interrupt),
              self.assertRaises(KeyboardInterrupt)):
            phototek.publish_original(staged, dest)
        self.assertEqual(dest.read_bytes(), b"photo")

    def test_resume_rechecks_outputs_and_retries_failed_imports(self):
        (self.card / "photo.dng").write_bytes(b"photo")
        self.run_import()
        dest = next(self.output.rglob("*.dng"))
        dest.unlink()
        self.run_import()
        self.assertEqual(dest.read_bytes(), b"photo")
        sidecar = next(self.metadata.glob("*.json"))
        record = json.loads(sidecar.read_text())
        record["custom"]["city"] = "Luxembourg"
        sidecar.write_text(json.dumps(record))
        self.run_import()
        self.assertIn("Luxembourg", (self.output / "index.html").read_text())

        with patch("phototek.copy_original", side_effect=OSError("read failed")):
            self.assertIn("read failed", self.run_import(expected=1, force=True))
        with patch("phototek.sha256", wraps=phototek.sha256) as hashed:
            self.run_import()
            self.assertEqual(hashed.call_count, 2)

    def test_force_rechecks_bytes_and_refreshes_tags_without_replacing_custom_fields(self):
        (self.card / "photo.dng").write_bytes(b"photo")
        self.run_import({"trip": "first"}, author="Alice")
        self.tags["IFD0:Model"] = "Updated camera"
        with (patch("phototek.sha256", wraps=phototek.sha256) as hashed,
              patch("phototek.extract_preview") as preview):
            self.run_import({"trip": "second"}, author="Bob", force=True)
            self.assertEqual(hashed.call_count, 2)
            preview.assert_called_once()
        record = json.loads(next(self.metadata.glob("*.json")).read_text())
        self.assertEqual(record["tags"], self.tags)
        self.assertEqual(record["custom"], {"trip": "first"})
        self.assertEqual(record["author"], "Alice")
        self.assertEqual(len(list(self.output.rglob("*.dng"))), 1)

    def test_force_requires_input(self):
        result = subprocess.run([sys.executable, phototek.__file__, "--force", "--rebuild", self.output],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("--force requires an input directory", result.stderr)

    def test_incremental_import_escape_and_rebuild(self):
        photo = self.card / "a & #1.dng"
        photo.write_bytes(b"one")
        self.run_import({"title": "<script>unsafe</script>"})
        record = next(self.metadata.glob("*.json"))
        photo.unlink()
        (self.card / "new.DnG").write_bytes(b"two")
        self.run_import()
        html = (self.output / "index.html").read_text()
        self.assertIn("a%20%26%20%231.dng", html)
        self.assertIn("Camera &amp; lens", html)
        self.assertIn("&lt;script&gt;unsafe&lt;/script&gt;", html)
        self.assertIn("No embedded preview", html)
        self.assertIn("new.DnG", html)

        data = json.loads(record.read_text())
        data["custom"]["title"] = "Updated title"
        record.write_text(json.dumps(data))
        cache = self.metadata / "cache.sqlite3"
        cache.unlink()
        subprocess.run([sys.executable, phototek.__file__, "--rebuild", self.output], check=True)
        self.assertIn("Updated title", (self.output / "index.html").read_text())
        with closing(sqlite3.connect(cache)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM photos").fetchone()[0], 2)

    def test_theme_default_on_import_and_cli_rebuild(self):
        self.run_import()
        index = self.output / "index.html"
        self.assertIn('<option value="classic" selected>', index.read_text())
        command = [sys.executable, phototek.__file__, "--rebuild", self.output, "--theme"]
        subprocess.run([*command, "dark"], check=True)
        dark = index.read_text()
        self.assertIn('<option value="classic" selected>', dark)
        self.assertIn('<style data-dark media="all">', dark)
        self.assertIn('selected>Dark</option>', dark)
        self.assertIn("color-scheme: dark", dark)
        result = subprocess.run([*command, "../missing"], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("invalid choice", result.stderr)
        self.assertEqual(index.read_text(), dark)

        subprocess.run([*command, "system"], check=True)
        system = index.read_text()
        self.assertIn('<style data-dark media="(prefers-color-scheme: dark)">', system)
        self.assertIn('selected>System</option>', system)

    def test_theme_and_mode_defaults_apply_before_javascript(self):
        self.run_import(theme="fondation", mode="dark")
        index = self.output / "index.html"
        self.assertIn('<style data-theme="fondation" data-dark media="all">', index.read_text())
        command = [sys.executable, phototek.__file__, "--rebuild", self.output, "--theme", "fondation"]
        for mode, media in [("light", "not all"), ("dark", "all"), ("system", "(prefers-color-scheme: dark)")]:
            subprocess.run([*command, "--mode", mode], check=True)
            html = index.read_text()
            self.assertIn('<option value="fondation" selected>', html)
            self.assertIn(f'selected>{mode.title()}</option>', html)
            self.assertIn('<style data-theme="fondation" media="all">', html)
            self.assertIn(f'<style data-dark media="{media}">', html)
            self.assertIn(f'<style data-theme="fondation" data-dark media="{media}">', html)
        result = subprocess.run([*command, "--mode", "invalid"], capture_output=True, text=True)
        self.assertIn("invalid choice", result.stderr)
        self.assertEqual(index.read_text(), html)

    def test_bad_file_does_not_prevent_later_imports(self):
        (self.card / "bad.dng").touch()
        (self.card / "good.dng").write_bytes(b"good")

        def fake_tags(path, *_):
            file_type = "DNG" if path.name == "good.dng" else "TXT"
            return json.dumps([{"File:FileType": file_type}]).encode()

        with (
            patch("phototek.shutil.which", return_value="exiftool"),
            patch("phototek.exiftool", side_effect=fake_tags),
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()) as errors,
        ):
            self.assertEqual(phototek.archive(self.card, self.output, {}), 1)
        self.assertIn("not a DNG file", errors.getvalue())
        self.assertEqual([p.read_bytes() for p in self.output.rglob("*.dng")], [b"good"])

    def test_conflicting_destination_is_untouched(self):
        source = self.card / "photo.dng"
        source.write_bytes(b"original")
        self.run_import()
        dest = next(self.output.rglob("*.dng"))
        dest.write_bytes(b"different")
        self.assertIn("refusing to overwrite", self.run_import(expected=1))
        self.assertEqual(dest.read_bytes(), b"different")
        self.assertEqual(source.read_bytes(), b"original")

    def test_invalid_date_uses_source_modification_time(self):
        path = self.card / "photo.dng"
        path.touch()
        self.tags["ExifIFD:Copy1:DateTimeOriginal"] = "0000:00:00 00:00:00"
        self.assertEqual(phototek.capture_time(self.tags, path),
                         (datetime.fromtimestamp(path.stat().st_mtime), "mtime"))

    def test_reject_overlap_and_unrelated_index(self):
        self.output = self.card / "subdir"
        with self.assertRaisesRegex(ValueError, "separate"):
            self.run_import()
        self.output = self.card.parent / "other"
        self.output.mkdir()
        index = self.output / "index.html"
        index.write_text("unrelated")
        with self.assertRaisesRegex(ValueError, "unrelated"):
            self.run_import()
        self.assertEqual(index.read_text(), "unrelated")


@unittest.skipUnless(os.environ.get("PHOTOTEK_SAMPLES"), "see samples/README.md")
class LeicaTests(unittest.TestCase):
    def test_real_dngs(self):
        samples = Path(os.environ["PHOTOTEK_SAMPLES"]).resolve()
        typ246 = "3f33b6f675aa8299_L1000228.DNG"
        expected = {
            "L1000713.DNG": "2026/11/21",
            "L1001035.DNG": "2026/12/28",
            "L1001082.DNG": "2026/12/29",
            typ246: "2016/05/14",
        }
        count = len(expected)
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "archive"
            hashes = {name: phototek.sha256(samples / name) for name in expected}
            command = [
                sys.executable, phototek.__file__, samples, output, "--meta", "set=Leica",
                "--author", "Alexandre Dulaunoy", "--license", "CC BY-SA 4.0",
            ]
            for options, skipped in [([], 0), ([], count), (["--force"], 0), ([], count)]:
                result = subprocess.run([*command, *options], check=True, capture_output=True, text=True)
                self.assertIn(f"Processed {count - skipped}, skipped {skipped} unchanged, failed 0.", result.stdout)
            subprocess.run([sys.executable, phototek.__file__, "--rebuild", output], check=True)
            sheet = (output / "index.html").read_text()
            self.assertEqual(sheet.count("<article>"), count)
            self.assertEqual(sheet.count("Alexandre Dulaunoy · CC BY-SA 4.0"), count)
            self.assertEqual(sheet.count("<div>Apo-Summicron-M 1:2/50 ASPH.</div>"), 3)
            self.assertIn("<div>Summicron-M 1:2/35 ASPH.</div>", sheet)
            for aperture in ("2.0", "3.4", "9.5"):
                self.assertIn(f"ƒ/{aperture}", sheet)
            for name, date in expected.items():
                with self.subTest(name=name):
                    digest = hashes[name]
                    self.assertEqual(phototek.sha256(samples / name), digest)
                    filename = "L1000228.DNG" if name == typ246 else name
                    original = f"{date}/{digest[:16]}_{filename}"
                    record = output / "metadata" / f"{digest}.json"
                    data = json.loads(record.read_text())
                    self.assertEqual(data["original"], original)
                    self.assertEqual(phototek.sha256(output / original), digest)
                    self.assertEqual(data["filename"], filename)
                    self.assertIn(f"<h2>{filename}</h2>", sheet)
                    camera = "LEICA M MONOCHROM (Typ 246)" if name == typ246 else "LEICA M11 Monochrom"
                    self.assertEqual(data["tags"]["IFD0:Model"], camera)
                    self.assertIn("DateTimeOriginal", data["date_source"])
                    self.assertEqual(data["custom"], {"set": "Leica"})
                    self.assertEqual(data["author"], "Alexandre Dulaunoy")
                    self.assertEqual(data["license"], "CC BY-SA 4.0")
                    preview = f"previews/{digest}.jpg"
                    self.assertTrue((output / preview).read_bytes().startswith(b"\xff\xd8\xff"))
                    if name == typ246:
                        fallback = phototek.read_tags(output / preview)
                        self.assertEqual(fallback["File:ImageWidth"], 1472)
                        if find_spec("rawpy") and find_spec("PIL"):
                            cached = data["jpeg_cache"]
                            self.assertEqual(cached["width"], 3840)
                            self.assertIn(f'src="{cached["path"]}"', sheet)
                            rendered = phototek.read_tags(output / cached["path"])
                            self.assertEqual(rendered["File:ImageWidth"], 3840)
                            self.assertEqual(rendered["IFD0:Artist"], "Alexandre Dulaunoy")
                    else:
                        self.assertNotIn("jpeg_cache", data)
                    tags = json.loads(subprocess.check_output([
                        "exiftool", "-j", "-G1", "-Artist", "-Creator", "-UsageTerms",
                        output / preview,
                    ]))[0]
                    self.assertEqual(tags["IFD0:Artist"], "Alexandre Dulaunoy")
                    self.assertEqual(tags["XMP-dc:Creator"], "Alexandre Dulaunoy")
                    self.assertEqual(tags["XMP-xmpRights:UsageTerms"], "CC BY-SA 4.0")
                    for link in (preview, original, f"metadata/{digest}.json"):
                        self.assertIn(link, sheet)
