#!/usr/bin/python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Play a Phototek slideshow on Linux or export a portable Raspberry Pi exhibition."""

import argparse
import json
import random
import re
import shutil
import stat
import struct
import sys
import tempfile
import zipfile
from collections import defaultdict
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

    def listing(self):
        return f"{self.taken.isoformat()}\t{self.filename}\t{self.camera}\t{self.lens}"


def jpeg_pixels(path, *, check_end=False):
    """Read the JPEG frame dimensions without decoding pixels or loading EXIF."""
    try:
        with path.open("rb") as stream:
            if stream.read(2) != b"\xff\xd8":
                return 0
            pixels = 0
            while stream.read(1) == b"\xff":
                marker = stream.read(1)
                while marker == b"\xff":
                    marker = stream.read(1)
                if marker == b"\xda" and pixels:
                    # Check after the scan starts, past any EXIF thumbnail.
                    # A Leica MakerNotes trailer can follow the end marker.
                    tail = b""
                    while block := stream.read(1024 * 1024):
                        if b"\xff\xd9" in tail + block:
                            return pixels
                        tail = block[-1:]
                    break
                if marker in (b"\xd9", b"\xda"):
                    break
                size = int.from_bytes(stream.read(2), "big")
                if size < 2:
                    break
                if marker in (b"\xc0", b"\xc1", b"\xc2", b"\xc3") and size >= 8:
                    height, width = struct.unpack(">xHH", stream.read(5))
                    pixels = width * height
                    if not check_end:
                        return pixels
                    size -= 5
                stream.seek(size - 2, 1)
    except (OSError, struct.error):
        pass
    return 0


@dataclass(frozen=True)
class Image:
    path: Path
    orientation: int
    width: int = 0
    height: int = 0

    def pixels(self):
        if all(isinstance(n, int) and n > 0 for n in (self.width, self.height)):
            return self.width * self.height
        # A DNG's image dimensions describe the sensor, not its embedded JPEG.
        return jpeg_pixels(self.path)


@dataclass
class Photo:
    digest: str
    taken: datetime
    filename: str
    camera: str
    serial: str
    lens: str
    credit: str
    matches: bool
    images: list[Image]

    @property
    def stem(self):
        # Older archives can retain the Phototek prefix in the display name.
        return Path(self.filename).stem.casefold().removeprefix(self.digest[:16] + "_")

    @property
    def capture(self):
        return self.stem, self.taken, self.camera.casefold()

    def slide(self, measure=False):
        if len(self.images) > 1:
            # Measure the actual candidates before discarding all but one in a kit.
            key = (lambda image: jpeg_pixels(image.path)) if measure else Image.pixels
            self.images.sort(key=key, reverse=True)
        # Preserve the original caption even if playback has to try another file.
        slide = None
        for image in reversed(self.images):
            slide = Slide(image.path, self.taken, self.filename, self.camera, self.lens,
                          self.credit, image.orientation, fallback=slide)
        return slide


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


def read_photo(root, sidecar, args):
    photo = json.loads(sidecar.read_bytes())
    digest = sidecar.stem
    if (photo["sha256"] != digest or not isinstance(photo["tags"], dict)
            or not isinstance(photo["custom"], dict) or not isinstance(photo["filename"], str)
            or not isinstance(photo.get("author", ""), str)
            or not isinstance(photo.get("license", ""), str)):
        raise ValueError("invalid metadata")
    taken = datetime.fromisoformat(photo["taken_at"])
    tags = display_tags(photo["tags"])
    camera = tags.get("IFD0:Model") or tags.get("IFD0:Make", "")
    lens = tags.get("ExifIFD:LensModel") or tags.get("Composite:LensID") or tags.get("ExifIFD:LensInfo", "")
    author = photo.get("author", "")
    queries = ((args.camera, camera), (args.lens, lens), (args.author, author))
    matches = (args.start <= taken.date() <= args.end
               and all(photo["custom"].get(key) == value for key, value in args.meta)
               and all(query.casefold() in value.casefold() for query, value in queries))
    serial = (tags.get("ExifIFD:SerialNumber") or tags.get("IFD0:CameraSerialNumber")
              or tags.get("ExifIFD:BodySerialNumber", ""))
    credit = " · ".join(filter(None, (author, photo.get("license"))))
    result = Photo(digest, taken, photo["filename"], camera, serial, lens, credit, matches, [])
    # A reimported cache can have a different date and no camera tags.
    jpeg = Path(result.filename).suffix.lower() in (".jpg", ".jpeg")
    if not matches and not (jpeg and re.fullmatch(r"[a-f0-9]{64}", result.stem)):
        return result

    image = archive_path(root, f"previews/{digest}.jpg")
    if not image.is_file() and jpeg:
        image = archive_path(root, photo["original"])
        if image.suffix.lower() not in (".jpg", ".jpeg") or not image.is_file():
            raise ValueError("missing JPEG original")
    if image.is_file():
        dimensions = photo["tags"] if jpeg else {}
        result.images.append(Image(image, int(tags.get("IFD0:Orientation", 1)),
                                   dimensions.get("File:ImageWidth", 0), dimensions.get("File:ImageHeight", 0)))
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
                result.images.insert(0, Image(path, 1, cache.get("width", 0), cache.get("height", 0)))
    return result


