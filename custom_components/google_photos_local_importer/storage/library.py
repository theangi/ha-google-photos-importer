"""Managed media storage, staging, and atomic content-addressed writes."""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Sequence
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from homeassistant.core import HomeAssistant

from ..const import (
    IMAGE_EXTENSION_BY_MIME,
    RENDERABLE_IMAGE_MIME_TYPES,
    VIDEO_EXTENSION_BY_MIME,
)
from ..models import AssetRecord, InvalidMediaError, MediaKind, StorageError
from .validation import (
    _READ_SIZE,
    _clean_mime,
    _ensure_within,
    _is_relative_to,
    _mime_types_compatible,
    _response_matches_signature,
    _sha256_file,
    _sniff_mime,
)
from .views import PhotoLibraryViews


class MediaStorage:
    """Own the private asset tree and delegate visible output views."""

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
        self._views = PhotoLibraryViews(
            hass, self.views_dir, self.assets_dir, lambda: self.link_mode
        )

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
        """Rebuild visible photo and video folders from the current index."""
        await self._views.async_rebuild_output(assets, previous_assets)

    async def async_rebuild_view(
        self,
        relative_view: Path,
        assets: Sequence[AssetRecord],
        previous_assets: Sequence[AssetRecord] | None = None,
    ) -> None:
        """Rebuild one managed visible media folder."""
        await self._views.async_rebuild_view(relative_view, assets, previous_assets)

    def photo_view_path(self, asset: AssetRecord) -> Path:
        """Return the managed output path for a photo asset."""
        return self._views.photo_view_path(asset)

    async def async_remove_view(self, relative_view: Path) -> None:
        """Remove a managed view directory."""
        await self._views.async_remove_view(relative_view)

    async def async_cleanup_staging(self) -> None:
        """Delete abandoned partial downloads from previous runs."""
        await self._hass.async_add_executor_job(self._cleanup_staging)

    def _cleanup_staging(self) -> None:
        for path in self.staging_dir.glob("*.part"):
            _ensure_within(path, self.staging_dir)
            path.unlink(missing_ok=True)
