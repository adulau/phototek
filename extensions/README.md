<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# Optional Phototek extensions

Each extension is a standalone program that reads an existing archive.
Run `python3 extensions` from the repository root to list installed commands.
The importer and contact sheet work without this directory.

## Slideshow on Linux

![First of four slides showing windswept trees on a beach with the filename, date, camera, lens and credit](../samples/slideshow.png)

*[Photograph](https://foo.be/phototek/sample/) © Alexandre Dulaunoy,
[CC BY-SA 4.0 International](https://creativecommons.org/licenses/by-sa/4.0/).
The slideshow displays the cached JPEG from the Leica M Monochrom (Typ 246) with captions enabled.*

Playback uses GTK 3 and PyGObject. On Debian or Ubuntu, install them with
`sudo apt install python3-gi gir1.2-gtk-3.0` and use the system Python.
No pip packages, ExifTool, database or server are needed.

For a permanent display, see [A Raspberry Pi in the gallery](https://adulau.github.io/phototek/exhibition.html#sec-pi)
for the wiring diagram, installation, startup on login and a printable page for the attendant.

Run this from the repository root to play on your primary screen.

```sh
/usr/bin/python3 extensions slideshow ~/Pictures/Phototek
```

By default, the show starts with the oldest photo, advances every five
seconds and loops full-screen. Images fit the display without cropping.
To play on a second screen, extend your desktop across both displays,
check the monitor numbers and start the show.

```sh
/usr/bin/python3 extensions slideshow --list-monitors
/usr/bin/python3 extensions slideshow ~/Pictures/Phototek \
    --monitor external --interval 8 --shuffle --captions
```

`--monitor` accepts `primary`, `external` (the first non-primary monitor)
or a number from the list, starting at `0`. If the desktop reports no primary
monitor, the first is treated as primary. An unavailable target stops the
show before it opens a window. Some Wayland compositors decide where to
place windows. Use `--windowed`, move the window to the desired screen and
press **F** to enter full screen.

| Key | Action |
| --- | --- |
| Space | Pause or resume |
| ← / → | Go back or forward, even while paused |
| C | Show or hide captions and credits |
| F | Toggle full screen |
| Esc or Q | Quit |

### A Steidl-inspired slideshow

```sh
/usr/bin/python3 extensions slideshow ~/Pictures/Phototek \
    --theme steidl --captions --interval 8
```

![A full beach photograph with the date in red in the left margin, a numbered caption and credits below](../samples/slideshow-steidl.png)

*Photograph © Alexandre Dulaunoy, [CC BY-SA 4.0 International](https://creativecommons.org/licenses/by-sa/4.0/).*

The default `--theme classic` fills the screen with black behind the photograph.
Steidl leaves a white margin around the whole frame. With `--captions`, Lexend
sets the filename, date and frame number. Literata sets the camera, lens and
credit below the picture. Leave off `--captions` for a silent wall with no
text. Press **C** during playback to switch between the two views.

The player loads the [manual's fonts](../manual/fonts) locally for this show.
If you copy `slideshow.py` on its own, place `Lexend-Regular.ttf`,
`Literata-Regular.ttf` and `OFL.txt` in a `fonts/` folder beside it.
The Classic theme and `--list` work without these files.

### Pick the photos

Check the selection with `--list` using just Python 3.11+ on any computer.
Remove `--list` to play it with the GTK-enabled Python on Linux.

```sh
/usr/bin/python3 extensions slideshow ~/Pictures/Phototek \
    --from 2026-01-01 --to 2026-12-31 --camera M11 --lens Summicron \
    --author Dulaunoy --meta "city=Brussels" --list
```

All filters must match. Dates include both endpoints and either can be
omitted. Camera, lens and author match part of a name, ignoring case.
Repeat `--meta KEY=VALUE` for exact, case-sensitive matches in the sidecar's
`custom` fields.

Use `--shuffle` to randomise once at startup and `--limit 50` to take the
first 50 photos after ordering. Set `--interval` in seconds (0.1 to 86400)
and use `--once` to exit after one pass. Run
`python3 extensions slideshow --help` for all options.

### One slide per photo

The slideshow pairs a DNG with its camera JPEG when the filename before
the extension, capture time and camera model match. Different camera serial
numbers or multiple possible DNGs keep the files separate. A reimported
cache file named `<sha256>.jpg` follows its DNG's date and filters, even if
the JPEG has lost its camera tags. Grouping happens before `--shuffle`
and `--limit` and leaves the archive and contact sheet unchanged.

The slide keeps the DNG caption and uses the JPEG with the most pixels
among the [rendered cache](../README.md#high-quality-jpeg-cache), embedded
preview and matching camera JPEG. The render wins a tie. If playback
cannot open the selected image, it tries the next version on the same
slide. Standalone JPEGs use the credited copy or the original.

The slideshow reads the selection once at startup. It checks JPEG headers
when it needs dimensions missing from the metadata. No raw decoder is
needed. Playback loads one image at a time and skips photos with no
readable JPEG. Restart the show to pick up new imports.

### Export a Raspberry Pi kit

Run the export on your studio computer with Python 3.11 or later. First
check the selection with `--list`, then replace it with `--pi-kit DEST`.
Choose a **new path outside the archive**. A folder is ready to copy to USB.
A destination ending in `.zip` packages the same files under `Gallery/`.

```sh
python3 extensions slideshow ~/Pictures/Phototek --meta show=Hall --list
python3 extensions slideshow ~/Pictures/Phototek --meta show=Hall \
    --interval 8 --pi-kit ~/Gallery
python3 extensions slideshow ~/Pictures/Phototek --meta show=Hall \
    --meta talk=yes --interval 12 --theme steidl --captions --pi-kit ~/Talk.zip
```

All the [selection filters](#pick-the-photos) work together. Pairing comes
before `--shuffle` and `--limit`. The chosen sequence is fixed in the kit,
including any shuffle. Check `frames.txt` for the actual running order.
The launcher remembers the theme, interval, monitor, captions, windowed mode and
whether you specified `--once`. Leave `--once` off to loop continuously.

With `--theme steidl`, both folder and ZIP exports include `fonts/` with the
two typefaces and their SIL Open Font License. Keep it beside `slideshow.py`.
The Pi needs no font installation or network connection for playback.

The exporter compares JPEG dimensions and copies the highest-resolution
usable candidate per frame without recompression. It checks JPEG structure
with standard Python and tests decoding if Pillow is installed. A damaged
candidate falls back to the next version. If a selected slide has no usable
version, the export fails without publishing a partial kit. Review any
warnings about photos missing previews. [Render missing DNGs](../README.md#high-quality-jpeg-cache)
before export if needed.

The `show/` folder holds numbered JPEGs and a playlist with the original
display filenames, capture times, cameras, lenses, credits and orientations.
Raw files, archive sidecars, custom fields and the database stay behind.
**JPEGs retain embedded metadata**, which may include location and serial
numbers. Inspect the files before sharing them.

Copy or extract the kit to `~/Gallery` on a Raspberry Pi OS desktop. Keep
`play.sh`, `slideshow.py`, `README.txt`, `frames.txt` and `show/` together.
Install the playback packages once, then rehearse offline.

```sh
sudo apt update
sudo apt install python3 python3-gi gir1.2-gtk-3.0
sh ~/Gallery/play.sh --list
sh ~/Gallery/play.sh --once
sh ~/Gallery/play.sh
```

The launcher retries a failed start twice. **Q** or **Esc** stops it normally.
Follow the [installation guide](https://adulau.github.io/phototek/exhibition.html#sec-pi)
to start it automatically at desktop login. Re-export from the original
archive to change the selection.

## PDF contact sheets

Print a selection from an existing archive with Python 3.11+, Pillow and
ReportLab. The standalone [pdf.py](pdf.py) script works without the importer,
slideshow, GTK, ExifTool or a display.

```sh
python3 -m pip install Pillow reportlab
python3 extensions pdf ~/Pictures/Phototek ~/Pictures/proofs.pdf \
    --format A4 --per-page 12 --style raw
```

This makes a black sheet with three columns and four rows. **Raw** refers
to the text-free layout. It uses JPEGs from the archive and leaves your
originals untouched. Keep the output PDF outside the archive. A successful
export replaces an existing PDF at that path.

![Four Leica photographs on a text-free black sheet](../samples/pdf-raw.png)

*The four [sample photographs](https://foo.be/phototek/sample/) on one
landscape page with `--style raw --landscape --per-page 4`. Photographs
© Alexandre Dulaunoy, [CC BY-SA 4.0 International](https://creativecommons.org/licenses/by-sa/4.0/).*

### Choose the layout

| `--style` | Printed page |
| --- | --- |
| `grid` (default) | Straight prints with frame numbers and searchable filenames. Dates appear where space allows. |
| `rotated` | Prints with a fine border and a slight tilt in alternating directions. |
| `raw` | Photographs only, with black borders and gutters. Centre crops fill each frame. Add `--no-crop` to see the entire image. |
| `steidl` | Uncropped photographs on white with red dates in the margins, numbered filenames and camera and lens details. |

Use `--title "Street photography"` to change the heading on labelled sheets.
A shared credit appears in the footer. If credits differ, they appear under
the individual prints. The raw template omits all printed text, including
the heading, credits and page numbers. Include credits separately when sharing.

Add `--negative` to any style to invert the photographs. The paper, borders
and labels keep their usual colours. See the [rotated negative sheet](../samples/pdf-negative.png)
for an example. Use `--landscape` to turn the paper sideways independently
of the print style.

| `--format` | Portrait size | Default photos per page | Maximum |
| --- | --- | ---: | ---: |
| A1 | 594 × 841 mm | 96 | 384 |
| A2 | 420 × 594 mm | 48 | 192 |
| A3 | 297 × 420 mm | 24 | 96 |
| A4 (default) | 210 × 297 mm | 12 | 48 |
| A5 | 148 × 210 mm | 6 | 24 |

If the whole selection is smaller than the default, the grid shrinks to fit
the selection. Set `--per-page N` to fix the layout across exports, including
a partially filled last page. For edge-to-edge black paper, choose borderless
printing on a printer that supports it.

### A Steidl-inspired proof

```sh
python3 extensions pdf ~/Pictures/Phototek ~/Pictures/study.pdf \
    --template steidl --title "Study" --format A4 --landscape --per-page 4
```

![Four photographs with vertical dates and captions on a white page](../samples/pdf-steidl.png)

*Photographs © Alexandre Dulaunoy, [CC BY-SA 4.0 International](https://creativecommons.org/licenses/by-sa/4.0/).*

Use `--template steidl` or `--style steidl`. Lexend sets the title, dates and
filenames. Literata sets the equipment details and credits. Use fewer frames
per page if long captions are shortened.

The extension embeds the characters it uses from the [manual's local fonts](../manual/fonts).
Making and reading the PDF works offline without installing fonts. If you
copy `pdf.py` on its own, put `Lexend-Regular.ttf`, `Literata-Regular.ttf` and
`OFL.txt` from `manual/fonts/` in a `fonts/` directory beside the script.
Other layouts and `--list` work without these files.

### Cyanotype negatives

Use `--cyanotype` for a grayscale digital negative on transparency film.
Phototek adjusts each photo after cropping, prints the chosen strength
beside its filename in the terminal and embeds the adjusted pixels losslessly.
This can make the PDF larger. The raw layout stays text-free. The ordinary
`--negative` option still inverts the original colours. Choose one mode per export.

```sh
python3 extensions pdf ~/Pictures/Phototek ~/Pictures/cyanotype.pdf \
    --style raw --landscape --per-page 4 --no-crop --cyanotype --mirror
```

**Ink-side-down contact printing.** Use `--mirror` with `--cyanotype` to
flip each page horizontally. The photos and any captions appear reversed
in the PDF. When you turn the transparency ink-side down against the paper,
the final print has the intended orientation and frame order. Leave mirroring
off in the print driver to avoid flipping twice. Omit `--mirror` if the
printer already mirrors the page. Both automatic and fixed strengths work
with mirroring.

**Automatic strength** is an image-based starting point. Phototek tries
strengths from 1.80 down to 1.00 in steps of 0.05. It picks the strongest
curve that moves at most another 2% of the photo's pixels into the darkest
four negative levels (0–3 of 255). This protects detail in the original
highlights. A photo with very bright areas may stay at 1.00.

**Fixed strength** applies one curve to every photo. Set any value from
1 to 3 with `--cyanotype-strength`. At 1, the result is a simple grayscale
inversion. Higher values darken the midtones while keeping pure black and
white fixed. For an original grayscale value `g` between 0 and 1, the
negative value is `(1 - g) ** strength`.

```sh
python3 extensions pdf ~/Pictures/Phototek ~/Pictures/cyanotype-fixed.pdf \
    --style raw --cyanotype --cyanotype-strength 1.4
```

**Test your process.** The photo alone cannot predict how much UV the
ink and film will block. Print the [mirrored A5 step test](../samples/cyanotype-steps-mirrored.pdf)
for `--cyanotype --mirror` or the [standard A5 step test](../samples/cyanotype-steps.pdf)
for `--cyanotype` alone. Use the same film and printer settings as for your
negatives.

Expose and wash the test with your usual paper, coating and exposure.
Once dry, compare the 21 steps in each row. Look for distinct tones from
deep blue to paper white, especially near the ends. Use that row's strength
for your sheet. Every row has the same black and clear endpoints, so if
neither end prints correctly, check exposure and ink coverage first.

### Compare strengths on one photo

Use `--cyanotype-test` to print the same photo at **1.00, 1.20, 1.40, 1.60,
1.80 and 2.00** on one A4 sheet. Each frame has a strength label and an
11-step grayscale strip processed with the same curve as the photograph.
The [sample sheet](../samples/cyanotype-photo-test.png) shows all six negatives.

```sh
python3 extensions pdf ~/Pictures/Phototek --camera 246 --list
python3 extensions pdf ~/Pictures/Phototek ~/Pictures/strengths.pdf \
    --cyanotype-test --photo L1000228.DNG --mirror
```

Choose a display filename from `--list`. If cameras reused a filename,
narrow the date or camera filters, or pass the 16-character archive prefix
or full SHA-256 to `--photo`. A DNG/JPG pair uses its DNG name. Without
`--photo`, the test uses the first readable photo in the filtered selection.

The test uses the labelled grid so every copy has the same size, orientation
and full framing. Use `--format`, `--landscape` and `--per-page` to change the
layout. With `--mirror`, leave printer mirroring off and place the ink side
against the paper. Keep your film, printer settings and exposure fixed.

After the print dries, compare highlight detail, shadow separation and
the steps under each frame. To refine the result, supply two or more
distinct strengths from 1 to 3 with up to two decimal places. Phototek
prints them in the order given. Then use your preferred value for the
final negative. These commands illustrate a second test and a final print
at 1.35.

```sh
python3 extensions pdf ~/Pictures/Phototek ~/Pictures/fine-test.pdf \
    --photo L1000228.DNG --cyanotype-test --test-strengths 1.25,1.30,1.35,1.40 --mirror
python3 extensions pdf ~/Pictures/Phototek ~/Pictures/final.pdf \
    --photo L1000228.DNG --cyanotype --cyanotype-strength 1.35 --mirror \
    --style raw --no-crop --landscape
```

### Save a cyanotype profile

After comparing the dried prints, save the strength that worked best for
your printer, ink, transparency and paper. Give each setup a name. The
strength and materials below are examples.

```sh
python3 extensions pdf profiles save studio --strength 1.35 \
    --printer "Epson P700" --ink "UltraChrome PRO10" \
    --transparency "Fixxons" --paper "Arches Platine"
python3 extensions pdf profiles list
```

The list shows each name, strength and all four materials. Choose the
profile that matches your setup and use it with any Phototek archive.

```sh
python3 extensions pdf ~/Pictures/Phototek ~/Pictures/film.pdf \
    --cyanotype-profile studio --mirror --style raw --no-crop --landscape
```

Here `--cyanotype-profile studio` applies the same curve as
`--cyanotype --cyanotype-strength 1.35` to every photo. Phototek shows the
setup in the terminal and leaves the PDF layout unchanged. Choose mirroring
and printer settings separately for each print. You can use any layout and
filters. Omit the profile when making a new test sheet or using `--negative`.

If you change materials, test again and save another name. To update an
existing profile, repeat the save command with the new strength (1 to 3)
and `--replace`. Saving and listing need only Python. Each profile is a
local JSON file in `~/.config/phototek/cyanotype/` or
`$XDG_CONFIG_HOME/phototek/cyanotype/` when that variable points to an
absolute path. Copy the file to the same directory on another computer
to reuse the profile there.

### Filter a PDF

Use the [slideshow filters](#pick-the-photos) to select dates, camera, lens,
author and custom fields. Check the selection with `--list` before installing
the PDF packages or choosing an output file.

```sh
python3 extensions pdf ~/Pictures/Phototek --from 2026-01-01 --to 2026-12-31 \
    --camera M11 --lens Summicron --author Dulaunoy --meta "city=Brussels" --list
python3 extensions pdf ~/Pictures/Phototek ~/Pictures/negatives.pdf \
    --camera M11 --format A3 --per-page 8 --landscape --style rotated \
    --negative --title "M11 Monochrom" --limit 24
```

Photos are ordered oldest first. Add `--shuffle` to randomise before applying
`--limit`. The [same pairing rules](#one-slide-per-photo) keep a DNG and its
matching JPEG in one frame. Printing tries the largest JPEG first, corrects
orientation and downsamples for print at up to 300 pixels per inch. It tries
the next available copy if decoding fails. Unreadable photos are reported
and skipped. An empty selection leaves an existing PDF untouched.

## Add an extension

1. Place a standalone Python script named `NAME.py` in this directory.
   The launcher lists sibling scripts, skips names starting with `_` and
   runs only the command you name. Install only code you trust.
2. Accept the archive directory as the first positional argument, provide
   `--help` and keep any extra dependencies local to your extension.
   The launcher passes the remaining arguments through unchanged.
3. Treat the archive as read-only. Read `metadata/<sha256>.json` directly
   and keep any output separate. The importer never loads extension code.

The [archive format](../README.md#how-the-archive-works) is the interface.
Each JSON record has a `sha256` matching its filename stem, an ISO
`taken_at`, the display `filename`, a relative `original` path, `author`,
`license`, `custom` fields and ExifTool `tags`. New imports omit matching
Phototek checksum prefixes from `filename`. Resolve image paths relative
to the archive and check that they stay within it. When present,
`jpeg_cache.path` points to `jpeg-cache/<sha256>.jpg`. Verify the file
exists and matches `jpeg_cache.bytes` before using it. These pixels are
already upright. Do not apply the original EXIF orientation again.
The embedded preview lives at `previews/<sha256>.jpg`. You can ignore
`metadata/cache.sqlite3`, `metadata/sheets/` and `index.html`.

See [slideshow.py](slideshow.py) for a working example. You can also copy
that file alone to another Linux machine and run it directly.

```sh
/usr/bin/python3 slideshow.py /mnt/photos/Phototek --once
```