def group_photos(photos):
    """Join camera pairs and reimported previews before ordering or limiting."""
    raws = {p.digest: p for p in photos if p.filename.lower().endswith(".dng")}
    captures = defaultdict(list)
    for raw in raws.values():
        if raw.matches:
            captures[raw.capture].append(raw)

    candidates = defaultdict(list)
    for photo in photos:
        if photo.digest in raws:
            continue
        if owner := raws.get(photo.stem):
            # A cache follows the original's filters, including its capture date.
            candidates[owner.digest].append(photo)
            continue
        if not photo.matches:
            continue
        partners = [raw for raw in captures.get(photo.capture, ())
                    if not raw.serial or not photo.serial or raw.serial == photo.serial]
        if len(partners) == 1:
            candidates[partners[0].digest].append(photo)
        else:
            yield photo

    for raw in raws.values():
        if not raw.matches:
            continue
        # A DNG without a serial must not bridge two different cameras.
        # Decide before merging so the directory order cannot pick a winner.
        members = candidates[raw.digest]
        serials = {p.serial for p in (raw, *members) if p.serial}
        for photo in members:
            if len(serials) <= 1 or (photo.stem == raw.digest and not photo.serial):
                raw.images.extend(photo.images)
            elif photo.matches:
                yield photo
        yield raw


def select_slides(args, *, measure=False):
    root = args.archive.resolve()
    metadata = archive_path(root, "metadata")
    if not metadata.is_dir():
        playlist = archive_path(root, "playlist.json")
        if playlist.is_file():
            return read_kit(root, playlist, args)
        raise ValueError(f"no Phototek metadata directory in {root}")
    photos = []
    for sidecar in metadata.glob("*.json"):
        if not re.fullmatch(r"[a-f0-9]{64}", sidecar.stem) or sidecar.is_symlink() or not sidecar.is_file():
            continue
        try:
            photos.append(read_photo(root, sidecar, args))
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
            print(f"Skipping {sidecar.name}: {error}", file=sys.stderr)
    selection = []
    for photo in group_photos(photos):
        if photo.images:
            selection.append(photo)
        else:
            print(f"Skipping {photo.filename}: no cached or embedded JPEG preview", file=sys.stderr)
    if not selection:
        raise ValueError("no displayable photos matched")
    if args.shuffle:
        random.shuffle(selection)
    else:
        selection.sort(key=lambda p: (p.taken.isoformat(), p.filename, p.digest))
    return [photo.slide(measure) for photo in selection[:args.limit]]


def read_kit(root, playlist, args):
    """Keep the exhibition order, even when the studio shuffled the selection."""
    if (args.meta or args.camera or args.lens or args.author or args.start != date.min
            or args.end != date.max or args.pi_kit):
        raise ValueError("use the source archive to filter or export an exhibition")
    frames = json.loads(playlist.read_bytes())
    if not isinstance(frames, list) or not frames:
        raise ValueError("invalid or empty exhibition playlist")
    slides = []
    for number, frame in enumerate(frames, 1):
        # Never interpret a caption or a path from the playlist as a file name.
        path = archive_path(root, f"{number:06d}.jpg")
        if not path.is_file():
            raise ValueError(f"missing exhibition JPEG {path.name}")
        if (not isinstance(frame, dict) or type(frame.get("orientation")) is not int
                or not all(isinstance(frame.get(key), str)
                           for key in ("taken", "filename", "camera", "lens", "credit"))):
            raise ValueError(f"invalid exhibition frame {number}")
        slides.append(Slide(path, datetime.fromisoformat(frame["taken"]), frame["filename"],
                            frame["camera"], frame["lens"], frame["credit"], frame["orientation"]))
    if args.shuffle:
        random.shuffle(slides)
    return slides[:args.limit]


