#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Print a filtered Phototek archive as a PDF contact sheet."""

import argparse
import io
import json
import math
import os
import random
import re
import sys
import tempfile
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

# ISO 216 dimensions in millimetres and default photographs per page.
PAPER = {"A1": (594, 841, 96), "A2": (420, 594, 48), "A3": (297, 420, 24),
         "A4": (210, 297, 12), "A5": (148, 210, 6)}
MM = 72 / 25.4
MARGIN = 10 * MM
TOP = 26 * MM
BOTTOM = 19 * MM
DEFAULT_TEST_STRENGTHS = (1.0, 1.2, 1.4, 1.6, 1.8, 2.0)
PROFILE_FIELDS = ("printer", "ink", "transparency", "paper")


def profile_dir():
    config = Path(os.environ.get("XDG_CONFIG_HOME", ""))
    if not config.is_absolute():
        config = Path.home() / ".config"
    return config / "phototek" / "cyanotype"


def profile_name(text):
    name = text.strip()
    if not name or not name.isprintable() or "/" in name or "\\" in name or name.startswith("."):
        raise argparse.ArgumentTypeError("use a printable profile name without path separators or a leading dot")
    return name


def validate_profile(profile):
    strength = profile.get("strength") if isinstance(profile, dict) else None
    if type(strength) not in (int, float) or not 1 <= strength <= 3:
        raise ValueError("strength must be a number between 1 and 3")
    for key in PROFILE_FIELDS:
        value = profile.get(key)
        if not isinstance(value, str) or not value.strip() or not value.isprintable():
            raise ValueError(f"{key} must be a non-empty, printable value")


def read_profile(name):
    path = profile_dir() / f"{name}.json"
    try:
        profile = json.loads(path.read_text(encoding="utf-8"))
        validate_profile(profile)
    except FileNotFoundError:
        raise ValueError(f"unknown cyanotype profile {name!r}. Use 'profiles list' to see saved profiles") from None
    except ValueError as error:
        raise ValueError(f"cannot read {path}: {error}") from error
    return profile


def profile_summary(name, profile):
    materials = ", ".join(f"{key}={profile[key]}" for key in PROFILE_FIELDS)
    return f"{name} — strength {profile['strength']}, {materials}"


