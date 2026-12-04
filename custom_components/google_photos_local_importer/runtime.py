"""Config-entry runtime and Home Assistant-facing operations."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_change

from .api import GooglePhotosPickerClient
from .const import (
    CONF_AUTO_EXPAND,
    CONF_CUSTOM_WINDOW_DAYS,
    CONF_DOWNLOAD_CONCURRENCY,
    CONF_EXACT_YEARS_AGO,
    CONF_FALLBACK_MODE,
    CONF_HISTORY_MODE,
    CONF_IMPORT_DESTINATION,
    CONF_MAX_WINDOW_DAYS,
    CONF_MINIMUM_PHOTOS,
    CONF_SCREENSAVER_COLLECTION,
    CONF_YEAR_FILTER,
    DAILY_REFRESH_HOUR,
    DAILY_REFRESH_MINUTE,
    DEFAULT_COLLECTION,
    DEFAULT_OPTIONS,
)
from .database import LibraryDatabase
from .history import HistoryEngine, parse_exact_years
from .importer import ImportManager
from .models import HistoryOptions, HistorySelection, MediaKind
from .storage import MediaStorage, sanitize_slug

_LOGGER = logging.getLogger(__name__)


class ImporterRuntime:
    """Own shared services and cached entity state for one config entry."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        api: GooglePhotosPickerClient,
        storage: MediaStorage,
        *,
        download_concurrency: int,
    ) -> None:
        """Initialize a runtime."""
        self.hass = hass
        self.entry = entry
        self.storage = storage
        self.database = LibraryDatabase(hass, storage.database_path)
        self.history = HistoryEngine(self.database)
        self.importer = ImportManager(
            hass,
            api,
            self.database,
            storage,
            concurrency=download_concurrency,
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
        self.history_selection: HistorySelection | None = None
        self.collections: tuple[str, ...] = ()
        self._listeners: set[Callable[[], None]] = set()
        self._history_lock = asyncio.Lock()
        self._unsub_daily: Callable[[], None] | None = None

    async def async_setup(self) -> None:
        """Prepare storage, persistence, views, scheduler, and resume work."""
        await self.storage.async_prepare()
        await self.database.async_open()
        await self.storage.async_cleanup_staging()
        await self.async_reload_collections()
        await self.async_rebuild_all_views(refresh_history=False)
        await self.async_refresh_history()
        await self.importer.async_restore()
        self._unsub_daily = async_track_time_change(
            self.hass,
            self._async_daily_refresh,
            hour=DAILY_REFRESH_HOUR,
            minute=DAILY_REFRESH_MINUTE,
            second=0,
        )

    async def async_unload(self) -> None:
        """Stop tasks and close the SQLite connection."""
        if self._unsub_daily is not None:
            self._unsub_daily()
            self._unsub_daily = None
        await self.importer.async_shutdown()
        await self.database.async_close()

    @callback
    def async_add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Register a runtime update listener."""
        self._listeners.add(listener)

        @callback
        def remove_listener() -> None:
            self._listeners.discard(listener)

        return remove_listener

    async def async_reload_collections(self) -> None:
        """Refresh collection names from SQLite."""
        rows = await self.database.async_list_collections()
        self.collections = tuple(str(row["name"]) for row in rows)
        self._notify()

    async def async_after_import(self, destination: str) -> None:
        """Refresh materialized output and sensors after an import."""
        slug = await self.database.async_collection_slug(destination)
        assets = await self.database.async_assets_for_collection(destination)
        await self.storage.async_rebuild_collection(slug, assets)
        if destination == self._screensaver_collection():
            await self.async_refresh_screensaver_view()
        await self.async_refresh_history()
        await self.async_refresh_stats()

    async def async_refresh_stats(self) -> None:
        """Refresh count/size sensors from indexed data."""
        self.library_stats = await self.database.async_library_stats()
        self._notify()

    async def async_refresh_history(self, today: Any | None = None) -> None:
        """Recompute the seasonal view using the HA timezone."""
        async with self._history_lock:
            if today is None:
                today = datetime.now(ZoneInfo(self.hass.config.time_zone)).date()
            selection = await self.history.async_select(today, self._history_options())
            assets = await self.database.async_assets_by_ids(selection.asset_ids)
            await self.storage.async_rebuild_view(Path("on-this-week"), assets)
            await self.database.async_save_view_generation(
                "on-this-week",
                today.isoformat(),
                selection.asset_ids,
            )
            self.history_selection = selection
            await self.async_refresh_stats()
            await self.async_refresh_album_slideshow()
            self._notify()

    async def async_rebuild_all_views(self, *, refresh_history: bool = True) -> None:
        """Rebuild every collection view from SQLite."""
        rows = await self.database.async_list_collections()
        for row in rows:
            name = str(row["name"])
            assets = await self.database.async_assets_for_collection(name)
            await self.storage.async_rebuild_collection(str(row["slug"]), assets)
        await self.async_refresh_screensaver_view()
        if refresh_history:
            await self.async_refresh_history()
        else:
            await self.async_refresh_stats()

    async def async_create_collection(self, name: str) -> None:
        """Create one curated collection."""
        cleaned = " ".join(name.split()).strip()
        if not cleaned or len(cleaned) > 64:
            raise ValueError("Collection names must contain 1 to 64 characters")
        slug = sanitize_slug(cleaned)
        await self.database.async_create_collection(cleaned, slug)
        await self.storage.async_rebuild_collection(slug, [])
        await self.async_reload_collections()

    async def async_delete_collection(self, name: str) -> None:
        """Delete a custom collection and any now-unreferenced assets."""
        slug = await self.database.async_delete_collection(name)
        await self._async_remove_collection_views(slug)
        await self._async_purge_orphans()
        await self.async_reload_collections()
        selected = str(self.entry.options.get(CONF_IMPORT_DESTINATION, ""))
        selected_screensaver = str(
            self.entry.options.get(CONF_SCREENSAVER_COLLECTION, "")
        )
        if selected.casefold() == name.casefold():
            await self.async_set_option(CONF_IMPORT_DESTINATION, DEFAULT_COLLECTION)
        if selected_screensaver.casefold() == name.casefold():
            await self.async_set_option(CONF_SCREENSAVER_COLLECTION, DEFAULT_COLLECTION)
        await self.async_refresh_history()

    async def async_clear_collection(self, name: str) -> None:
        """Clear a collection and delete only assets left without membership."""
        slug = await self.database.async_clear_collection(name)
        await self.storage.async_rebuild_collection(slug, [])
        if name == self._screensaver_collection():
            await self.async_refresh_screensaver_view()
        await self._async_purge_orphans()
        await self.async_refresh_history()

    async def async_set_option(self, key: str, value: Any) -> None:
        """Persist one entity-controlled config-entry option."""
        options = {**self.entry.options, key: value}
        self.hass.config_entries.async_update_entry(self.entry, options=options)
        if key == CONF_SCREENSAVER_COLLECTION:
            await self.async_refresh_screensaver_view()
            self._notify()

    async def async_options_updated(self) -> None:
        """Apply changed options without tearing down an active import."""
        values = {**DEFAULT_OPTIONS, **self.entry.options}
        self.importer.set_concurrency(int(values[CONF_DOWNLOAD_CONCURRENCY]))
        await self.async_refresh_screensaver_view()
        await self.async_refresh_history()
        self._notify()

    async def async_refresh_album_slideshow(self) -> None:
        """Press explicitly configured Album Slideshow refresh buttons."""
        raw = str(self.entry.options.get("album_slideshow_entry_ids", ""))
        entity_ids = [part.strip() for part in raw.split(",") if part.strip()]
        for entity_id in entity_ids:
            if not entity_id.startswith("button."):
                _LOGGER.warning(
                    "Ignoring non-button Album Slideshow entity: %s", entity_id
                )
                continue
            try:
                await self.hass.services.async_call(
                    "button",
                    "press",
                    {"entity_id": entity_id},
                    blocking=True,
                )
            except Exception:
                _LOGGER.warning(
                    "Could not refresh Album Slideshow button %s", entity_id
                )

    async def async_delete_all_local_data(self) -> None:
        """Erase indexed media only after the explicit destructive action."""
        paths = await self.database.async_delete_all_data()
        for path in paths:
            await self.storage.async_discard(path)
        await self.async_rebuild_all_views()

    async def async_refresh_screensaver_view(self) -> None:
        """Materialize the selected photo collection for WallPanel."""
        collection = self._screensaver_collection()
        assets = await self.database.async_assets_for_collection(collection)
        photos = [
            asset
            for asset in assets
            if asset.kind is MediaKind.PHOTO and asset.renderable
        ]
        await self.storage.async_rebuild_view(Path("screensaver"), photos)

    def _screensaver_collection(self) -> str:
        """Return a valid configured screensaver collection."""
        selected = str(
            self.entry.options.get(
                CONF_SCREENSAVER_COLLECTION,
                DEFAULT_OPTIONS[CONF_SCREENSAVER_COLLECTION],
            )
        )
        if selected in self.collections:
            return selected
        if DEFAULT_COLLECTION in self.collections:
            return DEFAULT_COLLECTION
        return self.collections[0] if self.collections else DEFAULT_COLLECTION

    async def _async_purge_orphans(self) -> None:
        orphans = await self.database.async_purge_orphans()
        for asset in orphans:
            await self.storage.async_discard(asset.local_path)
        await self.async_refresh_stats()

    async def _async_remove_collection_views(self, slug: str) -> None:
        await self.storage.async_remove_view(Path(slug))
        await self.storage.async_remove_view(Path("videos") / slug)
        await self.storage.async_remove_view(Path("unsupported") / slug)

    async def _async_daily_refresh(self, _now: datetime) -> None:
        try:
            await self.async_refresh_history()
        except Exception:
            _LOGGER.exception("Daily On This Week refresh failed")

    def _history_options(self) -> HistoryOptions:
        values = {**DEFAULT_OPTIONS, **self.entry.options}
        return HistoryOptions(
            mode=str(values[CONF_HISTORY_MODE]),
            custom_window_days=int(values[CONF_CUSTOM_WINDOW_DAYS]),
            minimum_photos=int(values[CONF_MINIMUM_PHOTOS]),
            max_window_days=int(values[CONF_MAX_WINDOW_DAYS]),
            auto_expand=bool(values[CONF_AUTO_EXPAND]),
            year_filter=str(values[CONF_YEAR_FILTER]),
            exact_years_ago=parse_exact_years(str(values[CONF_EXACT_YEARS_AGO])),
            fallback_mode=str(values[CONF_FALLBACK_MODE]),
        )

    @callback
    def _notify(self) -> None:
        for listener in self._listeners:
            listener()
