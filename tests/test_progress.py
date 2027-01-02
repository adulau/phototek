# SPDX-License-Identifier: AGPL-3.0-only
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import phototek


class ProgressTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.card = Path(temp.name) / "card"
        self.card.mkdir()
        self.output = Path(temp.name) / "archive"

    def run_cli(self, *options, terminal=False, expected=0):
        stdout, stderr = io.StringIO(), io.StringIO()
        stdout.isatty = stderr.isatty = lambda: terminal
        clock = 0

        def read_tags(path):
            nonlocal clock
            clock += 3
            if path.name == "broken.jpg":
                raise ValueError("invalid photo")
            return {"File:FileType": "JPEG"}

        with (redirect_stdout(stdout), redirect_stderr(stderr),
              patch.object(sys, "argv", ["phototek", str(self.card), str(self.output), *options]),
              patch("phototek.shutil.which", return_value="exiftool"),
              patch("phototek.shutil.get_terminal_size", return_value=os.terminal_size((80, 24))),
              patch("phototek.monotonic", side_effect=lambda: clock),
              patch("phototek.read_tags", side_effect=read_tags)):
            self.assertEqual(phototek.main(), expected, stderr.getvalue())
        return stdout.getvalue(), stderr.getvalue()

    def test_terminal_resume_estimates_only_pending_work(self):
        (self.card / "old.jpg").write_bytes(b"old")
        self.run_cli()
        nested = self.card / "DCIM"
        nested.mkdir()
        (nested / "one.JPG").write_bytes(b"one")
        (nested / "two.jpeg").write_bytes(b"two")
        (self.card / "ignore.txt").touch()
        (self.card / "directory.dng").mkdir()
        (self.card / "link.jpg").symlink_to(self.card / "old.jpg")

        out, err = self.run_cli(terminal=True)
        self.assertIn("\r[", err)
        self.assertIn("33% 0 processed 1 skipped 2 remaining ETA --:--:--", err)
        self.assertIn("66% 1 processed 1 skipped 1 remaining ETA 00:00:03", err)
        self.assertIn("100% 2 processed 1 skipped 0 remaining ETA 00:00:00", err)
        self.assertIn("\nBuilding contact sheet...", err)
        self.assertEqual(out, "Processed 2, skipped 1 unchanged, failed 0.\n")
        self.assertTrue(all(len(line) < 80 for line in err.splitlines()))

        with patch("phototek.import_photo", side_effect=AssertionError("processed a skipped file")):
            _, err = self.run_cli(terminal=True)
        self.assertIn("100% 0 processed 3 skipped 0 remaining ETA 00:00:00", err)
        _, err = self.run_cli("--force", terminal=True)
        self.assertIn("100% 3 processed 0 skipped 0 remaining", err)

    def test_redirected_output_and_overrides(self):
        (self.card / "one.jpg").write_bytes(b"one")
        out, err = self.run_cli()
        self.assertIn("one.jpg -> ", out)
        self.assertEqual(err, "")
        out, err = self.run_cli("--progress", "--force")
        self.assertIn("one.jpg -> ", out)
        self.assertNotIn("\r", err)
        self.assertIn("100% 1 processed 0 skipped 0 remaining", err)
        out, err = self.run_cli("--no-progress", "--force", terminal=True)
        self.assertIn("one.jpg -> ", out)
        self.assertEqual(err, "")

    def test_empty_and_failed_imports(self):
        _, err = self.run_cli("--progress")
        self.assertIn("0 processed 0 skipped 0 remaining ETA 00:00:00", err)
        (self.card / "broken.jpg").touch()
        out, err = self.run_cli(terminal=True, expected=1)
        self.assertIn("broken.jpg: invalid photo\n", err)
        self.assertIn("100% 0 processed 0 skipped 0 remaining 1 failed ETA 00:00:00", err)
        self.assertIn("failed 1.", out)

    def test_narrow_bar_and_long_estimate(self):
        status = phototek.ImportProgress(True, total=1000, processed=10, skipped=890)
        self.assertIn("ETA 01:01:40", status.bar(370, 100))
        self.assertLess(len(status.bar(370, 48)), 48)

    def test_interrupt_finishes_the_terminal_line_without_claiming_completion(self):
        (self.card / "photo.jpg").touch()
        stream = io.StringIO()
        stream.isatty = lambda: True
        with (redirect_stderr(stream), patch("phototek.shutil.which", return_value="exiftool"),
              patch("phototek.import_photo", side_effect=KeyboardInterrupt),
              self.assertRaises(KeyboardInterrupt)):
            phototek.archive(self.card, self.output, {})
        self.assertTrue(stream.getvalue().endswith("\n"))
        self.assertNotIn("100%", stream.getvalue())
