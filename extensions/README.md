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
