# SPDX-License-Identifier: AGPL-3.0-only
import base64
import json
import shutil
import tempfile
import unittest
from datetime import date
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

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


def add_pair(root):
    """Pair the newest JPEG with a DNG that has a preview and a render."""
    digest = f"{500:064x}"
    sidecar = root / "metadata" / f"{3:064x}.json"
    jpg = json.loads(sidecar.read_text())
    jpg["filename"] = "Street #1.JpEg"
    jpg["original"] = "photos/Street #1.JpEg"
    jpg["custom"]["place"] = "JPG-only field"
    jpg["tags"].update({"File:ImageWidth": 4000, "File:ImageHeight": 3000})
    (root / "photos/3.jpg").rename(root / jpg["original"])
    sidecar.write_text(json.dumps(jpg))
    cached = f"jpeg-cache/{digest}.jpg"
    raw = dict(jpg, sha256=digest, filename="street #1.DNG", original="photos/street #1.DNG",
               tags={"File:FileType": "DNG", "IFD0:Orientation": 6}, custom={"place": "Raw field"},
               jpeg_cache={"path": cached, "bytes": len(JPEG), "width": 3840, "height": 2567, "quality": 92})
    (root / raw["original"]).write_bytes(b"raw")
    (root / "jpeg-cache").mkdir()
    (root / cached).write_bytes(JPEG)
    (root / "previews" / f"{digest}.jpg").write_bytes(JPEG)
    (root / "metadata" / f"{digest}.json").write_text(json.dumps(raw))
    return raw, jpg


def file_bytes(root):
    return sum(path.stat().st_size for path in root.rglob("*") if not path.is_symlink() and path.is_file())


