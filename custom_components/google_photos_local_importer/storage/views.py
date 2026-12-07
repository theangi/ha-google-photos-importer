"""Materialized photo and video output views."""

from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path
from uuid import uuid4

from homeassistant.core import HomeAssistant

from ..const import MediaKind
from ..models import AssetRecord, StorageError
from .paths import sanitize_filename
from .validation import _ensure_within


class PhotoLibraryViews:
    """Build and validate the visible zero-copy media folders."""

    def __init__(
        self,
        hass: HomeAssistant,
        views_dir: Path,
        assets_dir: Path,
        link_mode: Callable[[], str],
    ) -> None:
        """Keep view operations attached to the owning library paths."""
        self._hass = hass
        self.views_dir = views_dir
        self.assets_dir = assets_dir
        self._link_mode = link_mode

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
                if self._link_mode() == "hardlink":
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


def _view_filename(asset: AssetRecord) -> str:
    timestamp = asset.capture_datetime.strftime("%Y%m%dT%H%M%S")
    original_stem = Path(sanitize_filename(asset.filename)).stem[:60]
    return f"{timestamp}_{asset.asset_id:08d}_{original_stem}{asset.local_path.suffix}"
