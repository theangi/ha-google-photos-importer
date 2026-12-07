"""Safe image listing, ordering, and media URL mapping."""

from __future__ import annotations

import re
from contextlib import suppress
from datetime import datetime
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from homeassistant.core import HomeAssistant
from PIL import Image, UnidentifiedImageError

_IMAGE_EXTENSIONS = frozenset(
    {".avif", ".bmp", ".gif", ".jpeg", ".jpg", ".png", ".webp"}
)
_CAPTURE_FILENAME = re.compile(r"^(\d{8}T\d{6})_")
_EXIF_CAPTURE_TAGS = (36867, 36868, 306)


def _list_photos(root: Path) -> tuple[list[Path], int]:
    """Collect unique image files throughout the configured library."""
    if not root.is_dir() or root.is_symlink():
        return [], 0
    paths: list[Path] = []
    seen: set[tuple[int, int]] = set()
    # Legacy releases kept originals in assets/ and linked them into views/;
    # prefer the friendly view name, then the current photos/ output path.
    priority = {"views": 0, "photos": 1, "assets": 2}
    candidates = sorted(
        root.rglob("*"),
        key=lambda path: (
            priority.get(path.relative_to(root).parts[0], 3),
            path.name.casefold(),
        ),
        reverse=False,
    )
    for path in candidates:
        relative = path.relative_to(root)
        if any(part.startswith(".") for part in relative.parts):
            continue
        if path.suffix.lower() not in _IMAGE_EXTENSIONS or not path.is_file():
            continue
        if not _safe_photo_target(path, root):
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        identity = (stat.st_dev, stat.st_ino)
        if identity in seen:
            continue
        seen.add(identity)
        paths.append(path)
    paths.sort(key=_photo_sort_key, reverse=True)
    return paths, len(paths)


def _photo_sort_key(path: Path) -> tuple[float, str, str]:
    """Sort by capture time, newest first, with stable filename tie breaks."""
    timestamp = _capture_timestamp(path)
    return timestamp, path.name.casefold(), path.as_posix().casefold()


def _capture_timestamp(path: Path) -> float:
    """Use the generated capture-time filename, then EXIF, then mtime."""
    if match := _CAPTURE_FILENAME.match(path.name):
        try:
            return datetime.strptime(match.group(1), "%Y%m%dT%H%M%S").timestamp()
        except ValueError:
            pass
    try:
        with Image.open(path) as image:
            exif = image.getexif()
            exif_ifd = exif.get_ifd(34665)
            raw = next(
                (
                    exif[tag] if tag in exif else exif_ifd[tag]
                    for tag in _EXIF_CAPTURE_TAGS
                    if tag in exif or tag in exif_ifd
                ),
                None,
            )
            if isinstance(raw, bytes):
                raw = raw.decode(errors="replace")
            if isinstance(raw, str):
                captured = datetime.strptime(raw.strip(), "%Y:%m:%d %H:%M:%S")
                subsecond = exif.get(37521) or exif_ifd.get(37521)
                if isinstance(subsecond, bytes):
                    subsecond = subsecond.decode(errors="replace")
                if isinstance(subsecond, str) and subsecond.isdigit():
                    captured = captured.replace(
                        microsecond=int(subsecond[:6].ljust(6, "0"))
                    )
                offset = (
                    exif.get(36881)
                    or exif.get(36880)
                    or exif_ifd.get(36881)
                    or exif_ifd.get(36880)
                )
                if isinstance(offset, bytes):
                    offset = offset.decode(errors="replace")
                if isinstance(offset, str):
                    with suppress(ValueError):
                        captured = datetime.fromisoformat(
                            f"{captured.isoformat()}{offset.strip()}"
                        )
                return captured.timestamp()
    except OSError, TypeError, ValueError, UnidentifiedImageError:
        pass
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def _validate_photo_relative_path(value: str) -> PurePosixPath:
    """Accept only a visible image path within the configured library."""
    path = PurePosixPath(value)
    if (
        path.is_absolute()
        or path.as_posix() != value
        or len(path.parts) < 2
        or any(part in {"", ".", ".."} or part.startswith(".") for part in path.parts)
        or Path(path.name).suffix.lower() not in _IMAGE_EXTENSIONS
    ):
        raise ValueError("Invalid photo path")
    return path


def _media_url(hass: HomeAssistant, root: Path, image: Path) -> str:
    """Map an image below a configured HA media directory to its private URL."""
    resolved_root = root.resolve()
    resolved_target = image.resolve(strict=True)
    if not resolved_target.is_relative_to(resolved_root):
        raise ValueError("Gallery image escaped the configured photo folder")
    for media_name, media_dir in hass.config.media_dirs.items():
        base = Path(media_dir).resolve()
        lexical_image = image
        if lexical_image.is_relative_to(base):
            relative = lexical_image.relative_to(base).as_posix()
            encoded = "/".join(quote(part, safe="") for part in relative.split("/"))
            return f"/media/{quote(media_name, safe='')}/{encoded}"
    raise ValueError("Configured photo folder is outside HA media directories")


def _safe_photo_target(path: Path, folder: Path) -> bool:
    """Accept regular images and managed links that stay inside the library."""
    try:
        return path.resolve(strict=True).is_relative_to(folder.resolve())
    except OSError, RuntimeError, ValueError:
        return False
