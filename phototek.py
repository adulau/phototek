#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Archive DNG and JPEG photographs and generate an offline contact sheet."""

import argparse
import base64
import hashlib
import io
import itertools
import json
import math
import os
import re
import shutil
import sqlite3
import stat
import struct
import subprocess
import sys
from collections import defaultdict
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from html import escape
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic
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
def atomic_file(path, *, publish=os.replace):
    """Stage writes beside their target so only complete files are published."""
    temp = NamedTemporaryFile(dir=path.parent, prefix=".phototek-", suffix=".part", delete=False)
    try:
        with temp:
            yield temp
        publish(temp.name, path)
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
            # Allow ExifTool to omit malformed MakerNotes (e.g. Leica UnknownBlock)
            # only when writing the credited copy. Read the original strictly.
            with atomic_file(target) as stream:
                stream.write(exiftool(source, "-m", *options, "-o", "-"))
        return

    # On a Typ 246 the unqualified PreviewImage is just the 160 x 120 thumbnail.
    for tag in ("JpgFromRaw", "Leica:PreviewImage", "PreviewImage", "ThumbnailImage"):
        available = (first_tag(photo["tags"], tag) if ":" in tag else
                     any(key.endswith(":" + tag) for key in photo["tags"]))
        if available:
            data = exiftool(source, "-b", "-" + tag)
            if data.startswith(b"\xff\xd8\xff"):
                options = credit_options(photo["author"], photo["license"])
                if options:
                    data = exiftool("-", *options, "-o", "-", data=data)
                with atomic_file(target) as stream:
                    stream.write(data)
                return


def publish_original(staged, dest):
    """Make a verified copy visible without replacing a competing destination."""
    try:
        os.link(staged, dest)
    except FileExistsError:
        raise
    except OSError:
        # On volumes without hard links (e.g. FAT), reserve the name exclusively.
        reservation = dest.open("xb")
        try:
            reservation.close()
            os.replace(staged, dest)
        except BaseException:
            # Ctrl-C can also arrive just after the rename has succeeded.
            if os.path.exists(staged):
                dest.unlink(missing_ok=True)
            raise