class SheetTests(unittest.TestCase):
    def test_steidl_fonts_travel_with_the_index_even_when_classic_is_default(self):
        with tempfile.TemporaryDirectory() as temp:
            html = make_sheet(Path(temp), large=True)
        fonts = phototek.THEME_DIR / "fonts"
        steidl = html.split('<style data-theme="steidl" media="not all">', 1)[1].split("</style>", 1)[0]
        self.assertIn((fonts / "OFL.txt").read_text(encoding="utf-8"), steidl)
        self.assertNotIn('url("fonts/', steidl)
        for name in ("Lexend-Regular", "Lexend-Bold", "Literata-Regular"):
            encoded = base64.b64encode((fonts / f"{name}.woff2").read_bytes()).decode("ascii")
            url = f"data:font/woff2;base64,{encoded}"
            self.assertEqual(steidl.count(url), 1, name)
            self.assertEqual(html.count(url), 1, name)

    def assert_archive_size(self, root):
        size = file_bytes(root)
        html = (root / "index.html").read_text(encoding="utf-8")
        self.assertIn(f'aria-controls="storage" title="{size:,} bytes"', html)
        self.assertIn(f"Archive size<strong>{phototek.format_size(size)}</strong>", html)
        self.assertIn(f'<th scope="row">All files</th><td>{phototek.format_size(size)}</td><td>{size:,}</td>', html)

    def test_archive_size_counts_the_final_index_caches_and_all_pages_once(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            make_sheet(root, large=True)
            self.assert_archive_size(root)
            add_pair(root)
            folder = root / "Été & <test>"
            folder.mkdir()
            (folder / "extra").write_bytes(b"extra")
            (root / "notes.txt").write_bytes(b"notes")
            (root / "duplicate").symlink_to(root / "notes.txt")
            (root / "loop").symlink_to(root, target_is_directory=True)
            with (root / "index.html").open("ab") as previous:
                previous.write(b" " * 5000)
            phototek.archive(None, root, {})
            self.assert_archive_size(root)
            html = (root / "index.html").read_text(encoding="utf-8")
            self.assertIn("Été &amp; &lt;test&gt;/", html)
            self.assertIn(f'title="{126 * len(JPEG) + 3:,} bytes"', html)
            self.assertNotIn("unavailable</em>", html)
            shutil.rmtree(root / "jpeg-cache")
            phototek.archive(None, root, {})
            self.assert_archive_size(root)

    def test_inaccessible_folder_marks_only_the_archive_size_as_incomplete(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            make_sheet(root)
            blocked = root / "inaccessible"
            blocked.mkdir()
            scan = phototek.os.scandir

            def restricted_scan(path):
                if str(path) == str(blocked):
                    raise PermissionError
                return scan(path)

            with patch("phototek.os.scandir", restricted_scan):
                phototek.archive(None, root, {})
            html = (root / "index.html").read_text(encoding="utf-8")
            footer = html.split('<footer class="sheet-footer">')[1].split("</footer>")[0]
            self.assertEqual(footer.count("1 unavailable"), 1)
            self.assertIn("1 unavailable", footer.split("Archive size")[1].split("</button>")[0])

    def test_group_before_pagination_and_count_all_original_bytes(self):
        with tempfile.TemporaryDirectory() as temp, patch("phototek.PAGE_SIZE", 4):
            root = Path(temp)
            make_sheet(root)
            raw, jpg = add_pair(root)
            phototek.archive(None, root, {})
            html = (root / "index.html").read_text()
            self.assertEqual(html.count("<article>"), 4)
            self.assertIn("Total photos<strong>4</strong>", html)
            self.assertIn(f'title="{4 * len(JPEG) + 3} bytes"', html)
            self.assertEqual(html.count("<a download"), 5)
            self.assertIn('src="photos/Street%20%231.JpEg"', html)
            self.assertIn('download href="photos/street%20%231.DNG"', html)
            self.assertIn('download href="photos/Street%20%231.JpEg"', html)
            self.assertFalse((root / "metadata/sheets").exists())
            for record in (raw, jpg):
                path = root / "metadata" / (record["sha256"] + ".json")
                self.assertEqual(json.loads(path.read_text()), record)

    def test_conflicting_serials_and_distinct_captures_stay_separate(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            make_sheet(root)
            _, jpg = add_pair(root)
            for i, serial in [(3, "123"), (400, "456")]:
                jpg["sha256"] = f"{i:064x}"
                jpg["tags"]["ExifIFD:SerialNumber"] = serial
                (root / "metadata" / (jpg["sha256"] + ".json")).write_text(json.dumps(jpg))
            phototek.archive(None, root, {})
            self.assertEqual((root / "index.html").read_text().count("<article>"), 6)

    def test_reimported_cache_follows_dng_across_months(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            make_sheet(root, large=True)
            raw, jpg = add_pair(root)
            jpg.update(filename=raw["sha256"] + ".jpg", taken_at="2026-02-01T12:00:00")
            jpg["tags"] = {"File:FileType": "JPEG"}
            (root / "metadata" / (jpg["sha256"] + ".json")).write_text(json.dumps(jpg))
            phototek.archive(None, root, {})
            html = (root / "index.html").read_text()
            self.assertEqual(html.count("<article>"), 4)
            self.assertIn('Total photos<strong>126</strong>', html)
            self.assertIn(f'src="{raw["jpeg_cache"]["path"]}"', html)
            self.assertIn("Cache JPG ↓", html)
            self.assertNotIn('"month":"2026-02"', html)
            self.assertIn('"month":"2025-01"', html)

    def test_archive_totals_cover_all_months_and_only_originals(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            html = make_sheet(root, large=True)
            self.assertIn("Total photos<strong>126</strong>", html)
            self.assertIn("Cameras<strong>3</strong>", html)
            self.assertIn("Lenses<strong>4</strong>", html)
            self.assertIn(f'title="{126 * len(JPEG):,} bytes"', html)
            self.assertNotIn("1 unavailable", html)

            (root / "photos/0.jpg").rename(root / "previews/0.jpg")
            phototek.archive(None, root, {})
            rebuilt = (root / "index.html").read_text(encoding="utf-8")
            self.assertIn("Total photos<strong>126</strong>", rebuilt)
            self.assertIn(f'title="{125 * len(JPEG):,} bytes"', rebuilt)
            self.assertIn("1 unavailable", rebuilt)

    def test_empty_archive_and_size_units(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "metadata").mkdir()
            phototek.archive(None, root, {})
            html = (root / "index.html").read_text(encoding="utf-8")
            for label in ("Total photos", "Cameras", "Lenses"):
                self.assertIn(f"{label}<strong>0</strong>", html)
            self.assertIn('title="0 bytes"', html)
            self.assertIn("Original size<strong>0 B</strong>", html)
            self.assert_archive_size(root)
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
        self.page = browser.new_page(offline=True, timezone_id="Asia/Tokyo", locale="en-US")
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
            path = self.root / unquote(urlsplit(route.request.url).path.lstrip("/"))
            if path.is_file():
                route.fulfill(path=path)
            else:
                route.abort()

        # Serve generated files to the offline browser with no network or server.
        self.page.route("**/*", serve)
        self.page.goto("http://localhost/index.html")

    def test_offline_theme_switch_preserves_filters_and_survives_reload(self):
        page = self.page
        make_sheet(self.root, large=True)
        self.open_sheet()
        picker = page.get_by_role("combobox", name="Theme")
        mode = page.get_by_role("combobox", name="Mode")
        themes = picker.locator("option").all_text_contents()
        self.assertIn("Fondation", themes)
        self.assertNotIn("Dark", themes)
        self.assertNotIn("System", themes)
        self.assertEqual(mode.locator("option").all_text_contents(), ["Light", "Dark", "System"])
        self.assertEqual(picker.input_value(), "classic")
        self.assertEqual(mode.input_value(), "light")
        self.assertEqual(page.evaluate("getComputedStyle(document.body).colorScheme"), "light")
        camera = page.get_by_role("combobox", name="Camera")
        camera.select_option("C")
        page.locator("#period").select_option("2")
        page.locator("article h2", has_text="124.jpg").wait_for()
        mode.select_option("dark")
        picker.select_option("fondation")
        self.assertEqual(page.evaluate("getComputedStyle(document.body).colorScheme"), "dark")
        self.assertEqual(camera.input_value(), "C")
        self.assertEqual(page.locator("#period").input_value(), "2")
        self.assertEqual(page.locator("article:visible h2").all_text_contents(), ["124.jpg"])
        page.get_by_role("button", name="Clear filters").click()
        self.assertEqual((picker.input_value(), mode.input_value()), ("fondation", "dark"))
        page.reload()
        self.assertEqual((picker.input_value(), mode.input_value()), ("fondation", "dark"))
        picker.select_option("classic")
        self.assertEqual(page.evaluate("getComputedStyle(document.body).colorScheme"), "dark")
        mode.select_option("light")
        self.assertEqual(page.evaluate("getComputedStyle(document.body).colorScheme"), "light")

    def test_system_mode_tracks_live_changes_and_remembers_the_mode(self):
        page = self.page
        make_sheet(self.root)
        self.open_sheet()
        picker = page.get_by_role("combobox", name="Mode")

        def appearance():
            return page.evaluate("""() => {
                const style = getComputedStyle(document.body);
                return [style.colorScheme, style.backgroundColor, style.color];
            }""")

        page.emulate_media(color_scheme="dark")
        classic = appearance()
        self.assertEqual(classic[0], "light")
        picker.select_option("dark")
        page.emulate_media(color_scheme="light")
        dark = appearance()
        self.assertEqual(dark[0], "dark")
        picker.select_option("system")
        self.assertEqual(appearance(), classic)
        page.get_by_role("combobox", name="Camera").select_option("A & B")
        page.emulate_media(color_scheme="dark")
        self.assertEqual(appearance(), dark)
        self.assertEqual(page.locator("#count").inner_text(), "2 / 4")
        page.reload()
        self.assertEqual(picker.input_value(), "system")
        self.assertEqual(appearance(), dark)
        page.emulate_media(color_scheme="light")
        self.assertEqual(appearance(), classic)

    def test_fondation_modes_override_system_and_keep_filtered_photos_hidden(self):
        page = self.page
        page.set_viewport_size({"width": 320, "height": 740})
        page.emulate_media(color_scheme="light")
        page.set_content(make_sheet(self.root))
        page.get_by_role("combobox", name="Theme").select_option("fondation")
        mode = page.get_by_role("combobox", name="Mode")
        page.get_by_role("combobox", name="Camera").select_option("C")
        card = page.locator("article:visible")

        def appearance():
            return card.evaluate("el => [getComputedStyle(el).colorScheme, getComputedStyle(el).backgroundColor]")

        light = appearance()
        self.assertEqual(light[0], "light")
        mode.select_option("dark")
        dark = appearance()
        self.assertEqual(dark[0], "dark")
        self.assertNotEqual(light[1], dark[1])
        page.emulate_media(color_scheme="dark")
        self.assertEqual(appearance(), dark)
        mode.select_option("light")
        self.assertEqual(appearance(), light)
        mode.select_option("system")
        self.assertEqual(appearance(), dark)
        page.emulate_media(color_scheme="light")
        self.assertEqual(appearance(), light)
        self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), 320)
        self.assertEqual(card.locator("h2").inner_text(), "2.jpg")

    def test_leica_keeps_the_red_dot_in_system_and_fixed_modes(self):
        make_sheet(self.root)
        phototek.archive(None, self.root, {}, theme="leica")
        page = self.page
        page.set_viewport_size({"width": 320, "height": 740})
        page.emulate_media(color_scheme="light")
        self.open_sheet()
        mode = page.get_by_role("combobox", name="Mode")
        self.assertEqual(page.get_by_role("combobox", name="Theme").input_value(), "leica")
        self.assertEqual(mode.input_value(), "system")

        def appearance():
            return page.evaluate("""() => {
                const body = getComputedStyle(document.body);
                const dot = getComputedStyle(document.querySelector("header"), "::before");
                return [body.colorScheme, body.backgroundColor, dot.backgroundColor];
            }""")

        light = appearance()
        self.assertEqual(light, ["light", "rgb(255, 255, 255)", "rgb(230, 0, 18)"])
        page.emulate_media(color_scheme="dark")
        dark = appearance()
        self.assertEqual(dark, ["dark", "rgb(10, 10, 10)", light[2]])
        mode.select_option("light")
        self.assertEqual(appearance(), light)
        page.emulate_media(color_scheme="light")
        mode.select_option("dark")
        self.assertEqual(appearance(), dark)
        self.assertEqual(page.locator("article img").first.evaluate("img => getComputedStyle(img).filter"), "none")
        self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), 320)

    def test_magnum_features_the_first_match_across_modes(self):
        make_sheet(self.root)
        phototek.archive(None, self.root, {}, theme="magnum")
        page = self.page
        page.emulate_media(color_scheme="light")
        self.open_sheet()
        mode = page.get_by_role("combobox", name="Mode")
        self.assertEqual(page.get_by_role("combobox", name="Theme").input_value(), "magnum")
        self.assertEqual(mode.input_value(), "system")

        def palette():
            return page.evaluate("""() => [
                getComputedStyle(document.body).backgroundColor,
                getComputedStyle(document.querySelector("article time")).color
            ]""")

        cards = page.locator("article:visible")
        first = cards.first
        self.assertEqual(first.locator("h2").inner_text(), "3.jpg")
        lead_width = first.locator(".frame").bounding_box()["width"]
        page.get_by_role("combobox", name="Camera").select_option("A & B")
        light = palette()
        page.emulate_media(color_scheme="dark")
        dark = palette()
        self.assertNotEqual(light, dark)
        mode.select_option("light")
        self.assertEqual(palette(), light)
        page.emulate_media(color_scheme="light")
        mode.select_option("dark")
        self.assertEqual(palette(), dark)
        self.assertEqual(cards.locator("h2").all_text_contents(), ["1.jpg", "0.jpg"])
        self.assertEqual(first.locator(".frame").bounding_box()["width"], lead_width)
        self.assertLess(cards.last.locator(".frame").bounding_box()["width"], lead_width)

        page.set_viewport_size({"width": 320, "height": 740})
        self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), 320)
        self.assertEqual(first.locator(".frame").bounding_box()["width"], first.bounding_box()["width"])

    def test_switch_to_steidl_loads_the_manual_pairing_offline(self):
        page = self.page
        requests = []
        page.on("request", lambda request: requests.append(request.resource_type))
        page.set_content(make_sheet(self.root))
        picker = page.get_by_role("combobox", name="Theme")
        original = page.locator("h1").evaluate("el => getComputedStyle(el).fontFamily")
        picker.select_option("steidl")
        families = page.evaluate("""async () => {
            await document.fonts.ready;
            return Array.from(document.fonts, face => [face.family, face.status]);
        }""")
        self.assertIn(["Lexend", "loaded"], families)
        self.assertIn(["Literata", "loaded"], families)
        for selector, family in [("h1", "Lexend"), ("article h2", "Lexend"), ("article .custom", "Literata")]:
            font = page.locator(selector).first.evaluate("el => getComputedStyle(el).fontFamily")
            self.assertEqual(font.split(",")[0], family)
        self.assertNotIn("font", requests)
        picker.select_option("classic")
        self.assertEqual(page.locator("h1").evaluate("el => getComputedStyle(el).fontFamily"), original)

    def test_steidl_modes_and_responsive_dates_preserve_the_selection(self):
        make_sheet(self.root)
        phototek.archive(None, self.root, {}, theme="steidl")
        page = self.page
        page.emulate_media(color_scheme="light")
        self.open_sheet()
        mode = page.get_by_role("combobox", name="Mode")
        self.assertEqual(page.get_by_role("combobox", name="Theme").input_value(), "steidl")
        self.assertEqual(mode.input_value(), "system")
        page.get_by_role("combobox", name="Camera").select_option("C")
        card = page.locator("article:visible")
        stamp = card.locator("time")

        def palette():
            return stamp.evaluate("""el => [
                getComputedStyle(document.body).backgroundColor, getComputedStyle(el).color
            ]""")

        light = ["rgb(255, 255, 255)", "rgb(180, 40, 26)"]
        dark = ["rgb(20, 20, 20)", "rgb(255, 136, 123)"]
        self.assertEqual(palette(), light)
        page.emulate_media(color_scheme="dark")
        self.assertEqual(palette(), dark)
        mode.select_option("light")
        self.assertEqual(palette(), light)
        page.emulate_media(color_scheme="light")
        mode.select_option("dark")
        self.assertEqual(palette(), dark)
        self.assertEqual(stamp.evaluate("el => getComputedStyle(el).writingMode"), "vertical-rl")
        page.set_viewport_size({"width": 320, "height": 740})
        self.assertEqual(stamp.evaluate("el => getComputedStyle(el).writingMode"), "horizontal-tb")
        self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), 320)
        self.assertEqual(card.locator("h2").inner_text(), "2.jpg")

    def test_legacy_theme_choices_migrate_to_two_menus(self):
        make_sheet(self.root)
        self.open_sheet()
        theme = self.page.get_by_role("combobox", name="Theme")
        mode = self.page.get_by_role("combobox", name="Mode")
        for saved, expected in [("dark", ("classic", "dark")), ("system", ("classic", "system")),
                                ("classic", ("classic", "light")), ("fondation", ("fondation", "system"))]:
            self.page.evaluate('value => localStorage.setItem("phototek.theme:/index.html", value)', saved)
            self.page.reload()
            self.assertEqual((theme.input_value(), mode.input_value()), expected)

    def test_custom_theme_is_embedded_and_switches_without_storage(self):
        make_sheet(self.root)
        with tempfile.TemporaryDirectory() as temp:
            themes = Path(temp)
            shutil.copy(phototek.THEME_DIR / "classic.css", themes)
            shutil.copy(phototek.THEME_DIR / "classic.dark.css", themes)
            (themes / "ocean-blue.css").write_text(
                ':root { --background: #123456 } header { font-weight: 500 } /* </style> */')
            with patch("phototek.THEME_DIR", themes):
                phototek.archive(None, self.root, {}, theme="ocean-blue")

        page = self.page
        page.add_init_script('Object.defineProperty(window, "localStorage", {get() { throw Error(); }})')
        self.open_sheet()
        picker = page.get_by_role("combobox", name="Theme")
        self.assertEqual(picker.locator("option").all_text_contents(), ["Classic", "Ocean Blue"])
        self.assertEqual(picker.input_value(), "ocean-blue")
        self.assertEqual(page.evaluate("getComputedStyle(document.body).backgroundColor"), "rgb(18, 52, 86)")
        picker.select_option("classic")
        self.assertNotEqual(page.evaluate("getComputedStyle(document.body).backgroundColor"), "rgb(18, 52, 86)")
        picker.select_option("ocean-blue")
        self.assertEqual(page.locator("header").evaluate("el => getComputedStyle(el).fontWeight"), "500")
        page.get_by_role("combobox", name="Mode").select_option("dark")
        self.assertEqual(page.evaluate("getComputedStyle(document.body).colorScheme"), "dark")
        self.assertEqual(picker.input_value(), "ocean-blue")

    def test_archive_breakdowns_span_pages_and_preserve_filters(self):
        page = self.page
        make_sheet(self.root, large=True)
        self.open_sheet()
        camera = page.get_by_role("combobox", name="Camera")
        camera.select_option("C")
        page.locator("#period").select_option("2")
        page.locator("article h2", has_text="124.jpg").wait_for()
        footer = page.get_by_role("contentinfo")
        dialog = page.get_by_role("dialog", name="Archive statistics")

        def counts():
            return dialog.locator("tbody tr").evaluate_all(
                "rows => rows.map(row => [row.cells[0].textContent, Number(row.cells[1].textContent)])")

        footer.get_by_role("button", name="Total photos").press("Enter")
        self.assertEqual(counts(), [["2025", 4], ["2024", 122]])
        dialog.get_by_role("button", name="Month").click()
        months = [["January 2025", 4], ["December 2024", 121], ["September 2024", 1]]
        self.assertEqual(counts(), months)
        self.assertEqual(dialog.locator("tbody tr").nth(1).locator("td").last.inner_text(),
                         phototek.format_size(121 * len(JPEG)))
        page.keyboard.press("Escape")
        footer.get_by_role("button", name="Original size").click()
        self.assertEqual(counts(), months)
        dialog.get_by_role("button", name="Close").click()
        footer.get_by_role("button", name="Cameras").click()
        self.assertEqual(counts(), [["C", 122], ["A & B", 2], ["Old camera", 1], ["Unknown camera", 1]])
        dialog.get_by_role("button", name="Close").click()
        footer.get_by_role("button", name="Lenses").click()
        self.assertEqual(counts(), [["85 mm", 121], ["50 mm", 2], ["35 mm", 1],
                                    ['35" lens', 1], ["Unknown lens", 1]])
        page.keyboard.press("Escape")
        dialog.wait_for(state="hidden")
        self.assertEqual(camera.input_value(), "C")
        self.assertEqual(page.locator("#period").input_value(), "2")
        self.assertEqual(page.locator("article:visible h2").all_text_contents(), ["124.jpg"])

    def test_archive_size_breakdown_preserves_filters_and_includes_root_files(self):
        page = self.page
        page.set_viewport_size({"width": 375, "height": 740})
        make_sheet(self.root, large=True)
        add_pair(self.root)
        phototek.archive(None, self.root, {})
        self.open_sheet()
        camera = page.get_by_role("combobox", name="Camera")
        camera.select_option("C")
        button = page.get_by_role("button", name="Archive size")
        button.press("Enter")
        dialog = page.get_by_role("dialog", name="Archive size")
        rows = dialog.locator("tbody tr").evaluate_all(
            "rows => rows.map(row => [row.cells[0].textContent, row.cells[2].textContent])")
        expected = {p.name + "/": f"{file_bytes(p):,}" for p in self.root.iterdir() if p.is_dir()}
        expected["Root files"] = f"{(self.root / 'index.html').stat().st_size:,}"
        self.assertEqual(dict(rows), expected)
        self.assertEqual(dialog.locator("tfoot td").last.inner_text(), f"{file_bytes(self.root):,}")
        dialog.get_by_role("button", name="Close").click()
        self.assertEqual(camera.input_value(), "C")
        self.assertTrue(button.evaluate("el => el === document.activeElement"))

    def test_breakdowns_on_one_sheet_with_missing_original(self):
        page = self.page
        make_sheet(self.root)
        path = self.root / "metadata" / f"{3:064x}.json"
        photo = json.loads(path.read_text())
        photo["taken_at"] = "2024-01-03T23:59:59"
        path.write_text(json.dumps(photo))
        (self.root / "photos/0.jpg").rename(self.root / "previews/0.jpg")
        phototek.archive(None, self.root, {})
        self.open_sheet()
        page.get_by_role("button", name="Original size").click()
        dialog = page.get_by_role("dialog", name="Archive statistics")
        self.assertEqual(dialog.locator("tbody th").all_text_contents(), ["January 2025", "January 2024"])
        self.assertEqual(dialog.locator("tbody td:first-of-type").all_text_contents(), ["3", "1"])
        sizes = dialog.locator("tbody td:last-of-type")
        self.assertIn(phototek.format_size(2 * len(JPEG)), sizes.first.inner_text())
        self.assertEqual(sizes.last.inner_text(), phototek.format_size(len(JPEG)))
        self.assertEqual(dialog.locator("tbody .size-note").inner_text(), "1 unavailable")

    def test_equipment_rows_replace_filters_and_all_photos_clears_them(self):
        page = self.page
        page.set_content(make_sheet(self.root))
        page.set_viewport_size({"width": 375, "height": 740})
        footer = page.get_by_role("contentinfo")
        dialog = page.get_by_role("dialog", name="Archive statistics")
        search = page.get_by_role("searchbox", name="Search photos")
        camera = page.get_by_role("combobox", name="Camera")
        lens = page.get_by_role("combobox", name="Lens")
        visible = page.locator("article:visible h2")
        search.fill("Paris")
        page.get_by_label("From").fill("2025-01-03")
        lens.select_option("Unknown lens")
        footer.get_by_role("button", name="Cameras").click()
        # The count cell is part of the clickable row.
        dialog.get_by_role("row", name="A & B").get_by_role("cell").first.click()
        self.assertTrue(dialog.is_hidden())
        self.assertEqual(camera.input_value(), "A & B")
        self.assertEqual(lens.input_value(), "")
        self.assertEqual(search.input_value(), "")
        self.assertEqual(page.get_by_label("From").input_value(), "")
        self.assertEqual(visible.all_text_contents(), ["1.jpg", "0.jpg"])
        self.assertEqual(page.evaluate("window.scrollY"), 0)
        self.assertTrue(page.locator("h1:focus").is_visible())

        footer.get_by_role("button", name="Lenses").click()
        dialog.get_by_role("button", name='Show photos for 35" lens').press("Enter")
        self.assertEqual(camera.input_value(), "")
        self.assertEqual(lens.input_value(), '35" lens')
        self.assertEqual(visible.all_text_contents(), ["0.jpg"])
        footer.get_by_role("button", name="Lenses").click()
        dialog.get_by_role("button", name="Show photos for Unknown lens").press("Space")
        self.assertEqual(visible.all_text_contents(), ["3.jpg"])
        footer.get_by_role("button", name="Lenses").click()
        dialog.get_by_role("button", name="All photos").click()
        self.assertEqual(visible.count(), 4)
        self.assertEqual(page.locator("#count").inner_text(), "4")
        self.assertEqual(lens.input_value(), "")

    def test_date_rows_filter_whole_calendar_periods_across_pages(self):
        page = self.page
        make_sheet(self.root, large=True)
        self.open_sheet()
        footer = page.get_by_role("contentinfo")
        dialog = page.get_by_role("dialog", name="Archive statistics")
        start = page.get_by_label("From")
        end = page.get_by_label("To", exact=True)
        page.get_by_role("combobox", name="Camera").select_option("A & B")
        footer.get_by_role("button", name="Total photos").click()
        dialog.get_by_role("button", name="Show photos for 2024").click()
        page.locator("article:visible h2", has_text="4.jpg").first.wait_for()
        self.assertEqual((start.input_value(), end.input_value()), ("2024-01-01", "2024-12-31"))
        self.assertEqual(page.locator("#count").inner_text(), "122 / 126")
        self.assertEqual(page.locator("#period option").count(), 3)

        footer.get_by_role("button", name="Total photos").click()
        dialog.get_by_role("button", name="Month", exact=True).click()
        dialog.get_by_role("row", name="December 2024").get_by_role("cell").last.click()
        self.assertEqual((start.input_value(), end.input_value()), ("2024-12-01", "2024-12-31"))
        self.assertEqual(page.locator("#count").inner_text(), "121 / 126")
        self.assertEqual(page.locator("#period option").count(), 2)
        page.locator("#older").click()
        page.locator("article h2", has_text="124.jpg").wait_for()
        self.assertTrue(page.locator("#older").is_disabled())

    def test_month_row_includes_leap_day_on_an_unsplit_sheet(self):
        make_sheet(self.root)
        path = self.root / "metadata" / f"{0:064x}.json"
        photo = json.loads(path.read_text())
        photo["taken_at"] = "2024-02-29T23:59:59"
        path.write_text(json.dumps(photo))
        phototek.archive(None, self.root, {})
        self.open_sheet()
        self.page.get_by_role("button", name="Original size").click()
        self.page.get_by_role("button", name="Show photos for February 2024").click()
        self.assertEqual(self.page.get_by_label("From").input_value(), "2024-02-01")
        self.assertEqual(self.page.get_by_label("To", exact=True).input_value(), "2024-02-29")
        self.assertEqual(self.page.locator("article:visible h2").all_text_contents(), ["0.jpg"])

    def test_empty_archive_breakdown(self):
        (self.root / "metadata").mkdir()
        phototek.archive(None, self.root, {})
        self.open_sheet()
        self.page.get_by_role("button", name="Cameras").click()
        dialog = self.page.get_by_role("dialog", name="Archive statistics")
        self.assertTrue(dialog.get_by_text("No photos in this archive.").is_visible())
        self.assertTrue(dialog.locator("table").is_hidden())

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
        download = viewer.locator("a[download]")
        self.assertEqual(viewer.locator("strong").inner_text(), "2.jpg")
        self.assertEqual(download.get_attribute("href"), "photos/2.jpg")
        self.assertTrue(viewer.get_by_label("Previous photo").is_disabled())
        page.keyboard.press("ArrowRight")
        self.assertEqual(viewer.locator("strong").inner_text(), "124.jpg")
        self.assertEqual(download.get_attribute("href"), "photos/124.jpg")
        self.assertTrue(viewer.get_by_label("Next photo").is_disabled())
        self.assertEqual(viewer.locator("#position").inner_text(), "2 / 2")
        page.keyboard.press("ArrowLeft")
        self.assertEqual(viewer.locator("strong").inner_text(), "2.jpg")
        self.assertEqual(download.get_attribute("href"), "photos/2.jpg")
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

    def test_viewer_shares_the_card_metadata_table_and_keeps_fullscreen(self):
        page = self.page
        make_sheet(self.root)
        raw, jpg = add_pair(self.root)
        phototek.archive(None, self.root, {})
        self.open_sheet()
        card = page.locator("article").first
        dialog = page.locator("#metadata")
        card.locator(".metadata").click()
        rows = dialog.locator("table").inner_text()
        dialog.get_by_role("button", name="Close").click()
        card.locator(".frame a").click()
        viewer = page.locator("#viewer")
        button = viewer.get_by_role("button", name="Metadata")
        button.click()
        self.assertEqual(dialog.locator("table").inner_text(), rows)
        self.assertIn(jpg["filename"], rows)
        self.assertIn("3840 × 2567 px", rows)
        self.assertTrue(viewer.is_visible())
        fullscreen = "!document.fullscreenEnabled || document.fullscreenElement === document.documentElement"
        self.assertTrue(page.evaluate(fullscreen))
        find = dialog.get_by_label("Find metadata")
        find.fill("JPG-only field")
        page.keyboard.press("ArrowLeft")
        page.keyboard.press("ArrowRight")
        self.assertEqual(dialog.locator("td:visible").all_text_contents(), ["JPG-only field"])
        dialog.get_by_role("button", name="Close").click()
        self.assertTrue(page.evaluate(fullscreen))
        self.assertTrue(button.evaluate("button => document.activeElement === button"))
        self.assertEqual(viewer.locator("strong").inner_text(), raw["filename"])
        self.assertEqual(viewer.locator("#position").inner_text(), "1 / 4")
        self.assertEqual(viewer.locator("a[download]").count(), 2)
        page.keyboard.press("ArrowRight")
        button.click()
        self.assertEqual(find.input_value(), "")
        self.assertEqual(dialog.locator("h2").inner_text(), "1.jpg")
        self.assertNotIn("JPG-only field", dialog.locator("table").inner_text())

    def test_viewer_loads_other_month_metadata_without_moving_the_grid(self):
        page = self.page
        make_sheet(self.root, large=True)
        page.add_init_script('Object.defineProperty(document, "fullscreenEnabled", {value: false})')
        page.set_viewport_size({"width": 375, "height": 800})
        self.open_sheet()
        page.get_by_role("combobox", name="Camera").select_option("C")
        page.locator("article:visible .frame a").click()
        page.keyboard.press("ArrowRight")
        viewer = page.locator("#viewer")
        self.assertEqual(viewer.locator("strong").inner_text(), "4.jpg")
        viewer.get_by_role("button", name="Metadata").click()
        dialog = page.locator("#metadata")
        dialog.get_by_text("photos/4.jpg", exact=True).wait_for()
        self.assertEqual(dialog.locator("h2").inner_text(), "4.jpg")
        self.assertIn("85 mm", dialog.locator("table").inner_text())
        page.keyboard.press("Escape")
        dialog.wait_for(state="hidden")
        self.assertEqual(viewer.locator("#position").inner_text(), "2 / 122")
        page.keyboard.press("ArrowLeft")
        self.assertEqual(viewer.locator("strong").inner_text(), "2.jpg")
        viewer.get_by_label("Close viewer").click()
        self.assertEqual(page.locator("#period").input_value(), "0")
        self.assertEqual(page.locator("article:visible h2").all_text_contents(), ["2.jpg"])
        self.assertEqual(page.get_by_role("combobox", name="Camera").input_value(), "C")

    def test_viewer_recovers_from_a_missing_metadata_page(self):
        page = self.page
        make_sheet(self.root, large=True)
        self.open_sheet()
        page.route("**/metadata/sheets/*.js", lambda route: route.abort())
        page.locator("article .frame a").last.click()
        viewer = page.locator("#viewer")
        button = viewer.get_by_role("button", name="Metadata")
        dialog = page.locator("#metadata")
        button.click()
        self.assertIn("photos/0.jpg", dialog.locator("table").inner_text())
        dialog.get_by_role("button", name="Close").click()
        page.keyboard.press("ArrowRight")
        button.click()
        dialog.get_by_text("Cannot load metadata", exact=False).wait_for()
        self.assertEqual(dialog.locator("h2").inner_text(), "4.jpg")
        self.assertEqual(dialog.locator("tbody").count(), 0)
        dialog.get_by_role("button", name="Close").click()
        page.keyboard.press("ArrowLeft")
        button.click()
        self.assertIn("photos/0.jpg", dialog.locator("table").inner_text())

    def test_viewer_downloads_both_originals_even_when_showing_a_render(self):
        page = self.page
        page.set_viewport_size({"width": 375, "height": 800})
        make_sheet(self.root)
        raw, jpg = add_pair(self.root)
        jpg["tags"].update({"File:ImageWidth": 1200, "File:ImageHeight": 800})
        (self.root / "metadata" / (jpg["sha256"] + ".json")).write_text(json.dumps(jpg))
        phototek.archive(None, self.root, {})
        # Chromium downloads bypass Playwright's page routes. Serve only this test archive.
        self.enterContext(patch.object(SimpleHTTPRequestHandler, "log_message"))
        handler = partial(SimpleHTTPRequestHandler, directory=self.root)
        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), handler))
        Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        page.context.set_offline(False)
        page.goto(f"http://127.0.0.1:{server.server_port}/index.html")
        page.locator("article .frame a").first.click()
        viewer = page.locator("#viewer")
        self.assertEqual(viewer.locator("img").get_attribute("src"), raw["jpeg_cache"]["path"])
        links = viewer.locator("a[download]")
        self.assertEqual(links.all_text_contents(), ["DNG ↓", "JPG ↓"])
        for link, record in zip(links.all(), (raw, jpg)):
            self.assertEqual(link.get_attribute("title"), record["filename"])
            self.assertEqual(unquote(link.get_attribute("href")), record["original"])
            with page.expect_download() as download:
                link.click()
            self.assertEqual(download.value.path().read_bytes(), (self.root / record["original"]).read_bytes())
            self.assertTrue(viewer.is_visible())
        viewer.get_by_label("Next photo").click()
        self.assertEqual(links.all_text_contents(), ["Original ↓"])
        self.assertEqual(links.get_attribute("href"), "photos/1.jpg")
        page.keyboard.press("ArrowLeft")
        self.assertEqual(links.all_text_contents(), ["DNG ↓", "JPG ↓"])

    def test_pair_downloads_search_and_viewer_fallback(self):
        page = self.page
        make_sheet(self.root, large=True)
        raw, jpg = add_pair(self.root)
        phototek.archive(None, self.root, {})
        self.open_sheet()
        card = page.locator("article").first
        self.assertEqual(page.locator("#count").inner_text(), "126")
        self.assertEqual(card.locator("a[download]").all_text_contents(), ["DNG ↓", "JPG ↓"])
        self.assertEqual(card.locator("img").get_attribute("src"), "photos/Street%20%231.JpEg")
        search = page.get_by_role("searchbox", name="Search photos")
        for term in ("Street #1.JpEg", "JPG-only field", "Raw field"):
            search.fill(term)
            page.wait_for_function('document.querySelector("#count").textContent === "1 / 126"')
            self.assertEqual(page.locator("article:visible h2").all_text_contents(), [raw["filename"]])
        card.locator(".metadata").click()
        self.assertIn("JPG-only field", page.locator("#metadata").inner_text())
        self.assertEqual(page.locator("#metadata a").get_attribute("href"), f'metadata/{jpg["sha256"]}.json')
        page.keyboard.press("Escape")
        (self.root / jpg["original"]).unlink()
        (self.root / raw["jpeg_cache"]["path"]).unlink()
        preview = f'previews/{raw["sha256"]}.jpg'
        page.reload()
        page.wait_for_function('document.querySelector(".frame img").naturalWidth === 12')
        self.assertEqual(card.locator(".frame a").get_attribute("href"), preview)
        card.locator(".frame a").click()
        page.wait_for_function('document.querySelector("#viewer img").naturalWidth === 12')
        self.assertEqual(page.locator("#viewer img").get_attribute("src"), preview)
        self.assertIn("90deg", page.locator("#viewer img").get_attribute("style"))
        self.assertEqual(page.locator("#position").inner_text(), "1 / 126")

    def test_cached_preview_and_fallback_after_removal(self):
        page = self.page
        make_sheet(self.root)
        digest = f"{3:064x}"
        path = self.root / "metadata" / f"{digest}.json"
        photo = json.loads(path.read_text())
        photo["tags"].update({"File:FileType": "DNG", "IFD0:Orientation": 6})
        preview = f"previews/{digest}.jpg"
        cached = f"jpeg-cache/{digest}.jpg"
        (self.root / preview).write_bytes(JPEG)
        (self.root / "jpeg-cache").mkdir()
        (self.root / cached).write_bytes(JPEG)
        photo["jpeg_cache"] = {"path": cached, "bytes": len(JPEG), "width": 12, "height": 8, "quality": 92}
        path.write_text(json.dumps(photo))
        phototek.archive(None, self.root, {})
        self.open_sheet()
        card = page.locator("article").first
        card.locator(".metadata").click()
        self.assertIn("12 × 8 px", page.locator("#metadata").inner_text())
        page.keyboard.press("Escape")
        for expected, rotation in ((cached, "0deg"), (preview, "90deg")):
            if expected == preview:
                # The static page still references the cache after it is cleared.
                (self.root / cached).unlink()
                page.reload()
            page.wait_for_function('document.querySelector(".frame img").naturalWidth === 12')
            self.assertEqual(card.locator(".frame a").get_attribute("href"), expected)
            self.assertIn(rotation, card.locator("img").get_attribute("style"))
            card.locator(".frame a").click()
            page.wait_for_function('document.querySelector("#viewer img").naturalWidth === 12')
            self.assertEqual(page.locator("#viewer img").get_attribute("src"), expected)
            self.assertIn(rotation, page.locator("#viewer img").get_attribute("style"))
            page.get_by_label("Close viewer").click()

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
        stats = page.get_by_role("contentinfo").locator("strong")
        totals = stats.all_text_contents()
        self.assertEqual(totals, ["126", "19.6 KiB", phototek.format_size(file_bytes(self.root)), "3", "4"])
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
