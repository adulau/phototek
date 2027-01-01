# SPDX-License-Identifier: AGPL-3.0-only
import json
import shutil
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import phototek
from tests.test_jpeg import JPEG

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


def make_sheet(root, large=False):
    metadata = root / "metadata"
    metadata.mkdir()
    (root / "photos").mkdir()
    records = [
        ("2025-01-01", "A & B", '35" lens'),
        ("2025-01-02", "A & B", "50 mm"),
        ("2025-01-02", "C", "50 mm"),
        ("2025-01-03", "", ""),
    ]
    if large:
        records += [("2024-12-01", "C", "85 mm")] * (phototek.PAGE_SIZE + 1)
        records.append(("2024-09-10", "Old camera", "35 mm"))
    for i, (day, camera, lens) in enumerate(records):
        photo = {
            "sha256": f"{i:064x}",
            "filename": f"{i}.jpg",
            "original": f"photos/{i}.jpg",
            "taken_at": day + "T23:59:59",
            "date_source": "mtime",
            "tags": {"File:FileType": "JPEG", "IFD0:Model": camera, "ExifIFD:LensModel": lens,
                     "ExifIFD:Comment": "Late summer" if day == "2024-09-10" else ""},
            "custom": {"city": "Paris" if i else "Brussels", "note": "</script><b>test</b>",
                       "trip": "Coast" if i in (0, 2, 124, 125) else "Mountains"},
            "author": "",
            "license": "",
        }
        (root / photo["original"]).write_bytes(JPEG)
        (metadata / f"{photo['sha256']}.json").write_text(json.dumps(photo))
    phototek.archive(None, root, {})
    return (root / "index.html").read_text(encoding="utf-8")


