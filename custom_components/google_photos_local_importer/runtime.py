"""Config-entry runtime for the local photo importer."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback

from .api import GooglePhotosPickerClient
from .const import (
    CONF_DOWNLOAD_CONCURRENCY,
    CONF_MEDIA_TYPES,
    DEFAULT_MEDIA_TYPES,
    DEFAULT_OPTIONS,
    MediaKind,
)
from .database import LibraryDatabase
from .importer import ImportManager
from .models import ImportAlreadyRunningError
from .storage import MediaStorage

_IMAGE_EXTENSIONS = frozenset(
    {".avif", ".bmp", ".gif", ".jpeg", ".jpg", ".png", ".webp"}
)


class ImporterRuntime:
    """Own the import task, its local index, and status listeners."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        api: GooglePhotosPickerClient,
        storage: MediaStorage,
        *,
        download_concurrency: int,
    ) -> None:
        self.hass = hass
        self.entry = entry
        self.storage = storage
        self.database = LibraryDatabase(hass, storage.database_path)
        media_types = str(entry.options.get(CONF_MEDIA_TYPES, DEFAULT_MEDIA_TYPES))
        self.importer = ImportManager(
            hass,
            api,
            self.database,
            storage,
            concurrency=download_concurrency,
            include_videos=media_types == "photos_and_videos",
            after_import=self.async_after_import,
            on_auth_failure=lambda: entry.async_start_reauth(hass),
        )
        self.library_stats: dict[str, int] = {
            "assets": 0,
            "bytes": 0,
            "photos": 0,
            "videos": 0,
            "unsupported_photos": 0,
        }
        self._listeners: set[Callable[[], None]] = set()

    async def async_setup(self) -> None:
        """Prepare local storage and restore the active import if possible."""
        await self.storage.async_prepare()
        await self.database.async_open()
        await self.storage.async_cleanup_staging()
        await self.async_rebuild_all_views()
        await self.importer.async_restore()

    async def async_unload(self) -> None:
        """Stop background work and close the local index."""
        await self.importer.async_shutdown()
        await self.database.async_close()

    @callback
    def async_add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.add(listener)

        @callback
        def remove_listener() -> None:
            self._listeners.discard(listener)

        return remove_listener

    async def async_after_import(self) -> None:
        """Refresh the local output and library counters."""
        assets = await self.database.async_all_assets()
        await self.storage.async_rebuild_output(assets)
        await self.async_refresh_stats()

    async def async_refresh_stats(self) -> None:
        self.library_stats = await self.database.async_library_stats()
        self._notify()

    async def async_rebuild_all_views(self) -> None:
        """Rebuild the one importer output from the local index."""
        assets = await self.database.async_all_assets()
        await self.storage.async_rebuild_output(assets)
        await self.async_refresh_stats()

    async def async_delete_all_local_data(self) -> None:
        """Erase indexed local media after an explicit service confirmation."""
        if self.importer.active:
            raise ImportAlreadyRunningError(
                "Wait for the current import to finish before deleting the library"
            )
        assets = await self.database.async_all_assets()
        await self.storage.async_rebuild_output([], previous_assets=assets)
        paths = [asset.local_path for asset in assets]
        for path in paths:
            await self.storage.async_discard(path)
        await self.database.async_delete_all_data()
        await self.async_refresh_stats()

    async def async_delete_photo(self, relative_path: PurePosixPath) -> bool:
        """Remove one selected photo from the output, index, and asset store."""
        if self.importer.active:
            raise ImportAlreadyRunningError(
                "Wait for the current import to finish before deleting"
            )
        if (
            relative_path.is_absolute()
            or any(
                part in {"", ".", ".."} or part.startswith(".")
                for part in relative_path.parts
            )
            or relative_path.as_posix() != str(relative_path)
        ):
            raise ValueError("Invalid photo path")
        target = self.storage.root.joinpath(*relative_path.parts)
        try:
            resolved = target.resolve(strict=True)
        except OSError, RuntimeError, ValueError:
            return False
        if (
            not resolved.is_relative_to(self.storage.root.resolve())
            or not target.is_file()
        ):
            return False
        assets = await self.database.async_all_assets()
        asset = next(
            (
                item
                for item in assets
                if item.kind is MediaKind.PHOTO
                and (
                    self.storage.photo_view_path(item) == target
                    or _same_file(target, item.local_path)
                )
            ),
            None,
        )
        legacy_path = relative_path.parts[0] in {"photos", "assets", "views"}
        if asset is None and not legacy_path:
            return False
        paths_to_remove = await self.hass.async_add_executor_job(
            _find_photo_aliases, self.storage.root, target
        )
        paths_to_remove.add(target)
        if asset is not None:
            paths_to_remove.add(self.storage.photo_view_path(asset))
            paths_to_remove.discard(asset.local_path)
        for path in paths_to_remove:
            await self.hass.async_add_executor_job(
                _remove_gallery_file, path, self.storage.root
            )
        if asset is not None:
            local_path = await self.database.async_delete_asset(asset.asset_id)
            if local_path is None:
                raise RuntimeError("Photo index changed while deleting")
            await self.storage.async_discard(local_path)
        await self.async_refresh_stats()
        return True

    async def async_options_updated(self) -> None:
        """Apply importer settings that do not require a reload."""
        values: dict[str, Any] = {**DEFAULT_OPTIONS, **self.entry.options}
        self.importer.set_concurrency(int(values[CONF_DOWNLOAD_CONCURRENCY]))
        self.importer.set_include_videos(
            str(values[CONF_MEDIA_TYPES]) == "photos_and_videos"
        )
        self._notify()

    @callback
    def _notify(self) -> None:
        for listener in self._listeners:
            listener()


def _same_file(left: Path, right: Path) -> bool:
    """Return whether two existing paths refer to the same local file."""
    try:
        return os.path.samefile(left, right)
    except OSError:
        return False


def _find_photo_aliases(root: Path, target: Path) -> set[Path]:
    """Find every visible or managed image path sharing the selected file."""
    try:
        target_stat = target.stat()
    except OSError:
        return set()
    identity = (target_stat.st_dev, target_stat.st_ino)
    aliases: set[Path] = set()
    for path in root.rglob("*"):
        if path.suffix.lower() not in _IMAGE_EXTENSIONS or not path.is_file():
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        if (stat.st_dev, stat.st_ino) == identity:
            aliases.add(path)
    return aliases


def _remove_gallery_file(path: Path, root: Path) -> None:
    """Unlink a gallery image without following a symlink outside the library."""
    if path.is_symlink():
        resolved = path.resolve(strict=False)
        if resolved.is_relative_to(root.resolve()):
            path.unlink(missing_ok=True)
        return
    try:
        resolved = path.resolve(strict=True)
    except OSError, RuntimeError, ValueError:
        return
    if not resolved.is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError("Photo path is outside the configured library")
    path.unlink()