def copy_original(source, dest, digest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        if sha256(dest) != digest:
            raise ValueError(f"refusing to overwrite different bytes at {dest}")
        return
    # A hard stop during copying must not leave a partial file at the final name.
    with atomic_file(dest, publish=publish_original) as out, source.open("rb") as src:
        shutil.copyfileobj(src, out)
        out.flush()
        if sha256(Path(out.name)) != digest:
            raise ValueError(f"copy verification failed for {dest}")


def read_sidecar(path):
    photo = json.loads(path.read_bytes())
    if (not re.fullmatch(r"[a-f0-9]{64}", path.stem)
            or photo["sha256"] != path.stem
            or not isinstance(photo["custom"], dict)):
        raise ValueError(f"invalid metadata in {path}")
    return photo


def write_sidecar(path, photo):
    with atomic_file(path) as stream:
        stream.write(json.dumps(photo, ensure_ascii=False, indent=2).encode())


def original_path(root, original):
    dest = root / original
    if not dest.resolve().is_relative_to(root):
        raise ValueError(f"invalid original path: {original}")
    return dest


def import_photo(source, root, custom, author, license_text, force=False):
    digest = sha256(source)
    sidecar = root / "metadata" / f"{digest}.json"
    preview = root / "previews" / f"{digest}.jpg"
    if sidecar.exists():
        photo = read_sidecar(sidecar)
        updated = force
        if force:
            photo["tags"] = read_tags(source)
    else:
        updated = True
        tags = read_tags(source)
        taken, date_source = capture_time(tags, source)
        prefix = f"{digest[:16]}_"
        filename = source.name
        # Older imports may have added the same checksum more than once.
        while filename.lower().startswith(prefix):
            filename = filename[len(prefix):]
        photo = {
            "sha256": digest,
            "filename": filename,
            "taken_at": taken.isoformat(timespec="seconds"),
            "date_source": date_source,
            "original": f"{taken:%Y/%m/%d}/{prefix}{filename}",
            **embedded_credits(tags),
            "custom": custom,
            "tags": tags,
        }

    dest = original_path(root, photo["original"])
    copy_original(source, dest, digest)
    for key, fallback in (("author", author), ("license", license_text)):
        if not photo[key] and fallback:
            photo[key] = fallback
            # A previously rendered JPEG would still carry the old credits.
            photo.pop("jpeg_cache", None)
            updated = True
    if updated or not preview.exists():
        extract_preview(dest, photo, preview)
    if updated:
        write_sidecar(sidecar, photo)
    return photo


def cache_photo(db, photo):
    db.execute(
        "INSERT OR REPLACE INTO photos VALUES (?, ?, ?, ?)",
        (photo["sha256"], photo["taken_at"], photo["original"], json.dumps(photo)),
    )


def file_stamp(info):
    # Store as text so even unsigned 64-bit inode numbers fit in SQLite.
    return f"{info.st_dev}:{info.st_ino}:{info.st_size}:{info.st_mtime_ns}:{info.st_ctime_ns}"


def output_stamp(root, digest, original):
    dest = original_path(root, original)
    sidecar = root / "metadata" / f"{digest}.json"
    preview = root / "previews" / f"{digest}.jpg"
    # Plain JPEGs and DNGs without embedded images legitimately have no preview.
    try:
        preview_stamp = file_stamp(preview.stat())
    except FileNotFoundError:
        preview_stamp = ""
    return (file_stamp(dest.stat()), file_stamp(sidecar.stat()), preview_stamp)


def imported_digest(db, root, key, stamp, author, license_text):
    row = db.execute("""
        SELECT sha256, original, original_stamp, sidecar_stamp, preview_stamp
        FROM imports JOIN photos USING (sha256)
        WHERE source_key = ? AND source_stamp = ?
          AND (has_author OR ?) AND (has_license OR ?)
    """, (key, stamp, not author, not license_text)).fetchone()
    if not row:
        return None
    digest, original, *saved = row
    try:
        if output_stamp(root, digest, original) == tuple(saved):
            return digest
    except FileNotFoundError:
        pass
    return None


@dataclass
class ImportProgress:
    enabled: bool
    processed: int = 0
    skipped: int = 0
    failures: int = 0
    total: int = 0
    started: float | None = None
    next_update: float = 0
    width: int = 0

    @property
    def done(self):
        return self.processed + self.skipped + self.failures

    def bar(self, elapsed, columns):
        remaining = self.total - self.done
        percent = 100 * self.done // self.total if self.total else 100
        eta = "--:--:--"
        if self.processed or not remaining:
            seconds = math.ceil(elapsed * remaining / self.processed) if remaining else 0
            hours, seconds = divmod(seconds, 3600)
            minutes, seconds = divmod(seconds, 60)
            eta = f"{hours:02}:{minutes:02}:{seconds:02}"

        errors = f" {self.failures} failed" if self.failures else ""
        counts = f"{self.processed} processed {self.skipped} skipped {remaining} remaining"
        status = f"{percent:3}% {counts}{errors} ETA {eta}"
        if len(status) + 10 > columns:
            status = f"{percent}% {self.processed} done {self.skipped} skip {remaining} left{errors} ETA {eta}"
        if len(status) + 7 > columns:
            status = f"{percent}% P{self.processed} S{self.skipped} R{remaining} F{self.failures} ETA {eta}"
        width = min(24, columns - len(status) - 4)
        if width < 3:
            return status
        filled = width * self.done // self.total if self.total else width
        return f"[{'#' * filled}{'-' * (width - filled)}] {status}"

    def update(self, *, refresh=False):
        if not self.enabled:
            return
        now = monotonic()
        if not refresh and now < self.next_update:
            return
        live = sys.stderr.isatty()
        columns = shutil.get_terminal_size().columns if live else 120
        self.next_update = now + (0.1 if live else 2)
        if self.started is None:
            line = f"Scanning... {self.total} found, {self.skipped} skipped"
        else:
            line = self.bar(now - self.started, columns)
        if live and max(len(line), self.width) < columns:
            print("\r" + line.ljust(self.width), end="", file=sys.stderr, flush=True)
            self.width = len(line)
        else:
            self.newline()
            print(line, file=sys.stderr, flush=True)

    def newline(self):
        if self.width:
            print(file=sys.stderr)
            self.width = 0


def import_error(db, progress, key, path, error):
    with db:
        db.execute("DELETE FROM imports WHERE source_key = ?", (key,))
    progress.failures += 1
    progress.newline()
    print(f"{path}: {error}", file=sys.stderr)


def pending_imports(db, source, root, author, license_text, force, progress, dngs):
    for path in source.rglob("*"):
        if path.suffix.lower() not in FILE_TYPES:
            continue
        progress.update()
        # The archive may be shared. Keep the card's mount path out of SQLite.
        key = hashlib.sha256(os.fsencode(path)).digest()
        progress.total += 1
        try:
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode):
                progress.total -= 1
                continue
            stamp = file_stamp(info)
            digest = None if force else imported_digest(db, root, key, stamp, author, license_text)
            if digest:
                if path.suffix.lower() == ".dng":
                    dngs.add(digest)
                progress.skipped += 1
                continue
        except (OSError, ValueError, KeyError) as error:
            import_error(db, progress, key, path, error)
            continue
        yield path, key, stamp