def manage_profiles(argv):
    parser = argparse.ArgumentParser(prog="pdf profiles", description="Manage local cyanotype print profiles.")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("list", help="show saved strengths and materials")
    save = commands.add_parser("save", help="save a strength chosen from a printed test")
    save.add_argument("name", type=profile_name)
    save.add_argument("--strength", type=float, required=True, help="fixed cyanotype strength from 1 to 3")
    for key in PROFILE_FIELDS:
        save.add_argument(f"--{key}", required=True, type=str.strip)
    save.add_argument("--replace", action="store_true", help="allow replacing an existing profile")
    args = parser.parse_args(argv)
    folder = profile_dir()
    if args.action == "list":
        paths = sorted(folder.glob("*.json"))
        if not paths:
            print("No saved cyanotype profiles.")
        status = 0
        for path in paths:
            try:
                print(profile_summary(path.stem, read_profile(path.stem)))
            except (ValueError, OSError) as error:
                print(f"pdf: {error}", file=sys.stderr)
                status = 1
        return status

    profile = {key: getattr(args, key) for key in PROFILE_FIELDS}
    profile["strength"] = args.strength
    validate_profile(profile)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{args.name}.json"
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        path = Path(temp) / "profile.json"
        path.write_text(json.dumps(profile, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        if args.replace:
            path.replace(target)
        else:
            # Publish the complete file only if no other process saved this name first.
            try:
                target.hardlink_to(path)
            except FileExistsError:
                save.error(f"profile {args.name!r} already exists. Use --replace to update it")
    print(f"Saved {profile_summary(args.name, profile)}")
    return 0


def field(text):
    key, sep, value = text.partition("=")
    if not sep or not key:
        raise argparse.ArgumentTypeError("expected KEY=VALUE")
    return key, value


def strengths(text):
    try:
        values = tuple(float(part) for part in text.split(","))
    except ValueError as error:
        raise argparse.ArgumentTypeError("expected comma-separated strengths") from error
    if len(values) < 2 or len(set(values)) != len(values):
        raise argparse.ArgumentTypeError("provide at least two strengths without duplicates")
    if not all(1 <= value <= 3 and value == round(value, 2) for value in values):
        raise argparse.ArgumentTypeError("strengths must be between 1 and 3 with up to two decimal places")
    return values


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__, epilog="Use 'python3 extensions pdf profiles --help' to save or list cyanotype profiles.")
    parser.add_argument("archive", type=Path, help="read-only Phototek archive")
    parser.add_argument("output", nargs="?", type=Path, help="PDF file outside the archive")
    parser.add_argument("--format", type=str.upper, choices=PAPER, default="A4", help="paper size (default A4)")
    parser.add_argument("--landscape", action="store_true", help="turn the page sideways")
    parser.add_argument("--per-page", type=int, help="photos per page (defaults for A1–A5 are 96, 48, 24, 12, 6)")
    parser.add_argument("--style", "--template", choices=("grid", "rotated", "raw", "steidl"), default="grid",
                        help="labelled grid, tilted prints, text-free black sheet or a Steidl book layout")
    parser.add_argument("--no-crop", action="store_true", help="fit whole photographs in the raw template")
    negatives = parser.add_mutually_exclusive_group()
    negatives.add_argument("--negative", action="store_true", help="invert photo colours, keeping the labels readable")
    negatives.add_argument("--cyanotype", action="store_true",
                           help="make grayscale negatives with automatic strength per photo")
    parser.add_argument("--cyanotype-strength", type=float, metavar="FACTOR",
                        help="use a fixed strength with --cyanotype (1 to 3, higher is darker)")
    parser.add_argument("--cyanotype-profile", type=profile_name, metavar="NAME",
                        help="make cyanotype negatives using a saved print profile")
    parser.add_argument("--cyanotype-test", action="store_true",
                        help="compare labelled strengths on the first readable matching photo")
    parser.add_argument("--test-strengths", type=strengths, metavar="N,N,...",
                        help="strengths for --cyanotype-test (default 1,1.2,1.4,1.6,1.8,2)")
    parser.add_argument("--mirror", action="store_true",
                        help="flip each cyanotype page horizontally for ink-side-down contact printing")
    parser.add_argument("--title", help="heading printed on each page")
    parser.add_argument("--photo", help="select by display filename, 16-character prefix or full SHA-256")
    parser.add_argument("--from", dest="start", type=date.fromisoformat, default=date.min, metavar="YYYY-MM-DD")
    parser.add_argument("--to", dest="end", type=date.fromisoformat, default=date.max, metavar="YYYY-MM-DD")
    parser.add_argument("--camera", default="", help="match part of a camera model")
    parser.add_argument("--lens", default="", help="match part of a lens model")
    parser.add_argument("--author", default="", help="match part of a photographer's name")
    parser.add_argument("--meta", type=field, action="append", default=[], metavar="KEY=VALUE",
                        help="match a custom field exactly (repeatable)")
    parser.add_argument("--shuffle", action="store_true", help="shuffle before applying the limit")
    parser.add_argument("--limit", type=int, help="maximum number of photos")
    parser.add_argument("--list", action="store_true", help="list the selection without writing a PDF")
    args = parser.parse_args(argv)
    if not args.list and not args.output:
        parser.error("provide an output PDF or use --list")
    if args.start > args.end:
        parser.error("--from must be on or before --to")
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    if args.cyanotype_profile:
        if args.negative or args.cyanotype_test or args.cyanotype_strength is not None:
            parser.error("--cyanotype-profile conflicts with --negative, --cyanotype-test and --cyanotype-strength")
        args.cyanotype = True
    if args.cyanotype_test:
        if args.negative or args.cyanotype_strength is not None:
            parser.error("--cyanotype-test cannot be combined with --negative or --cyanotype-strength")
        if args.style != "grid":
            parser.error("--cyanotype-test uses a labelled grid for equal-sized comparisons")
        args.cyanotype = True
        args.test_strengths = args.test_strengths or DEFAULT_TEST_STRENGTHS
    elif args.test_strengths is not None:
        parser.error("--test-strengths requires --cyanotype-test")
    if args.title is None:
        args.title = "Strength test" if args.cyanotype_test else "Contact sheet"
    if args.mirror and not args.cyanotype:
        parser.error("--mirror requires --cyanotype")
    if args.cyanotype_strength is not None:
        if not args.cyanotype:
            parser.error("--cyanotype-strength requires --cyanotype")
        if not 1 <= args.cyanotype_strength <= 3:
            parser.error("--cyanotype-strength must be between 1 and 3")
    default = PAPER[args.format][2]
    if args.per_page is not None and not 1 <= args.per_page <= 4 * default:
        parser.error(f"--per-page must be between 1 and {4 * default} for {args.format}")
    if args.cyanotype_profile:
        profile = read_profile(args.cyanotype_profile)
        args.cyanotype_strength = profile["strength"]
        print(f"Using {profile_summary(args.cyanotype_profile, profile)}", file=sys.stderr)
    return args


@dataclass
class Photo:
    digest: str
    filename: str
    taken: datetime
    camera: str
    lens: str
    serial: str
    credit: str
    matches: bool
    sources: list[tuple[Path, int]]

    @property
    def stem(self):
        return Path(self.filename).stem.casefold().removeprefix(self.digest[:16] + "_")

    @property
    def capture(self):
        return self.stem, self.taken, self.camera.casefold()


def read_photo(root, path, args):
    data = json.loads(path.read_bytes())
    digest = path.stem
    if (data["sha256"] != digest or not isinstance(data["filename"], str)
            or not isinstance(data["tags"], dict) or not isinstance(data["custom"], dict)
            or not isinstance(data.get("author", ""), str) or not isinstance(data.get("license", ""), str)):
        raise ValueError("invalid metadata")
    tags = {}
    for key, value in data["tags"].items():
        if isinstance(value, list):
            value = ", ".join(map(str, value))
        if value is not None and str(value).strip():
            tags.setdefault(re.sub(r":Copy\d+:", ":", key), str(value).strip())
    camera = tags.get("IFD0:Model") or tags.get("IFD0:Make", "")
    lens = tags.get("ExifIFD:LensModel") or tags.get("Composite:LensID") or tags.get("ExifIFD:LensInfo", "")
    serial = (tags.get("ExifIFD:SerialNumber") or tags.get("IFD0:CameraSerialNumber")
              or tags.get("ExifIFD:BodySerialNumber", ""))
    taken = datetime.fromisoformat(data["taken_at"])
    author = data.get("author", "")
    credit = " · ".join(filter(None, (author, data.get("license"))))
    queries = ((args.camera, camera), (args.lens, lens), (args.author, author))
    matches = (args.start <= taken.date() <= args.end
               and all(query.casefold() in value.casefold() for query, value in queries)
               and all(data["custom"].get(key) == value for key, value in args.meta))
    photo = Photo(digest, data["filename"], taken, camera, lens, serial, credit, matches, [])
    # Even outside the date range a reimported cache can belong to a matching DNG.
    if not matches and not re.fullmatch(r"[a-f0-9]{64}", photo.stem):
        return photo

    cache = data.get("jpeg_cache")
    relative = f"jpeg-cache/{digest}.jpg"
    cached = root / relative
    if (isinstance(cache, dict) and cache.get("path") == relative
            and not cached.parent.is_symlink() and not cached.is_symlink() and cached.is_file()
            and cached.stat().st_size == cache.get("bytes") and cache["bytes"] > 0):
        photo.sources.append((cached, 1))  # Rendered pixels are already upright.
    paths = [Path("previews") / f"{digest}.jpg"]
    if photo.filename.lower().endswith((".jpg", ".jpeg")):
        paths.append(Path(data["original"]))
    for path in paths:
        if path.is_absolute() or ".." in path.parts or path.suffix.lower() not in (".jpg", ".jpeg"):
            continue
        image = (root / path).resolve()
        if image.is_relative_to(root) and image.is_file():
            photo.sources.append((image, int(tags.get("IFD0:Orientation", 1))))
    return photo


def group_photos(photos):
    """Attach JPEGs to an unambiguous DNG before ordering and limiting the sheet."""
    raws = {p.digest: p for p in photos if p.filename.lower().endswith(".dng")}
    captures = defaultdict(list)
    for raw in raws.values():
        if raw.matches:
            captures[raw.capture].append(raw)
    pairs = defaultdict(list)
    for photo in photos:
        if photo.digest in raws:
            continue
        if photo.stem in raws:
            pairs[photo.stem].append(photo)
        elif photo.matches:
            owners = [p for p in captures[photo.capture]
                      if not p.serial or not photo.serial or p.serial == photo.serial]
            if len(owners) == 1:
                pairs[owners[0].digest].append(photo)
            else:
                yield photo
    for raw in raws.values():
        if not raw.matches:
            continue
        members = pairs[raw.digest]
        # An unknown serial on the DNG cannot join images from two cameras.
        serials = {p.serial for p in (raw, *members) if p.serial}
        for member in members:
            if len(serials) <= 1 or (member.stem == raw.digest and not member.serial):
                raw.sources.extend(member.sources)
            elif member.matches:
                yield member
        yield raw


def select_photos(args):
    root = args.archive.resolve()
    metadata = root / "metadata"
    if metadata.is_symlink() or not metadata.is_dir():
        raise ValueError(f"no Phototek metadata directory in {root}")
    photos = []
    for path in metadata.glob("*.json"):
        if not re.fullmatch(r"[a-f0-9]{64}", path.stem) or path.is_symlink() or not path.is_file():
            continue
        try:
            photos.append(read_photo(root, path, args))
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
            print(f"Skipping {path.name}: {error}", file=sys.stderr)
    selection = []
    target = args.photo.casefold() if args.photo is not None else None
    for photo in group_photos(photos):
        if target is not None and target not in (photo.filename.casefold(), photo.digest, photo.digest[:16]):
            continue
        if photo.sources:
            selection.append(photo)
        else:
            print(f"Skipping {photo.filename}: no JPEG available", file=sys.stderr)
    if not selection:
        raise ValueError("no displayable photos matched")
    if target is not None and len(selection) > 1:
        raise ValueError("multiple photos match --photo, narrow the filters or use the full SHA-256")
    if args.shuffle:
        random.shuffle(selection)
    else:
        selection.sort(key=lambda p: (p.taken.isoformat(), p.filename, p.digest))
    return selection[:args.limit]


def load_image(photo, width, height, negative, crop=False):
    """Prefer actual JPEG dimensions and fall back if the largest file is damaged."""
    from PIL import Image, ImageOps

    candidates = []
    errors = (OSError, ValueError, Image.DecompressionBombError)
    for path, orientation in photo.sources:
        try:
            with Image.open(path, formats=["JPEG"]) as image:
                candidates.append((image.width * image.height, path, orientation))
        except errors:
            continue
    transforms = {2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180,
                  4: Image.Transpose.FLIP_TOP_BOTTOM, 5: Image.Transpose.TRANSPOSE,
                  6: Image.Transpose.ROTATE_270, 7: Image.Transpose.TRANSVERSE, 8: Image.Transpose.ROTATE_90}
    for _, path, orientation in sorted(candidates, key=lambda source: source[0], reverse=True):
        try:
            with Image.open(path, formats=["JPEG"]) as image:
                # Downsample before rotation. EXIF orientations 5–8 exchange the axes.
                size = (height, width) if orientation in (5, 6, 7, 8) else (width, height)
                if crop:
                    # Trim the pixels themselves so no hidden edges end up in the PDF.
                    scale = min(300 / 72, image.width / size[0], image.height / size[1])
                    pixels = tuple(max(1, round(n * scale)) for n in size)
                    result = ImageOps.fit(image, pixels, method=Image.Resampling.LANCZOS)
                else:
                    image.thumbnail(tuple(math.ceil(n * 300 / 72) for n in size), Image.Resampling.LANCZOS)
                    result = image
                upright = result.convert("L" if result.mode == "L" else "RGB")
                if orientation in transforms:
                    upright = upright.transpose(transforms[orientation])
                return ImageOps.invert(upright) if negative else upright
        except errors:
            continue
    return None


def cyanotype_curve(exponent):
    return [round(255 * ((255 - level) / 255) ** exponent) for level in range(256)]


def cyanotype_negative(image, strength=None):
    """Darken a grayscale negative while keeping pure black and white fixed."""
    gray = image.convert("L")

    if strength is None:
        # Brightest four input levels already invert to 0–3. Allow at most
        # another 2% of the printed pixels to enter that near-black range.
        histogram = gray.histogram()
        limit = sum(histogram[-4:]) + sum(histogram) // 50
        for percent in range(180, 100, -5):
            table = cyanotype_curve(percent / 100)
            if sum(count for level, count in zip(table, histogram) if level <= 3) <= limit:
                return gray.point(table), percent / 100
        strength = 1.0
    return gray.point(cyanotype_curve(strength)), strength


@dataclass(frozen=True)
class Layout:
    size: tuple[float, float]
    per_page: int
    columns: int
    left: float
    top: float
    gap: float
    width: float
    height: float

    def centre(self, slot):
        row, column = divmod(slot, self.columns)
        return (self.left + column * (self.width + self.gap) + self.width / 2,
                self.size[1] - self.top - row * (self.height + self.gap) - self.height / 2)


def steidl_scale(width, height):
    """Scale the margins, title and footer from A4, with a readable minimum for A5."""
    return max(0.85, min(width, height) / (210 * MM))


def layout(args, count):
    width, height, default = PAPER[args.format]
    if args.landscape:
        width, height = height, width
    width, height = width * MM, height * MM
    per_page = args.per_page or min(count, default)
    raw = args.style == "raw"
    scale = steidl_scale(width, height) if args.style == "steidl" else 1
    available_w = width if raw else width - 2 * MARGIN * scale
    available_h = height if raw else height - (TOP + BOTTOM) * scale
    # Maximise the shorter side of a cell so either photo orientation fits.
    columns = max(range(1, per_page + 1),
                  key=lambda n: min(available_w / n, available_h / math.ceil(per_page / n)))
    rows = math.ceil(per_page / columns)
    if raw:
        # A black border a little wider than the gutters, scaled with the frame size.
        gap = 0.18 * min(width / (columns + 1), height / (rows + 1))
        left = top = bottom = 1.75 * gap
    else:
        gap = 4 * MM
        left, top, bottom = (margin * scale + gap / 2 for margin in (MARGIN, TOP, BOTTOM))
    return Layout((width, height), per_page, columns, left, top, gap,
                  (width - 2 * left - gap * (columns - 1)) / columns,
                  (height - top - bottom - gap * (rows - 1)) / rows)


INK = "#20201e"
MUTED = "#656560"
ACCENT = "#bc3927"
VERMILION = "#bc2b1d"


def register_steidl_fonts():
    """Embed subsets of the manual's fonts, also usable beside a standalone pdf.py."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont, TTFError

    directory = Path(__file__).resolve().parent
    fonts = directory.parent / "manual" / "fonts"
    if not fonts.is_dir():
        fonts = directory / "fonts"
    for family in ("Lexend", "Literata"):
        path = fonts / f"{family}-Regular.ttf"
        try:
            pdfmetrics.registerFont(TTFont(family, io.BytesIO(path.read_bytes())))
        except (OSError, TTFError) as error:
            raise ValueError(f"Cannot load {path} for Steidl. Copy manual/fonts/ beside pdf.py.") from error


def label(pdf, x, y, text, width, size=9, colour=INK, font="Helvetica"):
    text = " ".join(text.split())
    if pdf.stringWidth(text, font, size) > width:
        # Keep long titles and filenames inside their allotted space.
        lo, hi = 0, len(text)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if pdf.stringWidth(text[:mid] + "…", font, size) <= width:
                lo = mid
            else:
                hi = mid - 1
        text = text[:lo] + "…"
    pdf.setFillColor(colour)
    pdf.setFont(font, size)
    pdf.drawString(x, y, text)


def mirror_page(pdf, width):
    """Reflect the whole sheet so frame order and captions read correctly after contact printing."""
    pdf.translate(width, 0)
    pdf.scale(-1, 1)


def draw_steidl_page(pdf, size, title, mode, credit):
    scale = steidl_scale(*size)
    pdf.saveState()
    pdf.scale(scale, scale)
    width, height = (side / scale for side in size)
    right = width - MARGIN
    label(pdf, MARGIN, height - 31, "Phototek", 120, 13, VERMILION, "Lexend")
    label(pdf, MARGIN, height - 58, title, right - MARGIN - 105, 25, INK, "Lexend")
    pdf.setFont("Lexend", 8)
    pdf.drawRightString(right, height - 58, mode)
    pdf.setStrokeColor("#aeaca8")
    pdf.setLineWidth(0.45)
    pdf.line(MARGIN, 15 * MM, right, 15 * MM)
    label(pdf, MARGIN, 9 * MM, credit, right - MARGIN - 62, 9, INK, "Literata")
    pdf.setFont("Lexend", 10)
    pdf.setFillColor(VERMILION)
    pdf.drawRightString(right, 9 * MM, f"Page  {pdf.getPageNumber():02d}")
    pdf.restoreState()


def draw_page(pdf, args, size, credit):
    width, height = size
    if args.mirror:
        mirror_page(pdf, width)
    if args.style == "raw":
        pdf.setFillGray(0)
        # Cover the last pixel when a renderer rounds the page size up.
        pdf.rect(-1, -1, width + 2, height + 2, fill=1, stroke=0)
        return
    mode = "NEGATIVE" if args.negative else "POSITIVE"
    if args.cyanotype:
        mode = "CYANOTYPE"
    if args.style == "steidl":
        draw_steidl_page(pdf, size, args.title, f"{args.format}   /   {mode}", credit)
        return
    right = width - MARGIN
    y = height - 16 * MM
    pdf.setFillColor(ACCENT)
    pdf.circle(MARGIN + 5, y + 6, 5, fill=1, stroke=0)
    label(pdf, MARGIN + 16, y, "Phototek", 100, 19, font="Helvetica-Bold")
    label(pdf, MARGIN + 112, y, args.title, right - MARGIN - 205, 15, MUTED)
    pdf.setFont("Helvetica-Bold", 9)
    pdf.drawRightString(right, y + 1, args.format + "   /   " + mode)
    pdf.setStrokeColor(INK)
    pdf.setLineWidth(0.7)
    pdf.line(MARGIN, height - 21 * MM, right, height - 21 * MM)
    pdf.setStrokeColor("#bbbbb6")
    pdf.line(MARGIN, 15 * MM, right, 15 * MM)
    label(pdf, MARGIN, 10 * MM, credit, right - MARGIN - 70, 8, MUTED)
    pdf.setFont("Helvetica-Bold", 8)
    pdf.drawRightString(right, 10 * MM, f"PAGE   {pdf.getPageNumber():02d}")


def pdf_image(image, *, lossless):
    from reportlab.lib.utils import ImageReader

    if lossless:
        # JPEG compression can change the gray levels chosen for the negative.
        return ImageReader(image)
    # Re-encode just the print-sized pixels, without embedding the original EXIF.
    data = io.BytesIO()
    image.save(data, format="JPEG", quality=93, subsampling=0)
    return ImageReader(data)


def draw_print(pdf, photo, image, number, width, height, show_credit, rotated):
    """Draw one print about the cell centre, including its rotated bounding box."""
    angle = (3, -4, -2.5, 3.5, -3, 2)[(number - 1) % 6] if rotated else 0
    if rotated:
        radians = math.radians(abs(angle))
        c, s = math.cos(radians), math.sin(radians)
        fit = min(width / (width * c + height * s), height / (height * c + width * s))
        width, height = width * fit, height * fit
        pdf.rotate(angle)
    mat = 2 * MM if rotated else 0
    text_size = min(9, max(6, width / 18))
    caption = text_size * (3.6 if show_credit else 2.2)
    iw, ih = image.getSize()
    scale = min((width - 2 * mat) / iw, (height - 2 * mat - caption) / ih)
    w, h = iw * scale, ih * scale
    # A narrow portrait still needs enough space for its label.
    label_width = max(w, min(32 * MM, width - 2 * mat))
    if rotated:
        rect = (-label_width / 2 - mat, -(h + caption) / 2 - mat, label_width + 2 * mat, h + caption + 2 * mat)
        pdf.setStrokeColor("#c5c5c0")
        pdf.setLineWidth(0.5)
        pdf.setFillColor("#ffffff")
        pdf.rect(*rect, fill=1, stroke=1)

    pdf.drawImage(image, -w / 2, (caption - h) / 2, w, h)
    y = (caption - h) / 2 - 1.6 * text_size
    index = f"{number:02d}"
    prefix = pdf.stringWidth(index, "Helvetica-Bold", text_size) + 5
    left = -label_width / 2
    label(pdf, left, y, index, prefix, text_size, ACCENT, "Helvetica-Bold")
    label(pdf, left + prefix, y, photo.filename, label_width - prefix, text_size, INK, "Helvetica-Bold")
    stamp = photo.taken.date().isoformat()
    if pdf.stringWidth(photo.filename + "   " + stamp, "Helvetica-Bold", text_size) + prefix < w:
        pdf.setFillColor(MUTED)
        pdf.setFont("Helvetica", text_size - 0.5)
        pdf.drawRightString(w / 2, y, stamp)
    if show_credit:
        label(pdf, left, y - 1.35 * text_size, photo.credit, label_width, text_size - 0.5, MUTED)


def draw_steidl_print(pdf, photo, image, number, width, height, show_credit):
    """Keep the complete frame, with its date in the outer margin."""
    size = min(13, max(7, min(width, height) / 19))
    detail = max(6, size * 0.75)
    gutter = 1.6 * detail
    iw, ih = image.getSize()
    equipment = list(filter(None, (photo.camera, photo.lens)))
    lines = [" · ".join(equipment)] if equipment else []
    if show_credit and photo.credit:
        lines.append(photo.credit)
    leading = 1.45 * detail
    caption = 2 * size + len(lines) * leading
    # Allow wider captions under narrow portraits, within this cell.
    band = min(width - gutter, max(19 * detail, (height - caption) * iw / ih))
    if len(equipment) == 2 and height >= 14 * detail and pdf.stringWidth(lines[0], "Literata", detail) > band:
        lines[:1] = equipment
        caption += leading
    w = min(width - gutter, (height - caption) * iw / ih)
    h = w * ih / iw
    x, y = (gutter - w) / 2, (caption - h) / 2
    pdf.drawImage(image, x, y, w, h)

    stamp = photo.taken.date().isoformat()
    # A panoramic image can be shallower than the date. Centre the date beside it.
    stamp_size = min(detail, (height - caption) / pdf.stringWidth(stamp, "Lexend", 1))
    length = pdf.stringWidth(stamp, "Lexend", stamp_size)
    pdf.saveState()
    pdf.translate(x - 0.6 * detail, (caption + max(h, length)) / 2)
    pdf.rotate(90)
    pdf.setFont("Lexend", stamp_size)
    pdf.setFillColor(VERMILION)
    pdf.drawRightString(0, 0, stamp)
    pdf.restoreState()

    left = (gutter - band) / 2
    baseline = y - 1.6 * size
    index = f"{number:02d}"
    prefix = pdf.stringWidth(index, "Lexend", detail) + 0.7 * size
    label(pdf, left, baseline, index, prefix, detail, VERMILION, "Lexend")
    label(pdf, left + prefix, baseline, photo.filename, band - prefix, size, INK, "Lexend")
    for line in lines:
        baseline -= leading
        label(pdf, left, baseline, line, band, detail, MUTED, "Literata")


def draw_test_frame(pdf, image, strength, width, height):
    """Keep the entire photograph and its comparison strip at a consistent scale."""
    caption = 7 * MM
    iw, ih = image.getSize()
    scale = min(width / iw, (height - caption) / ih)
    w, h = iw * scale, ih * scale
    y = (caption - h) / 2
    pdf.drawImage(image, -w / 2, y, w, h)

    band = max(w, min(width, 46 * MM))
    size = min(11, max(7, band / 18))
    text = f"Strength {strength:.2f}" if band >= 38 * MM else f"{strength:.2f}"
    pdf.setFillGray(0)
    pdf.setFont("Helvetica-Bold", size)
    y -= 5 * MM
    pdf.drawString(-band / 2, y, text)

    # Apply the same curve to eleven evenly spaced tones from black to white.
    table = cyanotype_curve(strength)
    left = -band / 2 + pdf.stringWidth(text, "Helvetica-Bold", size) + 3 * MM
    step = (band / 2 - left) / 11
    for i in range(11):
        pdf.setFillGray(table[round(255 * i / 10)] / 255)
        pdf.rect(left + i * step, y, step, size * 0.8, fill=1, stroke=0)
    pdf.setStrokeGray(0.65)
    pdf.setLineWidth(0.4)
    pdf.rect(left, y, step * 11, size * 0.8)


def print_images(args, photos, sheet):
    """Yield the photo, print pixels and optional test strength for each frame."""
    for photo in photos:
        image = load_image(photo, sheet.width, sheet.height, args.negative,
                           crop=args.style == "raw" and not args.no_crop)
        if image is None:
            print(f"Skipping {photo.filename}: cannot decode JPEG", file=sys.stderr)
            continue
        if args.cyanotype_test:
            # Start each curve from the same pixels, even across page breaks.
            gray = image.convert("L")
            for strength in args.test_strengths:
                yield photo, gray.point(cyanotype_curve(strength)), strength
            return
        if args.cyanotype:
            image, strength = cyanotype_negative(image, args.cyanotype_strength)
            if args.cyanotype_strength is None:
                print(f"{photo.filename}: cyanotype strength {strength:.2f}", file=sys.stderr)
        yield photo, image, None


def render(args, photos, destination):
    from reportlab.pdfgen.canvas import Canvas

    sheet = layout(args, len(args.test_strengths) if args.cyanotype_test else len(photos))
    if args.style == "steidl":
        register_steidl_fonts()
    pdf = Canvas(str(destination), pagesize=sheet.size, pageCompression=1,
                 initialFontName="Lexend" if args.style == "steidl" else None)
    pdf.setTitle(args.title)
    pdf.setCreator("Phototek")
    common = args.cyanotype_test or len({photo.credit for photo in photos}) == 1
    count = 0
    for photo, image, test_strength in print_images(args, photos, sheet):
        image = pdf_image(image, lossless=args.cyanotype)
        slot = count % sheet.per_page
        if slot == 0:
            if count:
                pdf.showPage()
            elif common:
                pdf.setAuthor(photo.credit)
            footer = photo.credit if common else ""
            if args.cyanotype_test:
                footer = " · ".join(filter(None, (photo.filename, photo.taken.date().isoformat(), footer)))
            draw_page(pdf, args, sheet.size, footer)
        pdf.saveState()
        pdf.translate(*sheet.centre(slot))
        if test_strength is not None:
            draw_test_frame(pdf, image, test_strength, sheet.width, sheet.height)
        elif args.style == "raw":
            pdf.drawImage(image, -sheet.width / 2, -sheet.height / 2, sheet.width, sheet.height,
                          preserveAspectRatio=args.no_crop)
        elif args.style == "steidl":
            draw_steidl_print(pdf, photo, image, count + 1, sheet.width, sheet.height, not common)
        else:
            draw_print(pdf, photo, image, count + 1, sheet.width, sheet.height, not common, args.style == "rotated")
        pdf.restoreState()
        count += 1
    if not count:
        raise ValueError("no readable JPEGs matched")
    pdf.save()
    return (1 if args.cyanotype_test else count), math.ceil(count / sheet.per_page)


def write_sheet(args, photos):
    target = args.output
    if target.suffix.lower() != ".pdf":
        raise ValueError("output must be a .pdf file")
    if target.is_symlink() or target.resolve().is_relative_to(args.archive.resolve()):
        raise ValueError("choose a PDF outside the archive, not a symbolic link")
    # Only replace an existing proof once every page has been written successfully.
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        path = Path(temp) / "sheet.pdf"
        counts = render(args, photos, path)
        path.replace(target)
    return counts


def main():
    try:
        # Keep accepting an archive named "profiles" for ordinary PDF exports.
        argv = sys.argv[1:]
        if argv[:1] == ["profiles"] and (len(argv) == 1 or argv[1] in ("list", "save", "-h", "--help")):
            return manage_profiles(argv[1:])
        args = parse_args(argv)
        photos = select_photos(args)
        if args.list:
            for photo in photos:
                print(f"{photo.taken.isoformat()}\t{photo.filename}\t{photo.camera}\t{photo.lens}")
            return 0
        count, pages = write_sheet(args, photos)
        comparison = f"{len(args.test_strengths)} strengths, " if args.cyanotype_test else ""
        print(f"{args.output} — {count} photo{'s' if count != 1 else ''}, {comparison}"
              f"{pages} page{'s' if pages != 1 else ''} ({args.format})")
        return 0
    except ImportError:
        print("pdf: install the renderer with python3 -m pip install Pillow reportlab", file=sys.stderr)
        return 1
    except (ValueError, OSError, RuntimeError) as error:
        print(f"pdf: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