class SheetTests(unittest.TestCase):
    def test_archive_totals_cover_all_months_and_only_originals(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            html = make_sheet(root, large=True)
            self.assertIn("<dt>Total photos</dt><dd>126</dd>", html)
            self.assertIn("<dt>Cameras</dt><dd>3</dd>", html)
            self.assertIn("<dt>Lenses</dt><dd>4</dd>", html)
            self.assertIn(f'title="{126 * len(JPEG):,} bytes"', html)
            self.assertNotIn("1 unavailable", html)

            (root / "photos/0.jpg").rename(root / "previews/0.jpg")
            phototek.archive(None, root, {})
            rebuilt = (root / "index.html").read_text(encoding="utf-8")
            self.assertIn("<dt>Total photos</dt><dd>126</dd>", rebuilt)
            self.assertIn(f'title="{125 * len(JPEG):,} bytes"', rebuilt)
            self.assertIn("1 unavailable", rebuilt)

    def test_empty_archive_and_size_units(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "metadata").mkdir()
            phototek.archive(None, root, {})
            html = (root / "index.html").read_text(encoding="utf-8")
            for label in ("Total photos", "Cameras", "Lenses"):
                self.assertIn(f"<dt>{label}</dt><dd>0</dd>", html)
            self.assertIn('title="0 bytes">0 B', html)
        self.assertEqual(phototek.format_size(1024), "1.0 KiB")
        self.assertEqual(phototek.format_size(193_843_200), "184.9 MiB")
        self.assertEqual(phototek.format_size(2**40), "1.0 TiB")

    def test_footer_tracks_generation_date_across_rebuilds(self):
        with tempfile.TemporaryDirectory() as temp, patch("phototek.date") as clock:
            root = Path(temp)
            clock.today.return_value = date(2026, 5, 14)
            html = make_sheet(root, large=True)
            self.assertEqual(html.count('href="https://github.com/adulau/phototek"'), 1)
            self.assertIn('<time datetime="2026-05-14">2026-05-14</time>', html)

            clock.today.return_value = date(2026, 5, 15)
            phototek.archive(None, root, {})
            rebuilt = (root / "index.html").read_text(encoding="utf-8")
            self.assertIn('<time datetime="2026-05-15">2026-05-15</time>', rebuilt)
            self.assertNotIn("2026-05-14", rebuilt)

    def test_rebuild_splits_by_month_and_limits_page_size(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            html = make_sheet(root, large=True)
            self.assertEqual(html.count("<article>"), 4)
            self.assertNotIn("Late summer", html)
            self.assertNotIn("</script><b>test", html)
            chunks = root / "metadata" / "sheets"
            self.assertEqual(sorted(p.name for p in chunks.iterdir()),
                             ["2024-09-1.js", "2024-12-1.js", "2024-12-2.js"])
            self.assertIn("Late summer", (chunks / "2024-09-1.js").read_text())


@unittest.skipUnless(sync_playwright and shutil.which("chromium"), "requires Playwright and Chromium")
class BrowserTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        playwright = self.enterContext(sync_playwright())
        browser = playwright.chromium.launch(executable_path=shutil.which("chromium"))
        self.addCleanup(browser.close)
        self.page = browser.new_page(offline=True, timezone_id="Asia/Tokyo")
        self.page.set_default_timeout(5000)

    def test_offline_filters(self):
        page = self.page
        page.set_content(make_sheet(self.root))
        visible = page.locator("article:visible h2")
        camera = page.get_by_role("combobox", name="Camera")
        lens = page.get_by_role("combobox", name="Lens")
        self.assertEqual(camera.locator("option").count(), 4)
        self.assertEqual(lens.locator("option").count(), 4)
        page.get_by_label("From").fill("2025-01-02")
        self.assertEqual(visible.count(), 3)
        page.get_by_label("To", exact=True).fill("2025-01-02")
        self.assertEqual(visible.count(), 2)
        camera.select_option("A & B")
        lens.select_option("50 mm")
        self.assertEqual(visible.all_text_contents(), ["1.jpg"])
        page.get_by_role("searchbox", name="Search photos").fill("PARIS")
        self.assertEqual(page.locator("#count").inner_text(), "1 / 4")
        lens.select_option('35" lens')
        self.assertEqual(visible.count(), 0)
        self.assertIn("No photos match", page.locator("#message").inner_text())
        page.get_by_role("button", name="Clear filters").click()
        self.assertEqual(visible.count(), 4)
        self.assertEqual(page.locator("#count").inner_text(), "4")
        lens.select_option("Unknown lens")
        self.assertEqual(visible.all_text_contents(), ["3.jpg"])

    def open_sheet(self):
        def serve(route):
            path = self.root / urlsplit(route.request.url).path.lstrip("/")
            if path.is_file():
                route.fulfill(path=path)
            else:
                route.abort()

        # Serve generated files to the offline browser with no network or server.
        self.page.route("**/*", serve)
        self.page.goto("http://localhost/index.html")

    def test_viewer_follows_filtered_matches_across_months(self):
        page = self.page
        make_sheet(self.root, large=True)
        self.open_sheet()
        page.get_by_label("From").fill("2024-12-01")
        page.get_by_label("To", exact=True).fill("2025-01-02")
        page.get_by_role("combobox", name="Camera").select_option("C")
        search = page.get_by_role("searchbox", name="Search photos")
        search.fill("Coast")
        page.get_by_text("2 / 126", exact=True).wait_for()
        first = page.locator("article:visible .frame a")
        first.click()
        viewer = page.get_by_role("dialog", name="Photo viewer")
        self.assertEqual(viewer.locator("strong").inner_text(), "2.jpg")
        self.assertTrue(viewer.get_by_label("Previous photo").is_disabled())
        page.keyboard.press("ArrowRight")
        self.assertEqual(viewer.locator("strong").inner_text(), "124.jpg")
        self.assertTrue(viewer.get_by_label("Next photo").is_disabled())
        self.assertEqual(viewer.locator("#position").inner_text(), "2 / 2")
        page.keyboard.press("ArrowLeft")
        self.assertEqual(viewer.locator("strong").inner_text(), "2.jpg")
        viewer.get_by_label("Next photo").click()
        page.keyboard.press("ArrowLeft")
        self.assertEqual(viewer.locator("strong").inner_text(), "2.jpg")
        page.keyboard.press("ArrowRight")
        page.keyboard.press("Escape")
        viewer.wait_for(state="hidden")
        self.assertEqual(search.input_value(), "Coast")
        self.assertEqual(page.locator("#period").input_value(), "0")
        self.assertEqual(page.locator("article:visible h2").all_text_contents(), ["2.jpg"])
        self.assertTrue(first.evaluate("link => document.activeElement === link"))
        page.get_by_role("combobox", name="Lens").select_option("85 mm")
        page.locator("article:visible .frame a").click()
        self.assertEqual(viewer.locator("strong").inner_text(), "124.jpg")
        self.assertEqual(viewer.locator("#position").inner_text(), "1 / 1")
        viewer.get_by_label("Close viewer").click()
        self.assertEqual(page.locator("#period").input_value(), "2")
        self.assertEqual(page.get_by_role("combobox", name="Lens").input_value(), "85 mm")

    def test_viewer_without_fullscreen_api_skips_missing_previews(self):
        page = self.page
        make_sheet(self.root)
        path = self.root / "metadata" / f"{1:064x}.json"
        photo = json.loads(path.read_text())
        photo["tags"]["File:FileType"] = "DNG"
        path.write_text(json.dumps(photo))
        phototek.archive(None, self.root, {})
        page.add_init_script('Object.defineProperty(document, "fullscreenEnabled", {value: false})')
        page.set_viewport_size({"width": 375, "height": 800})
        self.open_sheet()
        page.locator(".frame a").first.click()
        viewer = page.locator("#viewer")
        self.assertEqual(viewer.bounding_box(), {"x": 0, "y": 0, "width": 375, "height": 800})
        self.assertEqual(viewer.locator("#position").inner_text(), "1 / 3")
        page.keyboard.press("ArrowRight")
        page.keyboard.press("ArrowRight")
        self.assertEqual(viewer.locator("strong").inner_text(), "0.jpg")
        page.wait_for_function('document.querySelector("#viewer img").naturalWidth === 12')
        viewer.get_by_label("Close viewer").click()
        self.assertEqual(page.locator("article:visible").count(), 4)

    def test_month_navigation_global_search_and_metadata(self):
        page = self.page
        make_sheet(self.root, large=True)
        self.open_sheet()
        self.assertEqual(page.locator("#period optgroup").count(), 2)
        stats = page.get_by_role("contentinfo").locator("dd")
        totals = stats.all_text_contents()
        self.assertEqual(totals, ["126", "19.6 KiB", "3", "4"])
        page.locator("#older").click()
        page.wait_for_function("document.querySelectorAll('article').length === 120")
        page.locator("#older").click()
        page.wait_for_function("document.querySelectorAll('article').length === 1")
        page.get_by_role("searchbox", name="Search photos").fill("Late summer")
        page.locator("article").get_by_text("Old camera", exact=True).wait_for()
        self.assertEqual(page.locator("#count").inner_text(), "1 / 126")
        self.assertEqual(stats.all_text_contents(), totals)
        page.get_by_role("button", name="Metadata").click()
        table = page.get_by_role("table")
        self.assertIn("Late summer", table.inner_text())
        self.assertIn("</script><b>test</b>", table.inner_text())
        page.get_by_label("Find metadata").fill("ExifIFD:Comment")
        self.assertEqual(table.locator("td:visible").all_text_contents(), ["Late summer"])
        page.get_by_role("button", name="Close").click()
        page.get_by_role("button", name="Clear filters").click()
        page.wait_for_function("document.querySelectorAll('article').length === 4")
        page.get_by_label("From").fill("2024-12-01")
        page.get_by_label("To", exact=True).fill("2024-12-01")
        page.wait_for_function("document.querySelectorAll('article').length === 120")
        self.assertEqual(page.locator("#count").inner_text(), "121 / 126")
