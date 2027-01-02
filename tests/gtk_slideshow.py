# SPDX-License-Identifier: AGPL-3.0-only
"""GTK integration test. Run on a 1600 x 1000 virtual display with the system Python."""

import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from extensions import slideshow
from tests.test_jpeg import JPEG


class StartupTests(unittest.TestCase):
    def test_first_frame_uses_target_size(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "first.jpg"
            path.write_bytes(JPEG)
            slide = slideshow.Slide(path, datetime(2025, 1, 1), path.name, "", "", "", 1)
            for options, size in [([], (1600, 1000)), (["--windowed"], (960, 640))]:
                with self.subTest(options=options), patch.object(
                    slideshow, "load_image", wraps=slideshow.load_image
                ) as load:
                    args = slideshow.parse_args([temp, "--once", "--interval", "0.1", *options])
                    self.assertEqual(slideshow.play(args, [slide]), 0)
                    # The final window size alone would miss a smaller first frame.
                    self.assertEqual([call.args[2:] for call in load.call_args_list], [size])