def import_directory(db, source, root, custom, author, license_text, force, progress):
    dngs = set()
    files = pending_imports(db, source, root, author, license_text, force, progress, dngs)
    if progress.enabled:
        # Count only pending work towards the ETA. Keep streaming when the bar is off.
        progress.update()
        files = list(files)
        progress.started = monotonic()
        progress.update(refresh=True)
    for path, key, stamp in files:
        try:
            if progress.enabled and file_stamp(path.lstat()) != stamp:
                raise ValueError("source changed after scan, retry this file")
            photo = import_photo(path, root, custom, author, license_text, force)
            if file_stamp(path.lstat()) != stamp:
                raise ValueError("source changed during import, retry this file")
            outputs = output_stamp(root, photo["sha256"], photo["original"])
        except (OSError, ValueError, KeyError) as error:
            import_error(db, progress, key, path, error)
            progress.update(refresh=True)
            continue

        # Commit each verified photo and its checkpoint together, before the next file.
        with db:
            cache_photo(db, photo)
            db.execute("""
                INSERT OR REPLACE INTO imports
                (source_key, source_stamp, sha256, original_stamp, sidecar_stamp, preview_stamp,
                 has_author, has_license) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (key, stamp, photo["sha256"], *outputs, bool(photo["author"]), bool(photo["license"])))
        progress.processed += 1
        if photo["tags"].get("File:FileType") == "DNG":
            dngs.add(photo["sha256"])
        if not outputs[2] and photo["tags"].get("File:FileType") != "JPEG":
            progress.newline()
            print(f"{path}: no embedded JPEG", file=sys.stderr)
        if not (progress.enabled and sys.stderr.isatty() and sys.stdout.isatty()):
            print(f"{path} -> {photo['original']}")
        progress.update(refresh=progress.processed == 1 or progress.done == progress.total)
    return dngs


@dataclass(frozen=True)
class JpegCache:
    max_size: int = 3840
    quality: int = 92
    camera: str = ""


def camera_models(tags):
    keys = ("IFD0:Model", "IFD0:UniqueCameraModel", "XMP-tiff:Model")
    return " ".join(str(tags.get(key, "")) for key in keys).casefold().strip()


def is_typ_246(tags):
    models = camera_models(tags)
    if not re.search(r"(?<!\d)246(?!\d)", models):
        return False
    return ("leica" in str(tags.get("IFD0:Make", "")).casefold()
            or "leica" in models or "monochrom" in models)


def cached_jpeg(root, photo):
    """Only serve complete files at the expected archive-relative path."""
    cache = photo.get("jpeg_cache")
    if not isinstance(cache, dict):
        return None
    relative = f"jpeg-cache/{photo['sha256']}.jpg"
    path = root / relative
    if cache.get("path") != relative or path.parent.is_symlink():
        return None
    try:
        info = path.lstat()
    except OSError:
        return None
    if stat.S_ISREG(info.st_mode) and info.st_size and info.st_size == cache.get("bytes"):
        return relative
    return None


def render_jpeg(source, photo, settings):
    """Develop the full raw image, including camera orientation, before resizing."""
    import rawpy
    from PIL import Image

    try:
        with rawpy.imread(str(source)) as raw:
            pixels = raw.postprocess(use_camera_wb=True, auto_bright_thr=0.005)
    except rawpy.LibRawError as error:
        raise ValueError(f"cannot decode DNG: {error}") from error

    # LibRaw returns H x W x 1 for Leica Monochrom sensors and H x W x 3 for RGB.
    if pixels.ndim == 3 and pixels.shape[2] == 1:
        pixels = pixels[:, :, 0]
    with Image.fromarray(pixels) as image:
        if settings.max_size:
            image.thumbnail((settings.max_size, settings.max_size), Image.Resampling.LANCZOS)
        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=settings.quality, subsampling=0)
        data = buffer.getvalue()
        width, height = image.size
    options = credit_options(photo["author"], photo["license"])
    if options:
        data = exiftool("-", *options, "-o", "-", data=data)
    return data, width, height


def cache_dng(db, root, sidecar, settings):
    old_stamp = file_stamp(sidecar.stat())
    photo = read_sidecar(sidecar)
    digest = photo["sha256"]
    source = original_path(root, photo["original"])
    if not source.is_file() or source.suffix.lower() != ".dng":
        raise ValueError(f"missing archived DNG: {source}")
    if sha256(source) != digest:
        raise ValueError(f"archived original failed SHA-256 verification: {source}")
    data, width, height = render_jpeg(source, photo, settings)
    if not data.startswith(b"\xff\xd8\xff") or not data.endswith(b"\xff\xd9"):
        raise ValueError("incomplete rendered JPEG")
    relative = f"jpeg-cache/{digest}.jpg"
    record = {
        "path": relative, "width": width, "height": height, "bytes": len(data),
        "max_size": settings.max_size, "quality": settings.quality,
    }
    if file_stamp(sidecar.stat()) != old_stamp:
        raise ValueError("metadata changed while rendering, retry this photo")
    with atomic_file(root / relative) as stream:
        stream.write(data)
    if photo.get("jpeg_cache") != record:
        photo["jpeg_cache"] = record
        write_sidecar(sidecar, photo)
        with db:
            cache_photo(db, photo)
            # A cache-only change must not force a full card import next time.
            db.execute("UPDATE imports SET sidecar_stamp = ? WHERE sha256 = ? AND sidecar_stamp = ?",
                       (file_stamp(sidecar.stat()), digest, old_stamp))


def build_jpeg_cache(db, root, settings, force, progress, imported=None):
    folder = root / "jpeg-cache"
    pending = []
    # Include resumed imports so a missing cache can be filled without rereading the card.
    if imported is None:
        rows = db.execute("SELECT data FROM photos ORDER BY taken_at, sha256")
    else:
        rows = (db.execute("SELECT data FROM photos WHERE sha256 = ?", (digest,)).fetchone()
                for digest in sorted(imported))
    for data, in rows:
        photo = json.loads(data)
        tags = photo["tags"]
        if tags.get("File:FileType") != "DNG":
            continue
        if imported is not None and not is_typ_246(tags):
            continue
        if settings.camera and settings.camera.casefold() not in camera_models(tags):
            continue
        progress.total += 1
        if not force and cached_jpeg(root, photo):
            cache = photo["jpeg_cache"]
            if imported is not None or (cache.get("max_size") == settings.max_size
                                        and cache.get("quality") == settings.quality):
                progress.skipped += 1
                continue
        pending.append((photo["sha256"], photo["filename"]))
    if not pending:
        return
    if folder.is_symlink():
        raise ValueError(f"refusing to write through a symlink: {folder}")
    folder.mkdir(exist_ok=True)
    db.execute("CREATE INDEX IF NOT EXISTS imports_sha256 ON imports(sha256)")
    if progress.enabled:
        print("Rendering JPEG cache...", file=sys.stderr)
    progress.started = monotonic()
    progress.update(refresh=True)
    for digest, filename in pending:
        try:
            cache_dng(db, root, root / "metadata" / f"{digest}.json", settings)
        except ImportError as error:
            raise ValueError("install the JPEG renderer with python3 -m pip install rawpy Pillow") from error
        except (OSError, ValueError, KeyError, TypeError) as error:
            progress.failures += 1
            progress.newline()
            print(f"{filename}: JPEG cache failed: {error}", file=sys.stderr)
        else:
            progress.processed += 1
        progress.update(refresh=progress.done == progress.total)


def sheet_groups(db):
    """Keep only capture keys and ordered digests in memory across pages."""
    # Match the standalone slideshow's rules without requiring any extensions.
    groups = {}
    raws = {}
    captures = defaultdict(list)
    jpegs = []
    rows = db.execute("SELECT sha256, taken_at, data FROM photos ORDER BY taken_at DESC, sha256")
    for digest, taken, data in rows:
        photo = json.loads(data)
        tags = photo["tags"]
        groups[digest] = (taken[:7], [digest])
        stem = Path(photo["filename"]).stem.casefold().removeprefix(digest[:16] + "_")
        camera = first_tag(tags, "IFD0:Model", "IFD0:Make")
        serial = first_tag(tags, "ExifIFD:SerialNumber", "IFD0:CameraSerialNumber", "ExifIFD:BodySerialNumber")
        key = (stem, taken, camera.casefold())
        if photo["filename"].lower().endswith(".dng"):
            raws[digest] = serial
            captures[key].append(digest)
        else:
            jpegs.append((digest, key, serial))

    candidates = defaultdict(list)
    for digest, key, serial in jpegs:
        stem = key[0]
        if stem in raws:
            # A reimported cache or preview is named after the DNG's full hash.
            candidates[stem].append((digest, serial, True))
            continue
        matching = [raw for raw in captures.get(key, ())
                    if not raws[raw] or not serial or raws[raw] == serial]
        if len(matching) == 1:
            candidates[matching[0]].append((digest, serial, False))

    for raw, members in candidates.items():
        # A missing DNG serial cannot resolve conflicting camera JPEGs.
        serials = {serial for _, serial, _ in members if serial}
        if raws[raw]:
            serials.add(raws[raw])
        # List camera originals before any reimported copies of the cache.
        members.sort(key=lambda member: member[2])
        for digest, serial, derivative in members:
            if len(serials) <= 1 or (derivative and not serial):
                groups[raw][1].append(digest)
                del groups[digest]
    return groups


def jpeg_pixels(path, dimensions):
    """Use recorded JPEG dimensions or read only the frame header on rebuild."""
    width, height = dimensions
    if all(isinstance(n, int) and n > 0 for n in dimensions):
        return width * height
    try:
        with path.open("rb") as stream:
            if stream.read(2) != b"\xff\xd8":
                return 0
            while stream.read(1) == b"\xff":
                marker = stream.read(1)
                while marker == b"\xff":
                    marker = stream.read(1)
                if marker in (b"\xd9", b"\xda"):
                    break
                size = int.from_bytes(stream.read(2), "big")
                if size < 2:
                    break
                if marker in (b"\xc0", b"\xc1", b"\xc2", b"\xc3") and size >= 8:
                    height, width = struct.unpack(">xHH", stream.read(5))
                    return width * height
                stream.seek(size - 2, 1)
    except (OSError, struct.error):
        pass
    return 0


def sheet_previews(photo, root):
    """Yield paths, browser rotations and JPEG dimensions in tie-break order."""
    tags = photo["tags"]
    jpeg = tags.get("File:FileType", FILE_TYPES.get(Path(photo["filename"]).suffix.lower())) == "JPEG"
    if cached := cached_jpeg(root, photo):
        cache = photo["jpeg_cache"]
        yield cached, 0, (cache.get("width"), cache.get("height"))
    preview = f"previews/{photo['sha256']}.jpg"
    if jpeg:
        # The browser applies EXIF orientation to camera JPEGs and credited copies.
        for path in (preview, photo["original"]):
            if original_size(root, path) is not None:
                yield path, 0, (tags.get("File:ImageWidth"), tags.get("File:ImageHeight"))
    elif original_size(root, preview) is not None:
        # DNG dimensions describe the sensor, not the embedded JPEG.
        rotation = {3: 180, 6: 90, 8: -90}.get(tags.get("IFD0:Orientation"), 0)
        yield preview, rotation, (None, None)


def original_downloads(photo, companions):
    """Use the same archive links on the card and in the full-screen viewer."""
    for record in (photo, *companions):
        label = "Original"
        if companions:
            label = "DNG" if record is photo else "JPG"
            if record is not photo and Path(record["filename"]).stem.casefold() == photo["sha256"]:
                label = "Cache JPG"
        yield {"href": quote(record["original"]), "filename": record["filename"], "label": label}


def sheet_entry(photo, root, companions=()):
    """Keep enough information to view a match without loading its month."""
    tags = photo["tags"]
    sources = [source for record in (photo, *companions) for source in sheet_previews(record, root)]
    if len(sources) > 1:
        sources.sort(key=lambda s: jpeg_pixels(root / s[0], s[2]), reverse=True)
    previews = [{"preview": quote(path), "rotation": rotation} for path, rotation, _ in sources]
    return {
        "filename": photo["filename"],
        "downloads": list(original_downloads(photo, companions)),
        **(previews[0] if previews else {"preview": "", "rotation": 0}),
        "fallbacks": previews[1:],
        "date": photo["taken_at"][:10],
        "camera": first_tag(tags, "IFD0:Model", "IFD0:Make") or "Unknown camera",
        "lens": first_tag(tags, "ExifIFD:LensModel", "Composite:LensID", "ExifIFD:LensInfo"),
    }


def card(photo, entry, companions=()):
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
    downloads = " ".join(
        f'<a download href="{link["href"]}" title="{escape(link["filename"])}">{link["label"]} ↓</a>'
        for link in entry["downloads"]
    )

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
        {downloads}
        <a href="metadata/{digest}.json">JSON</a>
        <button type="button" class="metadata">Metadata</button>
      </footer>
      <script type="application/json">{script_json([photo, *companions])}</script>
    </article>"""


def script_json(value):
    """Keep metadata, including literal </script> tags, inside JSON strings."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")


def sheet_pages(db, groups):
    split = len(groups) > PAGE_SIZE
    for month, group in itertools.groupby(groups.values(), lambda row: row[0] if split else ""):
        if split and not re.fullmatch(r"[0-9]{4}-[0-9]{2}", month):
            raise ValueError(f"invalid archive month: {month!r}")
        number = 1
        while batch := list(itertools.islice(group, PAGE_SIZE)):
            # Fetch a page at a time, keeping each query below SQLite's parameter limit.
            records = {}
            digests = itertools.chain.from_iterable(members for _, members in batch)
            while keys := list(itertools.islice(digests, PAGE_SIZE)):
                params = ",".join("?" for _ in keys)
                rows = db.execute(f"SELECT sha256, data FROM photos WHERE sha256 IN ({params})", keys)
                records.update((digest, json.loads(data)) for digest, data in rows)
            yield month, number, [[records[digest] for digest in members] for _, members in batch]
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


def archive_sizes(root, staged_index):
    """Sum regular files by top-level folder, leaving the new index to the writer."""
    sizes = defaultdict(int)
    unavailable = 0
    pending = [(root, None)]
    while pending:
        directory, folder = pending.pop()
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    if folder is None and entry.name in ("index.html", staged_index):
                        continue
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError:
                        unavailable += 1
                        continue
                    if stat.S_ISDIR(info.st_mode):
                        pending.append((entry.path, folder or entry.name))
                    elif stat.S_ISREG(info.st_mode):
                        sizes[folder] += info.st_size
        except OSError:
            unavailable += 1
    return sizes, unavailable


def write_sheet_end(stream, root, template, data):
    sizes, unavailable = archive_sizes(root, Path(stream.name).name)
    total = sum(sizes.values())
    root_files = sizes.pop(None, 0)
    rows = "".join(
        f'<tr><th scope="row">{escape(folder)}/</th><td>{format_size(size)}</td><td>{size:,}</td></tr>'
        for folder, size in sorted(sizes.items())
    )
    footer, script = template.split("{{archive}}")
    footer = footer.replace("{{archive_note}}", f"{unavailable:,} unavailable" if unavailable else "")
    script = (data + script).encode()
    fixed_bytes = stream.tell() + len(script)

    # The index includes its own size. Recalculate just the footer until its
    # numbers fit, padding if a change of units shortens the displayed value.
    index_size = 0
    while True:
        size = total + index_size
        markup = (footer.replace("{{archive_bytes}}", f"{size:,}")
                  .replace("{{archive_size}}", format_size(size))
                  .replace("{{root_bytes}}", f"{root_files + index_size:,}")
                  .replace("{{root_size}}", format_size(root_files + index_size))
                  .replace("{{folder_rows}}", rows).encode("utf-8", errors="replace"))
        needed = fixed_bytes + len(markup)
        if needed <= index_size:
            stream.write(markup)
            stream.write(b" " * (index_size - needed))
            stream.write(script)
            return
        index_size = needed


@dataclass
class Totals:
    photos: int = 0
    size: int = 0
    unavailable: int = 0

    def add(self, sizes):
        self.photos += 1
        for size in sizes:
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


def theme_css(path):
    """Keep bundled webfonts with the stylesheet, even on file:// pages."""
    css = path.read_text(encoding="utf-8")
    fonts = path.parent / "fonts"

    def embed(match):
        data = base64.b64encode((fonts / match[1]).read_bytes()).decode("ascii")
        return f'url("data:font/woff2;base64,{data}")'

    # Only expand simple WOFF2 filenames in the bundled font directory.
    css, count = re.subn(r'url\("fonts/([A-Za-z0-9_-]+\.woff2)"\)', embed, css)
    if count:
        licence = (fonts / "OFL.txt").read_text(encoding="utf-8")
        css = f"/*\n{licence}*/\n{css}"
    # Keep literal closing style tags inside CSS strings.
    return css.replace("</", r"<\/")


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
            styles.append(f'<style{attrs} media="{media}">\n{theme_css(path)}</style>')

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
    grouped = sheet_groups(db)
    styles, options, modes = theme_markup(theme, mode)
    before = before.replace("{{count}}", str(len(grouped))).replace("{{theme_options}}", options)
    before = before.replace("{{mode_options}}", modes).replace("{{styles}}", styles)
    folder = root / "metadata" / "sheets"
    pages = []
    archive_totals = Totals()
    groups = {kind: defaultdict(Totals) for kind in ("camera", "lens", "year", "month")}
    with atomic_file(root / "index.html") as stream:
        stream.write(before.encode())
        for month, number, page in sheet_pages(db, grouped):
            entries = []
            articles = []
            for records in page:
                photo, *companions = records
                entry = sheet_entry(photo, root, companions)
                entries.append(entry)
                articles.append(card(photo, entry, companions))
                sizes = [original_size(root, record["original"]) for record in records]
                archive_totals.add(sizes)
                groups["camera"][entry["camera"]].add(sizes)
                groups["lens"][entry["lens"] or "Unknown lens"].add(sizes)
                groups["year"][entry["date"][:4]].add(sizes)
                groups["month"][entry["date"][:7]].add(sizes)
            cards = "".join(articles)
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
        write_sheet_end(stream, root, after, data)


def archive(source, root, custom, author="", license_text="", theme="classic", mode=None, force=False,
            progress=None, jpeg_cache=None, auto_cache=True):
    root = root.resolve()
    if source is not None:
        if jpeg_cache:
            raise ValueError("use --jpeg-cache with an archive directory only")
        source = source.resolve()
        if not source.is_dir() or root.is_relative_to(source) or source.is_relative_to(root):
            raise ValueError("use an existing input directory and a separate output directory")
    if (source is not None or jpeg_cache) and not shutil.which("exiftool"):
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
    status = ImportProgress(sys.stderr.isatty() if progress is None else progress)
    with closing(sqlite3.connect(cache)) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS photos (
            sha256 TEXT PRIMARY KEY, taken_at TEXT, original TEXT, data TEXT
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS imports (
            source_key BLOB PRIMARY KEY, source_stamp TEXT, sha256 TEXT,
            original_stamp TEXT, sidecar_stamp TEXT, preview_stamp TEXT,
            has_author INTEGER, has_license INTEGER
        )""")
        if source is None or not db.execute("SELECT 1 FROM photos LIMIT 1").fetchone():
            with db:
                db.execute("DELETE FROM photos")
                for sidecar in metadata.glob("*.json"):
                    cache_photo(db, read_sidecar(sidecar))
        if source is not None:
            try:
                dngs = import_directory(db, source, root, custom, author, license_text, force, status)
            finally:
                status.newline()
            if auto_cache and dngs:
                # Import checkpoints are durable before optional raw development starts.
                rendering = ImportProgress(status.enabled)
                try:
                    build_jpeg_cache(db, root, JpegCache(), False, rendering, imported=dngs)
                except (ValueError, OSError) as error:
                    rendering.newline()
                    print(f"JPEG cache unavailable: {error}", file=sys.stderr)
                finally:
                    rendering.newline()
                if rendering.processed or rendering.failures:
                    print(f"JPEG cache rendered {rendering.processed}, failed {rendering.failures}.", file=sys.stderr)
        elif jpeg_cache:
            try:
                build_jpeg_cache(db, root, jpeg_cache, force, status)
            finally:
                status.newline()
        if status.enabled and (source is not None or jpeg_cache):
            print("Building contact sheet...", file=sys.stderr)
        render_sheet(root, db, theme, mode)
    if jpeg_cache:
        print(f"Rendered {status.processed}, skipped {status.skipped} cached, failed {status.failures}.")
    elif source is not None:
        print(f"Processed {status.processed}, skipped {status.skipped} unchanged, failed {status.failures}.")
    return int(bool(status.failures))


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
    source.add_argument("--jpeg-cache", action="store_true",
                        help="render high-quality JPEGs from archived DNGs and refresh the sheet")
    parser.add_argument("--no-jpeg-cache", action="store_true",
                        help="skip automatic Leica Typ 246 rendering during import")
    parser.add_argument("output", type=Path, help="dedicated photo archive directory")
    parser.add_argument("--force", "--force-reimport", action="store_true",
                        help="recheck all imports or regenerate selected cached JPEGs")
    cache = parser.add_argument_group("JPEG cache options")
    cache.add_argument("--jpeg-size", type=int, help="longest edge in pixels (default: 3840, 0 for full resolution)")
    cache.add_argument("--jpeg-quality", type=int, help="JPEG quality from 1 to 100 (default: 92)")
    cache.add_argument("--camera", help="only render camera models containing this text")
    parser.add_argument("--progress", action=argparse.BooleanOptionalAction,
                        help="show file counts and estimated time remaining (default: on for terminals)")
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
    if args.rebuild and args.force:
        parser.error("--force requires an input directory")
    if not args.input and (args.meta or args.author or args.license):
        parser.error("metadata options require an input directory")
    if not args.input and args.no_jpeg_cache:
        parser.error("--no-jpeg-cache requires an input directory")
    settings = None
    if args.jpeg_cache:
        if args.jpeg_size is not None and args.jpeg_size < 0:
            parser.error("--jpeg-size must be zero or positive")
        if args.jpeg_quality is not None and not 1 <= args.jpeg_quality <= 100:
            parser.error("--jpeg-quality must be between 1 and 100")
        settings = JpegCache(args.jpeg_size if args.jpeg_size is not None else JpegCache.max_size,
                             args.jpeg_quality or JpegCache.quality, args.camera or "")
    elif any(value is not None for value in (args.jpeg_size, args.jpeg_quality, args.camera)):
        parser.error("--jpeg-size, --jpeg-quality and --camera require --jpeg-cache")
    try:
        return archive(args.input, args.output, dict(args.meta), args.author, args.license,
                       theme=args.theme, mode=args.mode, force=args.force, progress=args.progress,
                       jpeg_cache=settings, auto_cache=not args.no_jpeg_cache)
    except (OSError, ValueError, KeyError, sqlite3.Error) as error:
        parser.exit(1, f"phototek: {error}\n")


if __name__ == "__main__":
    sys.exit(main())
