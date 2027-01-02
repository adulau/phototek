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

    def test_steidl_renders_with_the_bundled_typefaces(self):
        import gi
        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk

        labels = {}
        destroy = Gtk.Window.destroy

        def inspect(widget):
            if isinstance(widget, Gtk.Label) and widget.get_visible():
                # Check the resolved face, since a CSS family name can silently fall back.
                context = widget.get_layout().get_context()
                face = context.load_font(context.get_font_description())
                labels[widget.get_name()] = (widget.get_text(), face.describe().get_family())
            if isinstance(widget, Gtk.Container):
                for child in widget.get_children():
                    inspect(child)

        def finish(window):
            try:
                inspect(window)
            finally:
                destroy(window)

        with tempfile.TemporaryDirectory() as temp, patch.object(Gtk.Window, "destroy", finish):
            path = Path(temp) / "first.jpg"
            path.write_bytes(JPEG)
            slide = slideshow.Slide(path, datetime(2025, 1, 1), "Liège.DNG", "M11", "50 mm", "Zoë", 1)
            args = slideshow.parse_args([temp, "--theme", "steidl", "--captions", "--once", "--interval", "0.2"])
            self.assertEqual(slideshow.play(args, [slide]), 0)
        self.assertEqual(labels["title"], ("Liège.DNG", "Lexend"))
        self.assertEqual(labels["date"], ("2025-01-01", "Lexend"))
        self.assertEqual(labels["subtitle"], ("M11 · 50 mm · Zoë", "Literata"))
