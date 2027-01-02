#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Archive DNG and JPEG photographs and generate an offline contact sheet."""

import argparse
import hashlib
import itertools
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
from collections import defaultdict
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from html import escape
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote

PAGE_SIZE = 120
FILE_TYPES = {".dng": "DNG", ".jpg": "JPEG", ".jpeg": "JPEG"}
THEME_DIR = Path(__file__).with_name("themes")
DARK_MEDIA = {"light": "not all", "dark": "all", "system": "(prefers-color-scheme: dark)"}
LEGACY_THEMES = ("dark", "system")


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@contextmanager
def atomic_file(path):
    """Publish a complete generated file, even when replacing an older sheet."""
    temp = NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with temp:
            yield temp
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def exiftool(path, *options, data=None):
    result = subprocess.run(["exiftool", *options, str(path)], input=data, capture_output=True)
    if result.returncode:
        raise ValueError(result.stderr.decode(errors="replace").strip() or "ExifTool failed")
    return result.stdout


def read_tags(path):
    # Include maker notes, unknown tags and duplicate tags in distinct groups.
    raw = exiftool(path, "-j", "-G1:4", "-a", "-u", "--System:all", "-Orientation#", "-all")
    tags = json.loads(raw)[0]
    tags.pop("SourceFile", None)  # Don't persist the card's mount path.
    expected = FILE_TYPES[path.suffix.lower()]
    if tags.get("File:FileType") != expected or "ExifTool:Error" in tags:
        raise ValueError(tags.get("ExifTool:Error", f"not a {expected} file"))
    if expected == "JPEG" and not (tags.get("File:ImageWidth") and tags.get("File:ImageHeight")):
        raise ValueError("missing JPEG image dimensions")
    return tags


def tag_values(tags, keys):
    """Keep ExifTool's CopyN groups in the JSON but ignore them for lookups."""
    for wanted in keys:
        for key, value in tags.items():
            if re.sub(r":Copy\d+:", ":", key) == wanted:
                yield key, value


def capture_time(tags, source):
    keys = ("ExifIFD:DateTimeOriginal", "IFD0:DateTimeOriginal",
            "ExifIFD:CreateDate", "XMP-xmp:CreateDate")
    for key, value in tag_values(tags, keys):
        try:
            return datetime.strptime(str(value)[:19], "%Y:%m:%d %H:%M:%S"), key
        except ValueError:
            continue
    return datetime.fromtimestamp(source.stat().st_mtime), "mtime"


def first_tag(tags, *keys):
    """Skip blank camera fields and handle XMP lists of creators."""
    for _, value in tag_values(tags, keys):
        if isinstance(value, list):
            value = ", ".join(map(str, value))
        if str(value).strip():
            return str(value).strip()
    return ""


def embedded_credits(tags):
    return {
        "author": first_tag(tags, "IFD0:Artist", "XMP-dc:Creator", "IPTC:By-line"),
        "license": first_tag(tags, "XMP-cc:License", "XMP-xmpRights:UsageTerms"),
    }


def credit_options(author, license_text):
    options = []
    if author:
        options.extend([f"-EXIF:Artist={author}", f"-XMP-dc:Creator={author}"])
    if license_text:
        options.append(f"-XMP-xmpRights:UsageTerms={license_text}")
        if license_text.startswith(("https://", "http://")):
            options.append(f"-XMP-cc:License={license_text}")
    return options


