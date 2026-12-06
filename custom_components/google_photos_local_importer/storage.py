"""Safe, single-copy local media storage and materialized views."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
from collections.abc import Iterable, Sequence
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from typing import Final
from uuid import uuid4

from homeassistant.core import HomeAssistant

from .const import (
    IMAGE_EXTENSION_BY_MIME,
    RENDERABLE_IMAGE_MIME_TYPES,
    VIDEO_EXTENSION_BY_MIME,
)
from .models import AssetRecord, InvalidMediaError, MediaKind, StorageError

_SAFE_COMPONENT: Final = re.compile(r"[^a-zA-Z0-9._-]+")
_READ_SIZE: Final = 64 * 1024
_HEIF_MIME_TYPES: Final = frozenset({"image/heic", "image/heif"})
_ISO_BMFF_VIDEO_MIME_TYPES: Final = frozenset(
    {"video/3gpp", "video/mp4", "video/quicktime", "video/x-m4v"}
)
_EBML_VIDEO_MIME_TYPES: Final = frozenset({"video/webm", "video/x-matroska"})


def resolve_library_path(value: str, media_dirs: Iterable[str]) -> Path:
    """Resolve a writable library path below a Home Assistant media directory."""
    path = Path(value.strip())
    if not path.is_absolute():
        raise StorageError("The library path must be absolute")
    try:
        root = path.resolve()
        allowed_roots = [Path(base).resolve() for base in media_dirs]
        if root in allowed_roots or not any(
            root.is_relative_to(base) for base in allowed_roots
        ):
            raise StorageError("The library path must be inside a media directory")
        parent = next((path for path in (root, *root.parents) if path.exists()), root)
        if not parent.is_dir() or not os.access(parent, os.W_OK | os.X_OK):
            raise StorageError("The library path is not writable")
        for output in (root / "photos", root / "videos"):
            if output.is_symlink() or (output.exists() and not output.is_dir()):
                raise StorageError(f"Unsafe output folder: {output}")
    except (OSError, RuntimeError, ValueError) as err:
        raise StorageError("The library path could not be resolved") from err
    return root


class MediaStorage:
    """Own the asset tree and the hardlink/symlink view trees."""

    def __init__(self, hass: HomeAssistant, root: Path) -> None:
        """Initialize paths without touching the filesystem."""
        self._hass = hass
        self.root = root.resolve(strict=False)
        self.data_dir = self.root / ".google_photos_local_importer"
        self.assets_dir = self.data_dir / "assets"
        self.views_dir = self.root
        self.metadata_dir = self.data_dir / "metadata"
        self.staging_dir = self.data_dir / "staging"
        self._link_mode: str | None = None

    @property
    def database_path(self) -> Path:
        """Return the SQLite path."""
        return self.metadata_dir / "library.sqlite3"

    @property
    def link_mode(self) -> str:
        """Return the probed view link mode."""
        if self._link_mode is None:
            raise StorageError("Storage has not been prepared")
        return self._link_mode

    async def async_prepare(self) -> None:
        """Create hidden index data and verify zero-copy media output."""
        self._link_mode = await self._hass.async_add_executor_job(self._prepare)

    def _prepare(self) -> str:
        for path in (
            self.assets_dir / "photos",
            self.assets_dir / "videos",
            self.views_dir / "photos",
            self.views_dir / "videos",
            self.metadata_dir,
            self.staging_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)
        if not os.access(self.root, os.W_OK | os.X_OK):
            raise StorageError(f"Media root is not writable: {self.root}")

        probe_source = self.staging_dir / f"probe-{uuid4().hex}"
        probe_source.write_bytes(b"probe")
        try:
            hardlink = self.views_dir / f".hardlink-probe-{uuid4().hex}"
            try:
                os.link(probe_source, hardlink)
                hardlink.unlink()
                return "hardlink"
            except OSError:
                hardlink.unlink(missing_ok=True)

            symlink = self.views_dir / f".symlink-probe-{uuid4().hex}"
            try:
                symlink.symlink_to(os.path.relpath(probe_source, symlink.parent))
                if symlink.read_bytes() != b"probe":
                    raise OSError("Symlink probe did not resolve")
                symlink.unlink()
                return "symlink"
            except OSError as err:
                symlink.unlink(missing_ok=True)
                raise StorageError(
                    "Neither hardlinks nor symlinks work under the media root"
                ) from err
        finally:
            probe_source.unlink(missing_ok=True)

    async def async_new_stage_path(self) -> Path:
        """Allocate a traversal-safe partial download path."""
        return await self._hass.async_add_executor_job(self._new_stage_path)

    def _new_stage_path(self) -> Path:
        self.staging_dir.mkdir(parents=True, exist_ok=True)
        path = self.staging_dir / f"{uuid4().hex}.part"
        _ensure_within(path, self.staging_dir)
        return path

    async def async_hash_and_validate(
        self,
        path: Path,
        declared_mime: str,
        response_mime: str | None,
        kind: MediaKind,
    ) -> tuple[str, int, str, str, bool]:
        """Hash a completed partial file and validate its content signature."""
        return await self._hass.async_add_executor_job(
            self._hash_and_validate,
            path,
            declared_mime,
            response_mime,
            kind,
        )

    def _hash_and_validate(
        self,
        path: Path,
        declared_mime: str,
        response_mime: str | None,
        kind: MediaKind,
    ) -> tuple[str, int, str, str, bool]:
        _ensure_within(path, self.staging_dir)
        digest = hashlib.sha256()
        size = 0
        header = b""
        with path.open("rb") as stream:
            while chunk := stream.read(_READ_SIZE):
                if not header:
                    header = chunk[:64]
                digest.update(chunk)
                size += len(chunk)
        if size == 0:
            raise InvalidMediaError("Google returned an empty media file")

        declared = _clean_mime(declared_mime)
        response = _clean_mime(response_mime or "")
        sniffed = _sniff_mime(header, declared)
        expected_prefix = "image/" if kind is MediaKind.PHOTO else "video/"
        if not declared.startswith(expected_prefix):
            raise InvalidMediaError(f"Unexpected declared MIME type: {declared}")
        if (
            response
            and response != "application/octet-stream"
            and not response.startswith(expected_prefix)
        ):
            raise InvalidMediaError(f"Unexpected response MIME type: {response}")
        if sniffed is None or not sniffed.startswith(expected_prefix):
            raise InvalidMediaError("Downloaded bytes do not match the media type")

        extension_map = (
            IMAGE_EXTENSION_BY_MIME
            if kind is MediaKind.PHOTO
            else VIDEO_EXTENSION_BY_MIME
        )
        if declared not in extension_map:
            raise InvalidMediaError(f"Unsupported MIME type: {declared}")
        if not _mime_types_compatible(declared, sniffed, kind):
            raise InvalidMediaError(
                f"Downloaded signature {sniffed} contradicts declared MIME {declared}"
            )
        if (
            response
            and response != "application/octet-stream"
            and not _response_matches_signature(response, sniffed, kind)
        ):
            raise InvalidMediaError(
                f"Response MIME {response} contradicts downloaded signature {sniffed}"
            )

        mime_type = declared
        if kind is MediaKind.VIDEO:
            mime_type = response if response in VIDEO_EXTENSION_BY_MIME else sniffed
        extension = extension_map[mime_type]
        renderable = (
            kind is MediaKind.PHOTO and mime_type in RENDERABLE_IMAGE_MIME_TYPES
        )
        return digest.hexdigest(), size, mime_type, extension, renderable

    async def async_finalize(
        self,
        staged_path: Path,
        sha256: str,
        extension: str,
        kind: MediaKind,
        capture_datetime: datetime,
    ) -> tuple[Path, bool]:
        """Atomically move staged content into its content-addressed location."""
        return await self._hass.async_add_executor_job(
            self._finalize,
            staged_path,
            sha256,
            extension,
            kind,
            capture_datetime,
        )

    def _finalize(
        self,
        staged_path: Path,
        sha256: str,
        extension: str,
        kind: MediaKind,
        capture_datetime: datetime,
    ) -> tuple[Path, bool]:
        _ensure_within(staged_path, self.staging_dir)
        if not re.fullmatch(r"[a-f0-9]{64}", sha256):
            raise StorageError("Invalid SHA-256")
        if not re.fullmatch(r"\.[a-z0-9]{2,5}", extension):
            raise StorageError("Invalid asset extension")
        kind_dir = "photos" if kind is MediaKind.PHOTO else "videos"
        destination = self.assets_dir / kind_dir / sha256[:2] / f"{sha256}{extension}"
        _ensure_within(destination, self.assets_dir)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            if _sha256_file(destination) != sha256:
                raise StorageError(
                    "Existing content-addressed asset does not match its SHA-256"
                )
            staged_path.unlink(missing_ok=True)
            return destination, False
        os.replace(staged_path, destination)
        timestamp = capture_datetime.timestamp()
        with suppress(OSError):
            os.utime(destination, (timestamp, timestamp))
        return destination, True

    async def async_discard(self, path: Path) -> None:
        """Remove a staging path or unreferenced finalized asset."""
        await self._hass.async_add_executor_job(self._discard, path)

    def _discard(self, path: Path) -> None:
        resolved = path.resolve(strict=False)
        allowed = (self.staging_dir, self.assets_dir)
        if not any(_is_relative_to(resolved, root) for root in allowed):
            raise StorageError("Refusing to remove a path outside managed storage")
        resolved.unlink(missing_ok=True)
        parent = resolved.parent
        if _is_relative_to(parent, self.assets_dir):
            with suppress(OSError):
                parent.rmdir()

    async def async_rebuild_output(
        self,
        assets: Sequence[AssetRecord],
        previous_assets: Sequence[AssetRecord] | None = None,
    ) -> None:
        """Build the photo/video output in the configured folder."""
        renderable = [asset for asset in assets if asset.kind is MediaKind.PHOTO]
        videos = [asset for asset in assets if asset.kind is MediaKind.VIDEO]
        old_assets = assets if previous_assets is None else previous_assets
        old_photos = [asset for asset in old_assets if asset.kind is MediaKind.PHOTO]
        old_videos = [asset for asset in old_assets if asset.kind is MediaKind.VIDEO]
        await self._hass.async_add_executor_job(
            self._validate_output, tuple(old_photos), tuple(old_videos)
        )
        await self.async_rebuild_view(Path("photos"), renderable, old_photos)
        await self.async_rebuild_view(Path("videos"), videos, old_videos)

    def _validate_output(
        self, photos: tuple[AssetRecord, ...], videos: tuple[AssetRecord, ...]
    ) -> None:
        self._validate_existing_view(self.views_dir / "photos", photos)
        self._validate_existing_view(self.views_dir / "videos", videos)

    async def async_rebuild_view(
        self,
        relative_view: Path,
        assets: Sequence[AssetRecord],
        previous_assets: Sequence[AssetRecord] | None = None,
    ) -> None:
        """Replace a materialized zero-copy view."""
        await self._hass.async_add_executor_job(
            self._rebuild_view,
            relative_view,
            tuple(assets),
            tuple(assets if previous_assets is None else previous_assets),
        )

    def photo_view_path(self, asset: AssetRecord) -> Path:
        """Return the managed output path for a photo asset."""
        if asset.kind is not MediaKind.PHOTO:
            raise StorageError("Only photos have a photo view path")
        return self.views_dir / "photos" / _view_filename(asset)

    def _rebuild_view(
        self,
        relative_view: Path,
        assets: tuple[AssetRecord, ...],
        previous_assets: tuple[AssetRecord, ...],
    ) -> None:
        if relative_view.is_absolute() or ".." in relative_view.parts:
            raise StorageError("Unsafe view path")
        target = self.views_dir / relative_view
        _ensure_within(target, self.views_dir)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = Path(
            tempfile.mkdtemp(prefix=f".tmp-view-{target.name}-", dir=target.parent)
        )
        backup = target.parent / f".old-view-{target.name}-{uuid4().hex}"
        try:
            for asset in assets:
                source = asset.local_path.resolve(strict=True)
                _ensure_within(source, self.assets_dir)
                link_name = _view_filename(asset)
                destination = temporary / link_name
                if self.link_mode == "hardlink":
                    os.link(source, destination)
                else:
                    destination.symlink_to(os.path.relpath(source, temporary))
            self._validate_existing_view(target, previous_assets)
            if target.exists():
                os.replace(target, backup)
            os.replace(temporary, target)
            if backup.exists():
                shutil.rmtree(backup)
        except Exception:
            shutil.rmtree(temporary, ignore_errors=True)
            if backup.exists() and not target.exists():
                os.replace(backup, target)
            raise

    def _validate_existing_view(
        self, target: Path, assets: Sequence[AssetRecord]
    ) -> None:
        if target.is_symlink():
            raise StorageError(f"Output folder is a symlink: {target}")
        if not target.exists():
            return
        if not target.is_dir():
            raise StorageError(f"Output folder is not a directory: {target}")
        expected = {_view_filename(asset): asset.local_path for asset in assets}
        for existing in target.iterdir():
            known_source = expected.get(existing.name)
            if (
                known_source is None
                or not existing.is_file()
                or not os.path.samefile(existing, known_source)
            ):
                raise StorageError(
                    "Output folder contains files not managed by the importer: "
                    f"{target}"
                )

    async def async_remove_view(self, relative_view: Path) -> None:
        """Remove a managed view directory."""
        await self._hass.async_add_executor_job(self._remove_view, relative_view)

    def _remove_view(self, relative_view: Path) -> None:
        if relative_view.is_absolute() or ".." in relative_view.parts:
            raise StorageError("Unsafe view path")
        target = self.views_dir / relative_view
        _ensure_within(target, self.views_dir)
        shutil.rmtree(target, ignore_errors=True)

    async def async_cleanup_staging(self) -> None:
        """Delete abandoned partial downloads from previous runs."""
        await self._hass.async_add_executor_job(self._cleanup_staging)

    def _cleanup_staging(self) -> None:
        for path in self.staging_dir.glob("*.part"):
            _ensure_within(path, self.staging_dir)
            path.unlink(missing_ok=True)


def sanitize_filename(filename: str) -> str:
    """Return a safe display filename component."""
    basename = Path(filename.replace("\\", "/")).name.strip(" .")
    basename = _SAFE_COMPONENT.sub("_", basename)
    return basename[:120] or "media"


def sanitize_folder_name(value: str) -> str:
    """Return a safe folder name for initial configuration."""
    name = _SAFE_COMPONENT.sub("-", value.strip().lower()).strip("-._")
    if not name or name in {".", ".."}:
        raise StorageError("Folder name does not produce a safe path")
    return name[:64]


def _view_filename(asset: AssetRecord) -> str:
    timestamp = asset.capture_datetime.strftime("%Y%m%dT%H%M%S")
    original_stem = Path(sanitize_filename(asset.filename)).stem[:60]
    return f"{timestamp}_{asset.asset_id:08d}_{original_stem}{asset.local_path.suffix}"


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
