<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# Phototek

Phototek copies DNG and JPEG photographs from a camera card or directory into a dated
archive and builds a static, searchable contact sheet. It leaves the card alone.

Read [*Phototek — From Camera Card to Exhibition Print*](https://adulau.github.io/phototek/)
for a working photographer's guide to the archive, editing a sequence, projecting
a show and making a cyanotype edition. Start with the four photographs below.
Download the [PDF](https://adulau.github.io/phototek/phototek.pdf) or
[EPUB](https://adulau.github.io/phototek/phototek.epub) for offline use,
or [build the book from source](manual/README.md).

![Phototek contact sheet with four black-and-white photographs of a person in a hat, a woman on an escalator, a misty lakeshore and windswept trees on a beach](samples/contact-sheet.png)

*[Sample photographs](https://foo.be/phototek/sample/) © Alexandre Dulaunoy,
[CC BY-SA 4.0 International](https://creativecommons.org/licenses/by-sa/4.0/).
The first three photographs are from a Leica M11 Monochrom and the fourth is
from a Leica M Monochrom (Typ 246). [Recreate this sheet](samples/README.md#recreate-the-contact-sheet).*

## Import

Use Python 3.11 or newer and [ExifTool](https://exiftool.org/) on your PATH.
On Debian or Ubuntu, install `libimage-exiftool-perl`. On macOS, run
`brew install exiftool`. Basic imports use only the Python standard library.
For [high-quality JPEGs from DNGs](#high-quality-jpeg-cache), also install
`rawpy` and `Pillow` in the Python environment that runs Phototek.

Keep `phototek.py`, `contact_sheet.html` and the `themes/` directory together.
Choose a dedicated output directory separate from the input. Phototek creates
it if needed.

```sh
python3 phototek.py /media/LEICA/DCIM ~/Pictures/Phototek \
    --meta "collection=Street photography" --meta "city=Brussels"
```

The same command works for JPEG-only cards and mixed DNG/JPEG cards from
different cameras. A matching pair such as `IMG_0001.DNG` and `IMG_0001.JPG`
shares one card with separate **DNG ↓** and **JPG ↓** download links.
Both archived originals and their JSON records remain intact.

Open `~/Pictures/Phototek/index.html` in a browser. Click a photo to open the
[full-screen viewer](samples/viewer.png). Single files have an **Original**
download link. The sheet uses relative links and needs no server. You can
move the archive as a unit.

### One card per photo

The sheet and [slideshow](extensions/README.md#one-slide-per-photo) pair
files by filename stem, capture time and camera model. Conflicting camera
serial numbers or multiple possible DNGs keep the photos separate. A
reimported `<sha256>.jpg` cache follows its DNG even across different months.

The card and viewer show the JPEG with the most pixels among the rendered
cache, camera JPEG and embedded preview. The render wins a tie. If a file
becomes unreadable, the browser tries the next version. The DNG supplies
the caption and date. To update an existing archive, run
`python3 phototek.py --rebuild ~/Pictures/Phototek` with the updated
script and template. No photos need to be reimported.

### High-quality JPEG cache

Phototek **automatically renders Leica M Monochrom (Typ 246) DNGs** after
import. Other cameras keep their embedded previews unless you request a
render. Download links always point to archived originals.

Install the optional renderer and fill in the cache for an existing archive
without reconnecting the card.

```sh
python3 -m pip install rawpy Pillow
python3 phototek.py --jpeg-cache ~/Pictures/Phototek --camera 246
```

Omit `--camera` to render all archived DNGs. The filter matches part of a
camera model, ignoring case. Phototek verifies the archived DNG's SHA-256,
develops its raw pixels with LibRaw, applies orientation and resizes without
enlarging. The default is **3840 pixels on the longest edge at quality 92**.
The result can differ in tone from the camera's own JPEG. Standalone JPEG
originals already have a full-resolution version and stay unchanged.

Use `--jpeg-size 0` for full resolution or choose a positive pixel limit.
`--jpeg-quality` accepts 1 through 100. Changing these settings regenerates
the selected JPEGs. Use `--force` to repeat a render with the same settings.

```sh
python3 phototek.py --jpeg-cache ~/Pictures/Phototek --camera 246 \
    --jpeg-size 4096 --jpeg-quality 95 --force
```

The cache command refreshes the sheet and skips matching renders on the
next run. You can interrupt it and rerun the same command without `--force`.
Regular imports reuse existing renders, including custom sizes, and fill in
missing Typ 246 renders even for previously imported files on the card.
Use `--no-jpeg-cache` during import to defer rendering.

If the renderer is unavailable or a DNG cannot be developed, the import
keeps its checkpoint and reports the problem. The sheet and slideshow can
still use the embedded preview. You can delete `jpeg-cache/` and regenerate
it from the originals. A plain `--rebuild` refreshes the sheet without
developing any DNGs.

### Follow import progress

In a terminal, Phototek checks for unchanged files first, then shows a live
progress bar on standard error. It uses only the Python standard library.

```text
[############------------]  50% 120 processed 380 skipped 500 remaining ETA 00:25:00
```

The percentage includes skipped files and failed attempts. Failures also
appear as a separate count. The ETA starts after the first successful import
and uses the average time per processed photo, excluding the initial scan.
Phototek reports contact sheet generation separately.

Use `--no-progress` to process files as they are discovered and print each
imported path. The default when standard error is redirected is the same.
Use `--progress` to include periodic updates in a log. Redirecting standard
output preserves the file list and final summary.

### Resume an import

Run the same import command again after an interruption or when you add photos
to a card. Phototek saves progress in `metadata/cache.sqlite3` after each
successful photo. It scans the input directory for new and changed files,
retries failures and reports how many files it processed, skipped and failed.
It still refreshes the contact sheet from the archive.

For an unchanged file, Phototek skips reading the image bytes, hashing,
copying and running ExifTool. It checks the source path, file identity, size
and timestamps, along with the archived original, JSON sidecar and preview
when present. Missing originals and previews are retried. You can still add
missing credits with `--author` and `--license`.

If an import failed with `[minor] Bad MakerNotes offset for UnknownBlock`,
the verified JPEG may already be in the archive. Run the same import command
again after updating Phototek. It checks the existing copy, finishes the
metadata and preview, and records the completed import. No `--force` is needed.

The first import after an upgrade or after deleting the cache verifies existing
files once to record progress. A new mount path or a change in file identity
can also trigger verification. Identical photographs stay deduplicated.

To check the actual bytes even if file attributes look unchanged, use
`--force` (also available as `--force-reimport`).

```sh
python3 phototek.py /media/LEICA/DCIM ~/Pictures/Phototek --force
```

This rechecks the input and archived copies with SHA-256 and refreshes tags
and previews. It preserves existing credits, custom fields and original names,
and still refuses to overwrite a conflicting original. Use `--rebuild` separately
to refresh the sheet from JSON without reading a card.

If a process stops abruptly during a copy, a hidden `.phototek-*.part` file
may remain in the archive. A new run ignores it and restarts that file.
You can remove leftover temporary files when no import or rebuild is running.

### Choose a theme and colour mode

**Theme** controls the layout. **Mode** controls the colours. Choose
**Light** or **Dark** to keep a fixed appearance, or **System** to follow
the operating system as it changes. Switching themes keeps your mode, filters
and current page. Your browser remembers both choices for each archive when
local storage is available.

| Theme | Light | Dark |
| --- | --- | --- |
| Classic | [Original contact sheet](samples/contact-sheet.png) | [Dark contact sheet](samples/dark.png) |
| Fondation | [Pastel exhibition cards](samples/fondation-light.png) | [Dark exhibition cards](samples/fondation-dark.png) |
| Leica | [Black on white](samples/leica-light.png) | [White on black](samples/leica-dark.png) |
| Magnum | [White with teal captions](samples/magnum-light.png) | [Charcoal with teal captions](samples/magnum-dark.png) |
| Steidl | [Vermilion on white](samples/steidl-light.png) | [Coral on charcoal](samples/steidl-dark.png) |

Inspired by [Leica Camera](https://leica-camera.com/en-int), the [Leica theme](themes/leica.css)
pairs a red dot with black-and-white controls. Photos keep their original colours.
Use `--theme leica` to follow the operating system or choose **Light** or **Dark**
from the **Mode** menu.

The [Magnum theme](themes/magnum.css) takes inspiration from [Magnum Photos](https://www.magnumphotos.com/).
On wide screens, the first photo matching your filters on each page appears
larger, with its caption alongside. On phones, captions sit below each photo.
Use `--theme magnum` with `--mode light`, `--mode dark` or `--mode system`.

The [Steidl theme](themes/steidl.css) pairs Lexend headings and controls
with Literata captions and credits, following the [Phototek manual](https://adulau.github.io/phototek/selection.html).
Both draw on [Victor Balko’s design for Steidl Publishers](https://www.victorbalko.com/steidl-ci/index.html).
Capture dates run beside the photographs on wide screens and below them on phones.
Phototek embeds the [compressed fonts](themes/fonts/) and their licence once in
`index.html`. You can switch to Steidl offline without installing fonts or running a server.
Rebuild an existing sheet to get the new typefaces.

```sh
python3 phototek.py --rebuild ~/Pictures/Phototek --theme steidl
```

Use `--theme` and `--mode` on import or rebuild to set defaults for readers
without saved preferences. To open an existing archive in Fondation with a
dark background even on a light desktop, run

```sh
python3 phototek.py --rebuild ~/Pictures/Phototek --theme fondation --mode dark
```

Use `--mode light` to force the light palette or `--mode system` to follow the
operating system. With no flags, Phototek uses Classic in Light mode. Other
themes default to System when you omit `--mode`. Older commands using
`--theme dark` or `--theme system` still select Classic with that mode.

### Make your own theme

The [Fondation stylesheet](themes/fondation.css) takes inspiration from the
[Fondation Henri Cartier-Bresson](https://fhcb.paris/). It uses local fonts,
orange accents and alternating pastel captions. Try it with `--theme fondation`.

<details>
<summary>Preview Fondation in your current colour scheme</summary>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="samples/fondation-dark.png">
  <img src="samples/fondation-light.png" alt="Four Leica photographs by Alexandre Dulaunoy with coloured captions in the Fondation theme">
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
```

Each theme inherits the [Classic layout](themes/classic.css) and the shared
[dark palette](themes/classic.dark.css). To customise the dark colours,
add a companion file named `themes/ocean-blue.dark.css`.

```css
:root {
  --background: #10232c;
  --surface: #183541;
  --panel: #234754;
  --accent: #90e2ff;
  --mark: #73cbea;
}
```

Phototek applies these overrides in Dark mode and when System detects a dark
desktop. If your theme already uses `@media (prefers-color-scheme: dark)`,
move the rules inside it into the companion file and remove the media query
so readers can force either palette. See [Fondation's dark colours](themes/fondation.dark.css).

Start the filename with a lowercase letter and use lowercase letters, digits,
hyphens or underscores before `.css`. The names `dark` and `system` are reserved.
Phototek embeds the styles in `index.html`, so the archive
works offline without a copy of the `themes/` directory.

### Browse photos full screen

Use **←** and **→** or the on-screen arrows to move through the filtered photos
in contact sheet order, even across months. The counter excludes DNGs without
a preview. Navigation stops at the first and last photo.

Click **Metadata** in the upper right to open the same
[searchable table](samples/viewer-metadata.png) as on the photo card.
Use **Find a field or value** to search both originals of a DNG and JPG pair.
Click **Close** to return to the same photo in full screen. Your position and
filters stay unchanged, even if you viewed a photo from another month.

Use **DNG ↓** or **JPG ↓** in the caption to download either original without
leaving the viewer. Single files have an **Original ↓** link. These links
follow the current photo even when the viewer displays a cached preview.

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
Search covers the filenames and metadata of both members of a pair. **JSON**
on the card opens the DNG sidecar for a pair. The table links to the JPEG
sidecar next to its filename. Use **Find a field or value** to narrow the
table without changing the contact sheet filters.

These controls use JavaScript and work offline. Keep `metadata/sheets/` with
`index.html` when moving large archives.

### Explore archive statistics

The footer shows two sizes for the entire archive, even when filters are active.
Hover over either total for the exact byte count.

- **Original size** adds up the archived photographs. A DNG/JPEG pair counts
  as one photo and contributes the bytes of both files.
- **Archive size** adds up all regular files in the archive directory,
  including originals, previews, cached JPEGs, metadata, SQLite, the contact
  sheet and any other files you keep there. Click it for a
  [breakdown by top-level folder](samples/archive-size.png). **Root files**
  includes `index.html` and any other files directly inside the archive.

Phototek measures file sizes each time it generates the sheet. It skips
symbolic links and flags files or folders it cannot measure. Filesystem
allocation and compression can make disk usage differ from these totals.
After making changes outside Phototek, refresh the figures with
`python3 phototek.py --rebuild ~/Pictures/Phototek`.

Click any other footer total to open the [photo statistics table](samples/breakdown.png).
Choose **Camera**, **Lens**, **Year** or **Month** to see how many photos are in
each group and how much space their originals use. Each month has a single row,
even when it spans several pages. The table covers the whole archive.

Click anywhere in a row or focus its label and press **Enter** to see those
photos. This replaces the previous search and filters so the number of matches
agrees with the row. Year and month rows fill in both date fields. Choose
**All photos** to clear the filters, or press **Esc** or **Close** to return
to the same page with your filters intact.

The footer counts distinct known cameras and lenses by name.
The table also includes photos with unknown equipment so the counts add
up. Missing originals are flagged alongside the size totals.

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
  the file's SHA-256 digest followed by `_` form the prefix, so two cameras
  can both use `L1000713.DNG`. Phototek verifies each copy against the full
  hash and refuses to overwrite different bytes.
- If a filename already starts with the matching prefix, Phototek keeps
  one copy of the prefix on disk and omits it from captions. It ignores
  case when comparing prefixes and preserves any that don't match the
  file's contents. Repeat imports keep existing archive paths and custom
  fields, even with `--force`.
- `metadata/<sha256>.json` holds the archive path, capture time, date source,
  checksum, custom fields and tags reported by ExifTool, including EXIF and
  maker notes. Binary payloads stay in the original. Keep this data private
  if it includes GPS coordinates or camera serial numbers.
- For DNGs, Phototek extracts the embedded JPEG to `previews/<sha256>.jpg`.
  On the Typ 246 it prefers the larger Leica preview over the thumbnail.
  A DNG can have a rendered JPEG even if it has no embedded preview.
- The [JPEG cache](#high-quality-jpeg-cache) stores rendered copies with
  photographer and license credits in `jpeg-cache/<sha256>.jpg`. The
  `jpeg_cache` object in JSON and SQLite records the relative path, dimensions,
  byte count, quality and requested size limit. Open **Metadata** on the
  contact sheet to see details of the cached file.
- For JPEGs, the sheet loads the full-resolution archive file as you scroll.
  If you add missing credits, Phototek writes a separate full-resolution JPEG
  under `previews/` with the added metadata and no image recompression. ExifTool
  can omit malformed camera metadata marked as minor from this copy. The card
  and archived original keep all their original bytes.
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

## Optional extensions

Run `python3 extensions` to list standalone tools that read your archive.
The [Linux slideshow](extensions/README.md) plays photos full-screen on
the primary monitor or an external display. The importer and contact
sheet work without any extensions.

On Debian or Ubuntu, install `python3-gi` and `gir1.2-gtk-3.0` for playback.
Omit `--monitor external` to use your primary display.

```sh
/usr/bin/python3 extensions slideshow --list-monitors
/usr/bin/python3 extensions slideshow ~/Pictures/Phototek \
    --monitor external --interval 8 --shuffle --captions
```

Press **Space** to pause, **←** or **→** to navigate and **Esc** to quit.
Add `--theme steidl` for [white margins and a red date](samples/slideshow-steidl.png).
Press **C** to toggle captions in the manual's Lexend and Literata. Both fonts
load offline and travel with a Steidl exhibition kit.
See the [slideshow guide](extensions/README.md) for filters, a screenshot
and instructions for [adding an extension](extensions/README.md#add-an-extension).

For an offline exhibition, [export a Raspberry Pi kit](extensions/README.md#export-a-raspberry-pi-kit)
with one JPEG per selected photograph, the standalone player and a startup script.

```sh
python3 extensions slideshow ~/Pictures/Phototek \
    --meta show=Hall --interval 8 --theme steidl --captions --pi-kit ~/Gallery.zip
```

Extract the ZIP into the Pi user's home folder and run `sh ~/Gallery/play.sh`
from the desktop. See the [illustrated installation guide](https://adulau.github.io/phototek/exhibition.html#sec-pi)
for dependencies and automatic startup.

The [PDF extension](extensions/README.md#pdf-contact-sheets) prints a filtered
selection on A1 to A5 paper. Choose a labelled grid, tilted prints, a
text-free black sheet or a [Steidl-inspired proof](samples/pdf-steidl.png).
Use `--template steidl` for uncropped photos and the manual's Lexend and
Literata fonts, embedded offline.

This example makes a black A4 sheet with three columns and four rows.
Add `--no-crop` to preserve the entire frame.

```sh
python3 -m pip install Pillow reportlab
python3 extensions pdf ~/Pictures/Phototek ~/Pictures/proofs.pdf \
    --format A4 --per-page 12 --style raw
```

For [cyanotype negatives](extensions/README.md#cyanotype-negatives), add
`--cyanotype` to estimate the strength for each photo. Use `--cyanotype --mirror`
for ink-side-down contact printing and leave printer mirroring off.
To use one strength for the whole sheet, add `--cyanotype-strength 1.4`
with your chosen value from the [printable step test](samples/cyanotype-steps.pdf)
or its [mirrored version](samples/cyanotype-steps-mirrored.pdf).

To [compare six strengths on the same photo](extensions/README.md#compare-strengths-on-one-photo),
choose a filename from `python3 extensions pdf ~/Pictures/Phototek --list`.

```sh
python3 extensions pdf ~/Pictures/Phototek ~/Pictures/strengths.pdf \
    --cyanotype-test --photo L1000228.DNG --mirror
```

Once the print dries, [save your preferred strength in a profile](extensions/README.md#save-a-cyanotype-profile)
for that printer, ink, transparency and paper. Add `--cyanotype-profile studio`
to future exports to reuse the strength you saved as `studio`.

## Tests

The [Tests workflow](https://github.com/adulau/phototek/actions/workflows/tests.yml)
runs on pull requests and pushes to `main`. You can also start it manually
from GitHub Actions. It runs the full suite on Python 3.11, including the
Chromium browser tests and all four Leica DNGs. It also prints the four
cached JPEGs to PDF and plays them with GTK on a virtual Linux display.

Run `python3 -m unittest -v` for offline tests, including JPEG imports with
ExifTool. The optional browser test runs when Python Playwright is installed
and `chromium` is on your PATH. See [the sample instructions](samples/README.md)
to enable the integration tests with the three M11 Monochrom DNGs and
one M Monochrom (Typ 246) DNG. The PDF rendering tests use Pillow,
ReportLab and the Poppler command-line tools (`poppler-utils` on Debian).

## Contributing

See [How to contribute](manual/contribute.qmd) for the low-tek approach,
how to review and test a change, and guidance you can share with an AI agent.

## License

The Phototek code, templates, tests and documentation are licensed under the
[GNU Affero General Public License v3.0](LICENSE) (`AGPL-3.0-only`).
Lexend and Literata are distributed under the [SIL Open Font License 1.1](themes/fonts/OFL.txt).

The four sample photographs, including their previews in the screenshots,
are © Alexandre Dulaunoy and licensed under
[CC BY-SA 4.0 International](https://creativecommons.org/licenses/by-sa/4.0/).
Importing a photograph does not change its license.
