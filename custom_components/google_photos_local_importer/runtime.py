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
        assets = await self.database.async_all_assets()
        await self.storage.async_rebuild_output([], previous_assets=assets)
        paths = await self.database.async_delete_all_data()
        for path in paths:
            await self.storage.async_discard(path)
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
        paths_to_remove = {target}
        if asset is not None:
            paths_to_remove.add(self.storage.photo_view_path(asset))
            for path in paths_to_remove:
                await self.hass.async_add_executor_job(
                    _remove_gallery_file, path, self.storage.root
                )
            local_path = await self.database.async_delete_asset(asset.asset_id)
            if local_path is None:
                raise RuntimeError("Photo index changed while deleting")
            await self.storage.async_discard(local_path)
        else:
            await self.hass.async_add_executor_job(
                _remove_gallery_file, target, self.storage.root
            )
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


def _remove_gallery_file(path: Path, root: Path) -> None:
    """Unlink a gallery image without following a symlink outside the library."""
    try:
        resolved = path.resolve(strict=True)
    except OSError, RuntimeError, ValueError:
        return
    if not resolved.is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError("Photo path is outside the configured library")
    path.unlink()