def usable_jpeg(path):
    """Decode at reduced size if Pillow is installed, otherwise check JPEG structure."""
    try:
        from PIL import Image as decoder
    except ImportError:
        return jpeg_pixels(path, check_end=True) > 0
    try:
        with decoder.open(path, formats=["JPEG"]) as image:
            image.draft("RGB", (1, 1))
            image.load()
        return True
    except (OSError, ValueError, decoder.DecompressionBombError):
        return False


def exhibition_image(slide):
    """Try the same alternatives as the player without requiring a display."""
    candidate = slide
    while candidate:
        if usable_jpeg(candidate.path):
            return candidate
        print(f"Skipping unreadable JPEG {candidate.path.name}", file=sys.stderr)
        candidate = candidate.fallback
    raise ValueError(f"no usable JPEG for {slide.filename}")


def steidl_files(*, include_license=False):
    """Use the kit's own fonts or the same files as the manual in a checkout."""
    directory = Path(__file__).resolve().parent
    fonts = directory / "fonts"
    if directory.name == "extensions" and not fonts.is_dir():
        fonts = directory.parent / "manual" / "fonts"
    paths = [fonts / f"{family}-Regular.ttf" for family in ("Lexend", "Literata")]
    if include_license:
        paths.append(fonts / "OFL.txt")
    for path in paths:
        if not path.is_file():
            raise ValueError(f"missing {path}. Copy manual/fonts/ beside slideshow.py for Steidl")
    return paths


def register_steidl_fonts(context):
    """Load local typefaces only for this process. No font installation or font cache command."""
    from gi.repository import Pango

    paths = steidl_files()
    if hasattr(Pango.FontMap, "add_font_file"):  # Raspberry Pi OS Trixie, Pango 1.56+
        for path in paths:
            if not context.get_font_map().add_font_file(str(path)):
                raise ValueError(f"cannot load font {path}")
        return

    # Older GTK 3 desktops (Bookworm, Ubuntu 24.04) expose this through Fontconfig.
    import ctypes
    import gi
    gi.require_version("PangoFc", "1.0")
    from gi.repository import PangoFc

    add = ctypes.CDLL("libfontconfig.so.1").FcConfigAppFontAddFile
    add.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    add.restype = ctypes.c_int
    for path in paths:
        if not add(None, bytes(path)):
            raise ValueError(f"cannot load font {path}")
    PangoFc.FontMap.config_changed(context.get_font_map())


def pi_launcher(args):
    if args.monitor not in ("primary", "external") and not args.monitor.isdecimal():
        raise ValueError("use primary, external or a monitor number")
    options = f"--monitor {args.monitor} --interval {args.interval:g}"
    for name in ("captions", "once", "windowed"):
        if getattr(args, name):
            options += f" --{name}"
    if args.theme == "steidl":
        options += " --theme steidl"
    return f"""#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-only
# Run from the exhibition user's desktop session. Quit with Q or Esc.
cd "$(dirname "$0")" || exit 1
for attempt in 1 2 3; do
    echo "$(date) — Phototek start $attempt" >&2
    /usr/bin/python3 slideshow.py show {options} "$@" && exit 0
    if [ "$attempt" -lt 3 ]; then
        sleep 5
    fi
done
exit 1
"""


PI_README = """Phototek exhibition

Use Raspberry Pi OS with the desktop and Python 3.11 or newer.
In Terminal on the Pi, install the player dependencies while online.

    sudo apt update
    sudo apt install python3 python3-gi gir1.2-gtk-3.0

Copy this folder to ~/Gallery. From the desktop run

    sh "$HOME/Gallery/play.sh"

Compare the sequence with frames.txt. Space pauses, arrows step, C toggles
credits and Q quits. Disable screen blanking and the display's sleep timer.
To start on desktop login with labwc, append this line once to
~/.config/labwc/autostart, keeping any existing lines.

    sh "$HOME/Gallery/play.sh" >"$HOME/gallery.log" 2>&1 &

Keep the folder together. JPEGs retain their embedded metadata.
Photographs retain their own licences. Player and launcher are AGPL-3.0-only.
https://github.com/adulau/phototek
https://adulau.github.io/phototek/exhibition.html#sec-pi
"""


