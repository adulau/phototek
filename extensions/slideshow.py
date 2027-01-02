#!/usr/bin/python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Play an automatic slideshow from a read-only Phototek archive on Linux."""

import argparse
import json
import random
import re
import stat
import sys
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path


@dataclass(frozen=True)
class Slide:
    path: Path
    taken: datetime
    filename: str
    camera: str
    lens: str
    credit: str
    orientation: int
    fallback: "Slide | None" = None


def display_tags(tags):
    """Keep the first non-empty value across ExifTool's CopyN groups."""
    values = {}
    for key, value in tags.items():
        if isinstance(value, list):
            value = ", ".join(map(str, value))
        if value is not None and str(value).strip():
            values.setdefault(re.sub(r":Copy\d+:", ":", key), str(value).strip())
    return values


def archive_path(root, relative):
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError("invalid archive path")
    resolved = (root / path).resolve()
    if not resolved.is_relative_to(root):
        raise ValueError("path leaves the archive")
    return resolved


def read_slide(root, sidecar, args):
    photo = json.loads(sidecar.read_bytes())
    digest = sidecar.stem
    if (photo["sha256"] != digest or not isinstance(photo["tags"], dict)
            or not isinstance(photo["custom"], dict) or not isinstance(photo["filename"], str)
            or not isinstance(photo.get("author", ""), str)
            or not isinstance(photo.get("license", ""), str)):
        raise ValueError("invalid metadata")
    taken = datetime.fromisoformat(photo["taken_at"])
    if not args.start <= taken.date() <= args.end:
        return None
    if any(photo["custom"].get(key) != value for key, value in args.meta):
        return None
    tags = display_tags(photo["tags"])
    camera = tags.get("IFD0:Model") or tags.get("IFD0:Make", "")
    lens = tags.get("ExifIFD:LensModel") or tags.get("Composite:LensID") or tags.get("ExifIFD:LensInfo", "")
    author = photo.get("author", "")
    for query, value in ((args.camera, camera), (args.lens, lens), (args.author, author)):
        if query.casefold() not in value.casefold():
            return None

    credit = " · ".join(filter(None, (author, photo.get("license"))))
    details = (taken, photo["filename"], camera, lens, credit)
    image = archive_path(root, f"previews/{digest}.jpg")
    if not image.is_file() and tags.get("File:FileType") == "JPEG":
        image = archive_path(root, photo["original"])
        if image.suffix.lower() not in (".jpg", ".jpeg") or not image.is_file():
            raise ValueError("missing JPEG original")
    preview = Slide(image, *details, int(tags.get("IFD0:Orientation", 1))) if image.is_file() else None
    cache = photo.get("jpeg_cache")
    relative = f"jpeg-cache/{digest}.jpg"
    if isinstance(cache, dict) and cache.get("path") == relative:
        path = root / relative
        try:
            info = path.lstat()
        except OSError:
            pass
        else:
            if (not path.parent.is_symlink() and stat.S_ISREG(info.st_mode)
                    and info.st_size and info.st_size == cache.get("bytes")):
                # The renderer already applied the original's orientation.
                return Slide(path, *details, 1, fallback=preview)
    if not preview:
        raise ValueError("no cached or embedded JPEG preview")
    return preview


def select_slides(args):
    root = args.archive.resolve()
    metadata = archive_path(root, "metadata")
    if not metadata.is_dir():
        raise ValueError(f"no Phototek metadata directory in {root}")
    slides = []
    for sidecar in metadata.glob("*.json"):
        if not re.fullmatch(r"[a-f0-9]{64}", sidecar.stem) or sidecar.is_symlink() or not sidecar.is_file():
            continue
        try:
            slide = read_slide(root, sidecar, args)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
            print(f"Skipping {sidecar.name}: {error}", file=sys.stderr)
            continue
        if slide:
            slides.append(slide)
    if not slides:
        raise ValueError("no displayable photos matched")
    if args.shuffle:
        random.shuffle(slides)
    else:
        slides.sort(key=lambda s: (s.taken.isoformat(), s.filename, s.path))
    return slides[:args.limit]


def monitor_index(choice, count, primary):
    if choice == "primary" and count:
        return primary
    if choice == "external":
        return next((i for i in range(count) if i != primary), None)
    if choice.isdecimal() and int(choice) < count:
        return int(choice)
    return None