def extract_preview(source, photo, target):
    if photo["tags"].get("File:FileType") == "JPEG":
        # Browsers can display the original. Only make a copy for new credits.
        embedded = embedded_credits(photo["tags"])
        options = credit_options(
            photo["author"] if not embedded["author"] else "",
            photo["license"] if not embedded["license"] else "",
        )
        if options:
            with atomic_file(target) as stream:
                stream.write(exiftool(source, *options, "-o", "-"))
        return

    for tag in ("JpgFromRaw", "PreviewImage", "ThumbnailImage"):
        if any(key.endswith(":" + tag) for key in photo["tags"]):
            data = exiftool(source, "-b", "-" + tag)
            if data.startswith(b"\xff\xd8\xff"):
                options = credit_options(photo["author"], photo["license"])
                if options:
                    data = exiftool("-", *options, "-o", "-", data=data)
                with atomic_file(target) as stream:
                    stream.write(data)
                return
    print(f"{source}: no embedded JPEG", file=sys.stderr)


def copy_original(source, dest, digest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        if sha256(dest) != digest:
            raise ValueError(f"refusing to overwrite different bytes at {dest}")
        return
    with source.open("rb") as src:
        out = dest.open("xb")
        try:
            with out:
                shutil.copyfileobj(src, out)
            if sha256(dest) != digest:
                raise ValueError(f"copy verification failed for {dest}")
        except BaseException:
            dest.unlink(missing_ok=True)
            raise


def read_sidecar(path):
    photo = json.loads(path.read_bytes())
    if (not re.fullmatch(r"[a-f0-9]{64}", path.stem)
            or photo["sha256"] != path.stem
            or not isinstance(photo["custom"], dict)):
        raise ValueError(f"invalid metadata in {path}")
    return photo


def import_photo(source, root, custom, author, license_text):
    digest = sha256(source)
    sidecar = root / "metadata" / f"{digest}.json"
    preview = root / "previews" / f"{digest}.jpg"
    if sidecar.exists():
        photo = read_sidecar(sidecar)
        updated = False
    else:
        updated = True
        tags = read_tags(source)
        taken, date_source = capture_time(tags, source)
        photo = {
            "sha256": digest,
            "filename": source.name,
            "taken_at": taken.isoformat(timespec="seconds"),
            "date_source": date_source,
            "original": f"{taken:%Y/%m/%d}/{digest[:16]}_{source.name}",
            **embedded_credits(tags),
            "custom": custom,
            "tags": tags,
        }

    dest = root / photo["original"]
    if not dest.resolve().is_relative_to(root):
        raise ValueError(f"invalid original path in {sidecar}")
    copy_original(source, dest, digest)
    for key, fallback in (("author", author), ("license", license_text)):
        if not photo[key] and fallback:
            photo[key] = fallback
            updated = True
    if updated or not preview.exists():
        extract_preview(dest, photo, preview)
    if updated:
        with atomic_file(sidecar) as stream:
            stream.write(json.dumps(photo, ensure_ascii=False, indent=2).encode())
    return photo


def cache_photo(db, photo):
    db.execute(
        "INSERT OR REPLACE INTO photos VALUES (?, ?, ?, ?)",
        (photo["sha256"], photo["taken_at"], photo["original"], json.dumps(photo)),
    )


def sheet_entry(photo, root):
    """Keep enough information to view a match without loading its month."""
    tags = photo["tags"]
    jpeg = tags.get("File:FileType") == "JPEG"
    preview = f"previews/{photo['sha256']}.jpg"
    if not (root / preview).is_file():
        preview = quote(photo["original"]) if jpeg else ""
    # Standalone JPEGs retain EXIF orientation, which the browser applies.
    orientation = 1 if jpeg else tags.get("IFD0:Orientation", 1)
    return {
        "filename": photo["filename"],
        "preview": preview,
        "rotation": {3: 180, 6: 90, 8: -90}.get(orientation, 0),
        "date": photo["taken_at"][:10],
        "camera": first_tag(tags, "IFD0:Model", "IFD0:Make") or "Unknown camera",
        "lens": first_tag(tags, "ExifIFD:LensModel", "Composite:LensID", "ExifIFD:LensInfo"),
    }


def card(photo, entry):
    digest = photo["sha256"]
    name = escape(photo["filename"])
    preview = entry["preview"]
    image = "No embedded preview"
    tags = photo["tags"]
    if preview:
        rotation = entry["rotation"]
        layout = "portrait" if abs(rotation) == 90 else "landscape"
        image = (
            f'<a href="{preview}" aria-haspopup="dialog"><img loading="lazy" alt="Preview of {name}" '
            f'class="{layout}" style="transform:rotate({rotation}deg)" src="{preview}"></a>'
        )

    camera = escape(entry["camera"])
    lens = escape(entry["lens"])
    aperture = first_tag(tags, "ExifIFD:FNumber", "ExifIFD:ApertureValue")
    settings = " · ".join(
        escape(fmt.format(value))
        for value, fmt in [
            (first_tag(tags, "ExifIFD:FocalLength"), "{}"),
            (aperture, "ƒ/{}"),
            (first_tag(tags, "ExifIFD:ExposureTime"), "{} s"),
            (first_tag(tags, "ExifIFD:ISO"), "ISO {}"),
        ]
        if value
    )
    credit = " · ".join(escape(value) for value in (photo["author"], photo["license"]) if value)
    fields = "".join(
        f"<div><b>{escape(key)}</b> {escape(str(value))}</div>"
        for key, value in photo["custom"].items()
    )
    taken = escape(photo["taken_at"].replace("T", "  "))

    return f"""
    <article>
      <div class="frame">{image}</div>
      <time>{taken}</time>
      <h2>{name}</h2>
      <div>{camera}</div>
      <div>{lens}</div>
      <div class="settings">{settings}</div>
      <div class="custom">{credit}{fields}</div>
      <footer>
        <a download href="{quote(photo['original'])}">Original ↓</a>
        <a href="metadata/{digest}.json">JSON</a>
        <button type="button" class="metadata">Metadata</button>
      </footer>
      <script type="application/json">{script_json(photo)}</script>
    </article>"""


def script_json(value):
    """Keep metadata, including literal </script> tags, inside JSON strings."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")


def sheet_pages(db, split):
    rows = db.execute("SELECT taken_at, data FROM photos ORDER BY taken_at DESC, sha256")
    for month, group in itertools.groupby(rows, lambda row: row[0][:7] if split else ""):
        if split and not re.fullmatch(r"[0-9]{4}-[0-9]{2}", month):
            raise ValueError(f"invalid archive month: {month!r}")
        number = 1
        while batch := list(itertools.islice(group, PAGE_SIZE)):
            yield month, number, [json.loads(data) for _, data in batch]
            number += 1


def original_size(root, relative_path):
    """Measure an archived original without reading its contents."""
    try:
        path = (root / relative_path).resolve(strict=True)
        if path.is_relative_to(root):
            info = path.stat()
            if stat.S_ISREG(info.st_mode):
                return info.st_size
    except (OSError, RuntimeError):
        pass  # Missing or inaccessible originals should not prevent a rebuild.
    return None


def format_size(size):
    if size < 1024:
        return f"{size} B"
    for unit in ("KiB", "MiB", "GiB", "TiB", "PiB", "EiB"):
        size /= 1024
        if size < 1024 or unit == "EiB":
            return f"{size:.1f} {unit}"


@dataclass
class Totals:
    photos: int = 0
    size: int = 0
    unavailable: int = 0

    def add(self, size):
        self.photos += 1
        if size is None:
            self.unavailable += 1
        else:
            self.size += size

    def display(self):
        return {
            "photos": f"{self.photos:,}",
            "size": format_size(self.size),
            "size_note": f"{self.unavailable:,} unavailable" if self.unavailable else "",
        }


def breakdown_rows(kind, groups):
    if kind in ("camera", "lens"):
        labels = sorted(groups, key=lambda label: (-groups[label].photos, label.casefold()))
    else:
        labels = sorted(groups, reverse=True)
    return [{"label": label, **groups[label].display()} for label in labels]


def theme_names():
    extra = sorted(path.stem for path in THEME_DIR.glob("*.css")
                   if path.is_file() and path.stem != "classic" and path.stem not in LEGACY_THEMES
                   and re.fullmatch(r"[a-z][a-z0-9_-]*", path.stem))
    return ["classic", *extra]


def theme_markup(default, mode=None):
    """Embed the theme and mode choices, including defaults for non-scripted pages."""
    names = theme_names()
    if default in LEGACY_THEMES:
        default, mode = "classic", mode or default
    if default not in names:
        raise ValueError(f"unknown theme {default!r}, choose from {', '.join(names)}")
    if mode is None:
        mode = "light" if default == "classic" else "system"
    if mode not in DARK_MEDIA:
        raise ValueError(f"unknown mode {mode!r}, choose from {', '.join(DARK_MEDIA)}")

    # Apply layouts first, then the shared dark palette and any theme overrides.
    styles = []
    for suffix in ("", ".dark"):
        for name in names:
            path = THEME_DIR / f"{name}{suffix}.css"
            if suffix and name != "classic" and not path.is_file():
                continue
            attrs = "" if name == "classic" else f' data-theme="{name}"'
            media = DARK_MEDIA[mode] if suffix else "all"
            if suffix:
                attrs += " data-dark"
            if name not in ("classic", default):
                media = "not all"
            # Keep literal closing style tags inside CSS strings.
            css = path.read_text(encoding="utf-8").replace("</", r"<\/")
            styles.append(f'<style{attrs} media="{media}">\n{css}</style>')

    def option(name, selected, attrs=""):
        label = name.replace("-", " ").replace("_", " ").title()
        return f'<option value="{name}"{attrs}{" selected" if name == selected else ""}>{label}</option>'

    themes = "".join(option(name, default) for name in names)
    modes = "".join(option(name, mode, f' data-media="{media}"') for name, media in DARK_MEDIA.items())
    return "\n".join(styles), themes, modes


def render_sheet(root, db, theme="classic", mode=None):
    template = Path(__file__).with_name("contact_sheet.html").read_text(encoding="utf-8")
    template = template.replace("{{generated_date}}", date.today().isoformat())
    before, after = template.split("<!-- cards -->")
    count = db.execute("SELECT COUNT(*) FROM photos").fetchone()[0]
    styles, options, modes = theme_markup(theme, mode)
    before = before.replace("{{count}}", str(count)).replace("{{theme_options}}", options)
    before = before.replace("{{mode_options}}", modes).replace("{{styles}}", styles)
    split = count > PAGE_SIZE
    folder = root / "metadata" / "sheets"
    pages = []
    archive_totals = Totals()
    groups = {kind: defaultdict(Totals) for kind in ("camera", "lens", "year", "month")}
    with atomic_file(root / "index.html") as stream:
        stream.write(before.encode())
        for month, number, photos in sheet_pages(db, split):
            entries = [sheet_entry(photo, root) for photo in photos]
            for photo, entry in zip(photos, entries):
                size = original_size(root, photo["original"])
                archive_totals.add(size)
                groups["camera"][entry["camera"]].add(size)
                groups["lens"][entry["lens"] or "Unknown lens"].add(size)
                groups["year"][entry["date"][:4]].add(size)
                groups["month"][entry["date"][:7]].add(size)
            cards = "".join(card(photo, entry) for photo, entry in zip(photos, entries))
            key = f"{month}-{number}"
            if not pages:
                stream.write(cards.encode())
            else:
                # Classic scripts also load when index.html is opened via file://.
                folder.mkdir(exist_ok=True)
                with atomic_file(folder / f"{key}.js") as chunk:
                    chunk.write(f"document.currentScript.cards = {script_json(cards)};".encode())
            pages.append({"key": key, "month": month, "entries": entries})
        totals = {
            **archive_totals.display(),
            "bytes": f"{archive_totals.size:,}",
            "cameras": f'{len(groups["camera"].keys() - {"Unknown camera"}):,}',
            "lenses": f'{len(groups["lens"].keys() - {"Unknown lens"}):,}',
        }
        for key, value in totals.items():
            after = after.replace("{{" + key + "}}", value)
        breakdowns = {kind: breakdown_rows(kind, values) for kind, values in groups.items()}
        data = script_json({"pages": pages, "breakdowns": breakdowns})
        stream.write(after.replace("{{archive}}", data).encode())


def archive(source, root, custom, author="", license_text="", theme="classic", mode=None):
    root = root.resolve()
    if source is not None:
        source = source.resolve()
        if not source.is_dir() or root.is_relative_to(source) or source.is_relative_to(root):
            raise ValueError("use an existing input directory and a separate output directory")
        if not shutil.which("exiftool"):
            raise ValueError("install ExifTool and put exiftool on PATH")
    index = root / "index.html"
    if index.exists():
        with index.open("rb") as stream:
            if b"<!-- Generated by Phototek -->" not in stream.read(128):
                raise ValueError(f"refusing to overwrite unrelated {index}")
    metadata = root / "metadata"
    if source is None and not metadata.is_dir():
        raise ValueError("no metadata directory to rebuild from")
    metadata.mkdir(parents=True, exist_ok=True)
    (root / "previews").mkdir(exist_ok=True)
    cache = metadata / "cache.sqlite3"
    failures = 0
    with closing(sqlite3.connect(cache)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS photos (
            sha256 TEXT PRIMARY KEY, taken_at TEXT, original TEXT, data TEXT
        )""")
        if source is None or not db.execute("SELECT 1 FROM photos LIMIT 1").fetchone():
            db.execute("DELETE FROM photos")
            for sidecar in metadata.glob("*.json"):
                cache_photo(db, read_sidecar(sidecar))
        if source is not None:
            for path in source.rglob("*"):
                if path.suffix.lower() not in FILE_TYPES or path.is_symlink() or not path.is_file():
                    continue
                try:
                    photo = import_photo(path, root, custom, author, license_text)
                except (OSError, ValueError, KeyError) as error:
                    print(f"{path}: {error}", file=sys.stderr)
                    failures += 1
                    continue
                cache_photo(db, photo)
                print(f"{path} -> {photo['original']}")
        render_sheet(root, db, theme, mode)
    return int(bool(failures))


