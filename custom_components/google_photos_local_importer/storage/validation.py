"""File signatures, MIME compatibility, and managed-path validation."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Final

from ..const import VIDEO_EXTENSION_BY_MIME
from ..models import MediaKind, StorageError

_READ_SIZE: Final = 64 * 1024
_HEIF_MIME_TYPES: Final = frozenset({"image/heic", "image/heif"})
_ISO_BMFF_VIDEO_MIME_TYPES: Final = frozenset(
    {"video/3gpp", "video/mp4", "video/quicktime", "video/x-m4v"}
)
_EBML_VIDEO_MIME_TYPES: Final = frozenset({"video/webm", "video/x-matroska"})


def _clean_mime(value: str) -> str:
    return value.partition(";")[0].strip().lower()


def _mime_types_compatible(left: str, right: str, kind: MediaKind) -> bool:
    """Return whether MIME values can describe the same Picker output."""
    if left == right:
        return True
    if kind is MediaKind.PHOTO:
        return {left, right} <= _HEIF_MIME_TYPES
    # Picker's =dv endpoint returns a transcoded video, so its supported
    # container MIME may legitimately differ from the selected source MIME.
    return left in VIDEO_EXTENSION_BY_MIME and right in VIDEO_EXTENSION_BY_MIME


def _response_matches_signature(left: str, right: str, kind: MediaKind) -> bool:
    """Validate the HTTP Content-Type against the downloaded container."""
    if left == right:
        return True
    if kind is MediaKind.PHOTO:
        return {left, right} <= _HEIF_MIME_TYPES
    pair = {left, right}
    return pair <= _ISO_BMFF_VIDEO_MIME_TYPES or pair <= _EBML_VIDEO_MIME_TYPES


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(_READ_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def _sniff_mime(header: bytes, declared: str) -> str | None:
    if header.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if header.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if header.startswith(b"BM"):
        return "image/bmp"
    if header.startswith((b"II*\x00", b"MM\x00*")):
        return "image/tiff"
    if header.startswith(b"RIFF") and header[8:12] == b"WEBP":
        return "image/webp"
    if len(header) >= 12 and header[4:8] == b"ftyp":
        box_size = int.from_bytes(header[:4], "big")
        box_end = min(len(header), box_size if box_size >= 16 else len(header))
        brands = {header[8:12]}
        brands.update(header[index : index + 4] for index in range(16, box_end, 4))
        avif_brands = {b"avif", b"avis"}
        generic_image_brands = {b"mif1", b"msf1"}
        heif_brands = {b"heic", b"heix", b"hevc", b"hevx", b"heis", b"heim"}
        if brands & avif_brands or (
            declared == "image/avif" and brands & generic_image_brands
        ):
            return "image/avif"
        if brands & heif_brands or (
            declared in _HEIF_MIME_TYPES and brands & generic_image_brands
        ):
            return "image/heic"
        if declared.startswith("video/"):
            if b"qt  " in brands:
                return "video/quicktime"
            if any(brand.startswith((b"3gp", b"3g2")) for brand in brands):
                return "video/3gpp"
            if any(brand.startswith(b"M4V") for brand in brands):
                return "video/x-m4v"
            return "video/mp4"
        return None
    if header.startswith(b"\x1aE\xdf\xa3"):
        return (
            declared if declared in {"video/webm", "video/x-matroska"} else "video/webm"
        )
    if header.startswith(b"OggS") and declared.startswith("video/"):
        return declared
    return None


def _ensure_within(path: Path, root: Path) -> None:
    if not _is_relative_to(path.resolve(strict=False), root.resolve(strict=False)):
        raise StorageError(f"Unsafe path outside {root}")


def _is_relative_to(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True