def export_pi_kit(args, slides):
    target = args.pi_kit
    if target.resolve().is_relative_to(args.archive.resolve()):
        raise ValueError("choose a kit destination outside the archive")
    if target.exists() or target.is_symlink():
        raise ValueError(f"kit destination already exists: {target}")
    launcher = pi_launcher(args)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".phototek-") as temp:
        kit = Path(temp) / "Gallery"
        show = kit / "show"
        show.mkdir(parents=True)
        script = Path(__file__).resolve()
        shutil.copyfile(script, kit / "slideshow.py")
        license_file = script.parent.parent / "LICENSE"
        if script.parent.name == "extensions" and license_file.is_file() and not license_file.is_symlink():
            shutil.copyfile(license_file, kit / "LICENSE")
        (kit / "play.sh").write_text(launcher, encoding="utf-8", newline="\n")
        (kit / "play.sh").chmod(0o755)
        readme = PI_README
        if args.theme == "steidl":
            (kit / "fonts").mkdir()
            for path in steidl_files(include_license=True):
                shutil.copyfile(path, kit / "fonts" / path.name)
            readme += """
Keep the fonts/ folder beside slideshow.py. The Steidl theme loads Lexend
and Literata locally under the SIL Open Font License (fonts/OFL.txt).
No font installation is needed. Press C to show or hide captions.
"""
        (kit / "README.txt").write_text(readme, encoding="utf-8")
        frames = []
        images = []
        for number, slide in enumerate(slides, 1):
            image = exhibition_image(slide)
            images.append((image.path, show / f"{number:06d}.jpg"))
            frames.append(dict(taken=slide.taken.isoformat(), filename=slide.filename,
                               camera=slide.camera, lens=slide.lens, credit=slide.credit,
                               orientation=image.orientation))
        (show / "playlist.json").write_text(json.dumps(frames, ensure_ascii=False), encoding="utf-8")
        (kit / "frames.txt").write_text("".join(s.listing() + "\n" for s in slides),
                                        encoding="utf-8", newline="\n")
        if target.suffix.lower() == ".zip":
            # Stream JPEGs straight into the ZIP without staging a second copy.
            packed = Path(temp) / "Gallery.zip"
            with zipfile.ZipFile(packed, "w", strict_timestamps=False) as archive:
                for path in kit.rglob("*"):
                    if path.is_file():
                        archive.write(path, path.relative_to(temp))
                for source, dest in images:
                    archive.write(source, dest.relative_to(temp))
            packed.rename(target)
        else:
            for source, dest in images:
                shutil.copyfile(source, dest)
            kit.rename(target)
    print(f"Exported {len(slides)} photos to {target}")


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