def field(text):
    key, sep, value = text.partition("=")
    if not sep or not key.strip():
        raise argparse.ArgumentTypeError("expected KEY=VALUE")
    return key.strip(), value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("input", type=Path, nargs="?", help="camera card or input directory")
    source.add_argument("--rebuild", action="store_true", help="refresh cache and sheet from JSON")
    parser.add_argument("output", type=Path, help="dedicated photo archive directory")
    themes = theme_names()
    parser.add_argument("--theme", choices=[*themes, *LEGACY_THEMES], default="classic",
                        metavar="{" + ",".join(themes) + "}",
                        help="default contact sheet theme (default: classic)")
    parser.add_argument("--mode", choices=DARK_MEDIA,
                        help="colour mode (default: light for classic, system for other themes)")
    parser.add_argument("--author", default="", help="photographer if missing from metadata")
    parser.add_argument("--license", default="", help="license if missing from metadata")
    parser.add_argument("--meta", type=field, action="append", default=[], metavar="KEY=VALUE",
                        help="custom field for new photos (repeatable)")
    args = parser.parse_args()
    if args.rebuild and (args.meta or args.author or args.license):
        parser.error("metadata options require an input directory")
    try:
        return archive(args.input, args.output, dict(args.meta), args.author, args.license,
                       theme=args.theme, mode=args.mode)
    except (OSError, ValueError, KeyError, sqlite3.Error) as error:
        parser.exit(1, f"phototek: {error}\n")


if __name__ == "__main__":
    sys.exit(main())