def load_image(pixbuf, slide, width, height):
    # The DNG orientation lives in the sidecar, not necessarily in its preview.
    orientation = slide.orientation
    if orientation in (5, 6, 7, 8):
        width, height = height, width
    image = pixbuf.Pixbuf.new_from_file_at_scale(str(slide.path), width, height, True)
    if orientation in (2, 4, 5, 7):
        image = image.flip(orientation != 4)
    angle = {3: 180, 5: 90, 6: 270, 7: 270, 8: 90}.get(orientation)
    return image.rotate_simple(pixbuf.PixbufRotation(angle)) if angle else image


def play(args, slides):
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango
    except (ImportError, ValueError) as error:
        raise ValueError("use /usr/bin/python3 with GTK 3 and PyGObject "
                         "(Debian/Ubuntu packages python3-gi and gir1.2-gtk-3.0)") from error
    if not Gtk.init_check()[0]:
        raise ValueError("no graphical display available, use --list to check the selection")

    display = Gdk.Display.get_default()
    monitors = [display.get_monitor(i) for i in range(display.get_n_monitors())]
    primary = next((i for i, monitor in enumerate(monitors) if monitor.is_primary()), 0)
    if args.list_monitors:
        for i, monitor in enumerate(monitors):
            rect = monitor.get_geometry()
            print(f"{i}  {monitor.get_model() or 'Monitor'}  {rect.width}x{rect.height}"
                  + ("  primary" if i == primary else ""))
        return 0
    index = monitor_index(args.monitor, len(monitors), primary)
    if index is None:
        raise ValueError(f"monitor {args.monitor!r} is unavailable, see --list-monitors")

    window = Gtk.Window(title="Phototek Slideshow")
    window.connect("destroy", lambda *_: Gtk.main_quit())
    rect = monitors[index].get_geometry()
    window.set_default_size(min(960, rect.width), min(640, rect.height))
    window.move(rect.x, rect.y)
    overlay = Gtk.Overlay()
    window.add(overlay)
    overlay.add(Gtk.DrawingArea())
    image = Gtk.Image()
    overlay.add_overlay(image)
    caption = Gtk.Box(valign=Gtk.Align.END, spacing=24)
    details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    title = Gtk.Label(xalign=0, name="title")
    subtitle = Gtk.Label(xalign=0)
    for label in (title, subtitle):
        label.set_ellipsize(Pango.EllipsizeMode.END)
        details.add(label)
    counter = Gtk.Label(valign=Gtk.Align.END)
    caption.pack_start(details, True, True, 0)
    caption.pack_end(counter, False, False, 0)
    overlay.add_overlay(caption)
    paused = Gtk.Label(label="Paused", name="pause", halign=Gtk.Align.END, valign=Gtk.Align.START)
    overlay.add_overlay(paused)
    style = Gtk.CssProvider()
    style.load_from_data(b"""
        window { background: black }
        box { padding: 48px 30px 24px; background: linear-gradient(transparent, rgba(0,0,0,0.9)) }
        label { color: white; font: 15px Sans; text-shadow: 0 1px 3px black }
        #title { font: bold 20px Sans }
        #pause { margin: 20px; padding: 8px 16px; background: rgba(0,0,0,0.7); border-radius: 20px }
    """)
    for widget in (window, caption, title, subtitle, counter, paused):
        widget.get_style_context().add_provider(style, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    position = 0
    timer = None
    failed = False

    def schedule():
        nonlocal timer
        if timer is not None:
            GLib.source_remove(timer)
            timer = None
        if not paused.get_visible() and (args.once or len(slides) > 1):
            timer = GLib.timeout_add(round(args.interval * 1000), advance)

    def show(step=0):
        nonlocal position, failed
        width, height = overlay.get_allocated_width(), overlay.get_allocated_height()
        position += step
        while slides:
            if position >= len(slides) and args.once:
                window.destroy()
                return
            position %= len(slides)
            slide = slides[position]
            try:
                image.set_from_pixbuf(load_image(GdkPixbuf, slide, width, height))
            except GLib.Error as error:
                if slide.fallback:
                    slides[position] = slide.fallback
                    continue
                print(f"Skipping {slide.filename}: {error}", file=sys.stderr)
                slides.pop(position)
                if step < 0:
                    position -= 1
                continue
            fields = (f"{slide.taken:%Y-%m-%d}", slide.camera, slide.lens, slide.credit)
            title.set_text(slide.filename)
            subtitle.set_text(" · ".join(filter(None, fields)))
            counter.set_text(f"{position + 1} / {len(slides)}")
            schedule()
            return
        failed = True
        window.destroy()

    def advance():
        nonlocal timer
        timer = None
        show(1)
        return GLib.SOURCE_REMOVE

    def key_pressed(_, event):
        key = Gdk.keyval_name(event.keyval)
        if key in ("Escape", "q"):
            window.destroy()
        elif key in ("Left", "Right"):
            show(-1 if key == "Left" else 1)
        elif key == "space":
            paused.set_visible(not paused.get_visible())
            schedule()
        elif key == "c":
            caption.set_visible(not caption.get_visible())
        elif key == "f":
            if window.get_window().get_state() & Gdk.WindowState.FULLSCREEN:
                window.unfullscreen()
            else:
                window.fullscreen()

    def window_state(_, event):
        fullscreen = event.new_window_state & Gdk.WindowState.FULLSCREEN
        cursor = Gdk.Cursor.new_for_display(display, Gdk.CursorType.BLANK_CURSOR) if fullscreen else None
        window.get_window().set_cursor(cursor)

    size = None

    def resize(_, allocation):
        nonlocal size
        if size != (allocation.width, allocation.height):
            size = allocation.width, allocation.height
            GLib.idle_add(show)

    window.connect("key-press-event", key_pressed)
    window.connect("window-state-event", window_state)
    overlay.connect("size-allocate", resize)
    window.show_all()
    paused.hide()
    caption.set_visible(args.captions)
    if not args.windowed:
        window.fullscreen_on_monitor(display.get_default_screen(), index)
    Gtk.main()
    if timer is not None:
        GLib.source_remove(timer)
    return int(failed)


def field(text):
    key, sep, value = text.partition("=")
    if not sep or not key:
        raise argparse.ArgumentTypeError("expected KEY=VALUE")
    return key, value


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", nargs="?", type=Path, help="Phototek output directory")
    listing = parser.add_mutually_exclusive_group()
    listing.add_argument("--list-monitors", action="store_true", help="show available display numbers and exit")
    listing.add_argument("--list", action="store_true", help="print the selected photos without starting GTK")
    parser.add_argument("--monitor", default="primary", help="primary (default), external or a monitor number")
    parser.add_argument("--windowed", action="store_true", help="start in a movable window")
    parser.add_argument("--interval", type=float, default=5, help="seconds per photo (default: 5)")
    parser.add_argument("--once", action="store_true", help="exit after one pass instead of looping")
    parser.add_argument("--shuffle", action="store_true", help="randomise the order before playback")
    parser.add_argument("--limit", type=int, help="maximum number of photos")
    parser.add_argument("--captions", action="store_true", help="show photo details and credits")
    parser.add_argument("--from", dest="start", type=date.fromisoformat, default=date.min, metavar="YYYY-MM-DD")
    parser.add_argument("--to", dest="end", type=date.fromisoformat, default=date.max, metavar="YYYY-MM-DD")
    parser.add_argument("--camera", default="", help="match part of a camera model")
    parser.add_argument("--lens", default="", help="match part of a lens model")
    parser.add_argument("--author", default="", help="match part of a photographer's name")
    parser.add_argument("--meta", type=field, action="append", default=[], metavar="KEY=VALUE",
                        help="match a custom field exactly (repeatable)")
    args = parser.parse_args(argv)
    if not args.list_monitors and not args.archive:
        parser.error("provide an archive directory or use --list-monitors")
    if not 0.1 <= args.interval <= 86400:
        parser.error("--interval must be between 0.1 and 86400 seconds")
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    if args.start > args.end:
        parser.error("--from must be on or before --to")
    return args


def main():
    args = parse_args()
    try:
        if args.list_monitors:
            return play(args, [])
        slides = select_slides(args)
        if args.list:
            for slide in slides:
                print(f"{slide.taken.isoformat()}\t{slide.filename}\t{slide.camera}\t{slide.lens}")
            return 0
        return play(args, slides)
    except (ValueError, OSError, RuntimeError) as error:
        print(f"slideshow: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
