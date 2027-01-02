<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# Phototek

Phototek copies DNG and JPEG photographs from a camera card or directory into a dated
archive and builds a static, searchable contact sheet. It leaves the card alone.

![Phototek contact sheet with three black-and-white Leica photographs of a man in a hat, a woman on an escalator, and a misty lakeshore](samples/contact-sheet.png)

*[Sample photographs](https://foo.be/phototek/sample/) © Alexandre Dulaunoy,
[CC BY-SA 4.0 International](https://creativecommons.org/licenses/by-sa/4.0/).
The screenshots show resized camera previews. [Recreate this sheet](samples/README.md).*

## Import

Use Python 3.11 or newer and [ExifTool](https://exiftool.org/) on your PATH.
On Debian or Ubuntu, install `libimage-exiftool-perl`. On macOS, run
`brew install exiftool`. No Python packages are required.

Keep `phototek.py`, `contact_sheet.html` and the `themes/` directory together.
Choose a dedicated output directory separate from the input. Phototek creates
it if needed.

```sh
python3 phototek.py /media/LEICA/DCIM ~/Pictures/Phototek \
    --meta "collection=Street photography" --meta "city=Brussels"
```

The same command works for JPEG-only cards and mixed DNG/JPEG cards from
different cameras. A pair such as `IMG_0001.DNG` and `IMG_0001.JPG` gets two
separate cards on the sheet.

Open `~/Pictures/Phototek/index.html` in a browser. Click a photo to open the
[full-screen viewer](samples/viewer.png), **Original** for the archived file, **JSON** for its sidecar or
**Metadata** for the full record. The sheet uses relative links and needs no
server. You can move the archive as a unit.

### Choose a theme

Use the **Theme** menu without changing your filters or current page. Your
browser remembers the choice for that archive when local storage is available.

| Theme | Appearance |
| --- | --- |
| **Classic** | The original light theme and the default for new sheets. |
| **[Dark](samples/dark.png)** | A fixed dark background with light text. |
| **System** | Switches between Classic and Dark as your operating system changes, even while the sheet is open. |
| **Fondation** | Exhibition cards with their own [light](samples/fondation-light.png) and [dark](samples/fondation-dark.png) palettes that follow your system. |

Use `--theme` on import or rebuild to set the default for readers who have
no saved preference. To follow the operating system on an existing archive, run

```sh
python3 phototek.py --rebuild ~/Pictures/Phototek --theme system
```

### Make your own theme

The [Fondation stylesheet](themes/fondation.css) takes inspiration from the
[Fondation Henri Cartier-Bresson](https://fhcb.paris/). It uses local fonts,
orange accents and alternating pastel captions. Try it with `--theme fondation`.

<details>
<summary>Preview Fondation in your current colour scheme</summary>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="samples/fondation-dark.png">
  <img src="samples/fondation-light.png" alt="Three Leica photographs by Alexandre Dulaunoy with coloured captions in the Fondation theme">
</picture>

</details>

To add a theme, create a CSS file beside [classic.css](themes/classic.css).
For example, save the following as `themes/ocean-blue.css` and rebuild the
sheet to add **Ocean Blue** to the menu.

```css
:root {
  --background: #f0f7fa;
  --accent: #165877;
  --mark: #20789a;
}

@media (prefers-color-scheme: dark) {
  :root {
    color-scheme: dark;
    --background: #10232c;
    --surface: #183541;
    --panel: #234754;
    --text: #f0f7fa;
    --secondary: #c6dce5;
    --muted: #accad7;
    --accent: #90e2ff;
    --on-accent: #10232c;
    --emphasis: #90e2ff;
    --row-hover: #264d60;
  }
}
```

Start the filename with a lowercase letter and use lowercase letters, digits,
hyphens or underscores before `.css`. The name `system` is reserved for the
automatic switch between Classic and Dark. Each theme inherits the Classic layout
and can override variables or add CSS rules. See [dark.css](themes/dark.css)
for a full palette. Phototek embeds the styles in `index.html`, so the archive
works offline without a copy of the `themes/` directory.

### Browse photos full screen

Use **←** and **→** or the on-screen arrows to move through the filtered photos
in contact sheet order, even across months. The counter excludes DNGs without
a preview. Navigation stops at the first and last photo.

Press **Esc** or click **×** to return to the same page with your search and
filters intact. If the browser blocks full-screen mode, the viewer fills the
browser window instead.

### Filter the contact sheet

Use **From** and **To** to filter by the dates shown on the cards. Both dates
are included. Set both to the same date for one day or leave either end open.
Choose a **Camera** or **Lens** from the archive, including **Unknown camera**
or **Unknown lens** for missing tags. Search filenames or metadata to narrow
the results further. **Clear filters** resets the dates, menus and search.

Archives with up to 120 photos fit on one sheet. Larger archives open on the
newest month. Choose a month under its year or use **Newer** and **Older**.
Busy months are split into pages of up to 120 photos.

Search and filters cover **the entire archive**. The heading counts all matches
and the month menu shows matching pages with their individual counts. The first
text search reads the other pages to index their metadata in memory, which can
take a moment for a large collection. It does not load their photographs.

Open **Metadata** on a card to browse the [grouped metadata table](samples/metadata.png).
Use **Find a field or value** to narrow that table without changing the contact
sheet filters. **JSON** still opens the original sidecar.

These controls use JavaScript and work offline. Keep `metadata/sheets/` with
`index.html` when moving large archives. To update an existing sheet, run
`python3 phototek.py --rebuild ~/Pictures/Phototek` with the updated script
and template. No photos need to be reimported.

### Explore archive statistics

Click any footer total to open the [statistics table](samples/breakdown.png).
Choose **Camera**, **Lens**, **Year** or **Month** to see how many photos are in
each group and how much space their originals use. Each month has a single row,
even when it spans several pages. The table covers the whole archive.

Click anywhere in a row or focus its label and press **Enter** to see those
photos. This replaces the previous search and filters so the number of matches
agrees with the row. Year and month rows fill in both date fields. Choose
**All photos** to clear the filters, or press **Esc** or **Close** to return
to the same page with your filters intact.

The footer counts distinct known cameras and lenses by name. The table also
includes photos with unknown equipment so the counts add up. Hover over
**Original size** for the exact byte count. Unavailable originals still count
as photos and are flagged alongside the size totals.

### Photographer, license and lens

Phototek reads the photographer from EXIF Artist, XMP Creator or IPTC By-line.
Use the following options to fill missing credits on a card you own.

```sh
python3 phototek.py /media/LEICA/DCIM ~/Pictures/Phototek \
    --author "Your name" --license "Your license"
```

These options also fill blank credits on repeat imports. Existing credits take
precedence. Phototek records the resolved values in JSON and SQLite, displays
them on the sheet and writes them to the generated JPEG previews (EXIF Artist,
XMP Creator and XMP UsageTerms). A license URL also sets XMP cc:License.
The archived originals and their tags stay unchanged.

Each card shows the lens model when available, focal length, aperture, shutter
speed and ISO. Phototek uses EXIF ApertureValue when FNumber is absent. On
Leica M cameras the recorded aperture may be an estimate. Open **Metadata**
for additional lens details, including manufacturer and lens specifications.

## How the archive works

- Phototek scans subdirectories for `.dng`, `.jpg` and `.jpeg` files, ignoring case and skipping
  symlinks. It uses the camera's `DateTimeOriginal`, falling back to `CreateDate`
  and finally the file's modification time in local time.
- Originals go under `YYYY/MM/DD/`. The first 16 hexadecimal characters of
  the file's SHA-256 digest precede the original name, so two cameras can
  both use `L1000713.DNG`. Phototek verifies each copy against the full hash
  and refuses to overwrite different bytes. Importing identical bytes again
  keeps the first name and custom fields.
- `metadata/<sha256>.json` holds the archive path, capture time, date source,
  checksum, custom fields and tags reported by ExifTool, including EXIF and
  maker notes. Binary payloads stay in the original. Keep this data private
  if it includes GPS coordinates or camera serial numbers.
- For DNGs, Phototek extracts the embedded JPEG to `previews/<sha256>.jpg`.
  DNGs without an embedded JPEG still have a card and an original link.
- For JPEGs, the sheet loads the full-resolution archive file as you scroll.
  If you add missing credits, Phototek writes a separate full-resolution JPEG
  under `previews/` with the added metadata and no image recompression.
- `metadata/cache.sqlite3` indexes the records for the whole archive. Each
  import refreshes `index.html`, including previous cards. Failed imports are
  reported on stderr and give a nonzero exit status. Check the results and
  keep an independent backup before erasing a card.

Use repeated `--meta KEY=VALUE` options on import for new photos. To change
individual fields later, edit only the `custom` object in the corresponding
JSON file. Rebuild the cache and sheet from the JSON files without the card
or ExifTool using this command.

```sh
python3 phototek.py --rebuild ~/Pictures/Phototek
```

## Tests

Run `python3 -m unittest -v` for offline tests, including JPEG imports with
ExifTool. The optional browser test runs when Python Playwright is installed
and `chromium` is on your PATH. See [the sample instructions](samples/README.md)
to enable the integration test with the three Leica M11 Monochrom DNGs.

## License

The Phototek code, templates, tests and documentation are licensed under the
[GNU Affero General Public License v3.0](LICENSE) (`AGPL-3.0-only`).

The three sample photographs, including their previews in the screenshots,
are © Alexandre Dulaunoy and licensed under
[CC BY-SA 4.0 International](https://creativecommons.org/licenses/by-sa/4.0/).
Importing a photograph does not change its license.