def steidl_style(unit):
    return f"""
        window {{ background: white }}
        label {{ color: #141414; font: {unit}px Lexend; text-shadow: none }}
        #title {{ font-size: {round(1.45 * unit)}px }}
        #subtitle {{ color: #414141; font: {unit}px Literata }}
        #date, #counter {{ color: #b4281a }}
        #pause {{ color: white; margin: {unit}px; padding: {unit // 2}px {unit}px; background: #b4281a }}
    """.encode()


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
    steidl = args.theme == "steidl"
    if steidl:
        register_steidl_fonts(window.get_pango_context())
    window.connect("destroy", lambda *_: Gtk.main_quit())
    rect = monitors[index].get_geometry()
    windowed_size = min(960, rect.width), min(640, rect.height)
    # GTK can allocate the window before the compositor confirms fullscreen.
    initial_size = windowed_size if args.windowed else (rect.width, rect.height)
    window.set_default_size(*initial_size)
    window.move(rect.x, rect.y)
    overlay = Gtk.Overlay()
    window.add(overlay)
    overlay.add(Gtk.DrawingArea())
    image = Gtk.Image()
    overlay.add_overlay(image)
    caption = Gtk.Box(valign=Gtk.Align.END, spacing=24)
    details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    title = Gtk.Label(xalign=0, name="title")
    subtitle = Gtk.Label(xalign=0, name="subtitle")
    for label in (title, subtitle):
        label.set_ellipsize(Pango.EllipsizeMode.END)
        details.add(label)
    counter = Gtk.Label(name="counter", valign=Gtk.Align.START if steidl else Gtk.Align.END)
    caption.pack_start(details, True, True, 0)
    caption.pack_end(counter, False, False, 0)
    overlay.add_overlay(caption)
    paused = Gtk.Label(label="Paused", name="pause", halign=Gtk.Align.END, valign=Gtk.Align.START)
    overlay.add_overlay(paused)
    style = Gtk.CssProvider()
    if steidl:
        stamp = Gtk.Label(name="date", angle=90, halign=Gtk.Align.START, valign=Gtk.Align.START)
        overlay.add_overlay(stamp)
        stamp.get_style_context().add_provider(style, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    else:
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

    def show(step=0, *, reschedule=True):
        nonlocal position, failed
        width, height = overlay.get_allocated_width(), overlay.get_allocated_height()
        if steidl:
            # Keep the print and its caption centred together, without covering any pixels.
            inset = 2 * unit
            footer = 5 * unit if caption.get_visible() else 0
            image.set_margin_bottom(footer)
            print_width = max(1, width - 2 * (inset + unit if footer else inset))
            print_height = max(1, height - 2 * inset - footer)
        else:
            print_width, print_height = width, height
        position += step
        while slides:
            if position >= len(slides) and args.once:
                window.destroy()
                return
            position %= len(slides)
            slide = slides[position]
            try:
                pixbuf = load_image(GdkPixbuf, slide, print_width, print_height)
                image.set_from_pixbuf(pixbuf)
            except GLib.Error as error:
                if slide.fallback:
                    slides[position] = slide.fallback
                    continue
                print(f"Skipping {slide.filename}: {error}", file=sys.stderr)
                slides.pop(position)
                if step < 0:
                    position -= 1
                continue
            taken = slide.taken.date().isoformat()
            fields = (slide.camera, slide.lens, slide.credit)
            title.set_text(slide.filename)
            if steidl:
                # Align the date to the print and allow a wider caption for portraits.
                left = (width - pixbuf.get_width()) // 2
                top = (height - footer - pixbuf.get_height()) // 2
                stamp.set_text(taken)
                stamp.set_margin_start(max(0, left - 2 * unit))
                # Move a panoramic frame's date up clear of the caption.
                stamp.set_margin_top(max(0, top - max(0, 6 * unit - pixbuf.get_height())))
                margin = min(left, max(inset, (width - 62 * unit) // 2))
                caption.set_margin_start(margin)
                caption.set_margin_end(margin)
                caption.set_margin_bottom(max(0, top))
                counter.set_text(f"{position + 1:02d}   /   {len(slides):02d}")
            else:
                fields = (taken, *fields)
                counter.set_text(f"{position + 1} / {len(slides)}")
            subtitle.set_text(" · ".join(filter(None, fields)))
            if reschedule:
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
        nonlocal windowed_size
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
            if steidl:
                stamp.set_visible(caption.get_visible())
                show(reschedule=False)
        elif key == "f":
            if window.get_window().get_state() & Gdk.WindowState.FULLSCREEN:
                window.unfullscreen()
                window.resize(*windowed_size)
            else:
                windowed_size = window.get_size()
                window.fullscreen()

    def window_state(_, event):
        fullscreen = event.new_window_state & Gdk.WindowState.FULLSCREEN
        cursor = Gdk.Cursor.new_for_display(display, Gdk.CursorType.BLANK_CURSOR) if fullscreen else None
        window.get_window().set_cursor(cursor)

    size = None
    unit = 0

    def resize(_, allocation):
        nonlocal size, unit
        if size != (allocation.width, allocation.height):
            size = allocation.width, allocation.height
            if steidl:
                unit = max(10, round(min(allocation.width / 65, allocation.height / 50)))
                style.load_from_data(steidl_style(unit))
            GLib.idle_add(show)

    window.connect("key-press-event", key_pressed)
    window.connect("window-state-event", window_state)
    overlay.connect("size-allocate", resize)
    if not args.windowed:
        window.fullscreen_on_monitor(display.get_default_screen(), index)
    window.show_all()
    paused.hide()
    caption.set_visible(args.captions)
    if steidl:
        stamp.set_visible(args.captions)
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
    listing.add_argument("--pi-kit", type=Path, metavar="DEST",
                         help="export the selection and Raspberry Pi player to a new folder or .zip")
    parser.add_argument("--monitor", default="primary", help="primary (default), external or a monitor number")
    parser.add_argument("--windowed", action="store_true", help="start in a movable window")
    parser.add_argument("--interval", type=float, default=5, help="seconds per photo (default: 5)")
    parser.add_argument("--once", action="store_true", help="exit after one pass instead of looping")
    parser.add_argument("--shuffle", action="store_true", help="randomise the order before playback")
    parser.add_argument("--limit", type=int, help="maximum number of photos")
    parser.add_argument("--captions", action="store_true", help="show photo details and credits")
    parser.add_argument("--theme", choices=("classic", "steidl"), default="classic",
                        help="black screen (default) or Steidl white margins with local Lexend and Literata")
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
        slides = select_slides(args, measure=bool(args.pi_kit))
        if args.pi_kit:
            export_pi_kit(args, slides)
            return 0
        if args.list:
            for slide in slides:
                print(slide.listing())
            return 0
        return play(args, slides)
    except (ValueError, OSError, RuntimeError) as error:
        print(f"slideshow: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
