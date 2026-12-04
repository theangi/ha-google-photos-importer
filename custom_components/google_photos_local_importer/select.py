"""Destination and history-mode selects."""

from __future__ import annotations

from collections.abc import Iterable

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ImporterConfigEntry
from .const import (
    CONF_FALLBACK_MODE,
    CONF_HISTORY_MODE,
    CONF_IMPORT_DESTINATION,
    CONF_SCREENSAVER_COLLECTION,
    CONF_YEAR_FILTER,
    DEFAULT_COLLECTION,
    DEFAULT_OPTIONS,
    FallbackMode,
    HistoryMode,
    YearFilter,
)
from .entity import ImporterEntity
from .runtime import ImporterRuntime


async def async_setup_entry(
    _hass: HomeAssistant,
    entry: ImporterConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add all select controls."""
    runtime = entry.runtime_data
    async_add_entities(
        [
            ImportDestinationSelect(runtime),
            ScreensaverCollectionSelect(runtime),
            OptionSelect(
                runtime,
                "history_mode",
                CONF_HISTORY_MODE,
                [item.value for item in HistoryMode],
                "photo_frame_history_mode",
                "mdi:calendar-range",
            ),
            OptionSelect(
                runtime,
                "year_filter",
                CONF_YEAR_FILTER,
                [item.value for item in YearFilter],
                "photo_frame_history_year_filter",
                "mdi:calendar-filter",
            ),
            OptionSelect(
                runtime,
                "fallback_mode",
                CONF_FALLBACK_MODE,
                [item.value for item in FallbackMode],
                "photo_frame_history_fallback_mode",
                "mdi:image-sync",
            ),
        ]
    )


class ImportDestinationSelect(ImporterEntity, SelectEntity):
    """Choose the collection for the next explicit import."""

    _attr_translation_key = "import_destination"
    _attr_suggested_object_id = "google_photos_import_destination"
    _attr_icon = "mdi:folder-image"

    def __init__(self, runtime: ImporterRuntime) -> None:
        super().__init__(runtime, "import_destination")

    @property
    def options(self) -> list[str]:
        """Return current SQLite-backed collection names."""
        return list(self.runtime.collections)

    @property
    def current_option(self) -> str | None:
        """Return the selected destination, repairing a deleted custom one."""
        selected = str(
            self.runtime.entry.options.get(
                CONF_IMPORT_DESTINATION,
                DEFAULT_OPTIONS[CONF_IMPORT_DESTINATION],
            )
        )
        if selected in self.runtime.collections:
            return selected
        if DEFAULT_COLLECTION in self.runtime.collections:
            return DEFAULT_COLLECTION
        return self.runtime.collections[0] if self.runtime.collections else None

    async def async_select_option(self, option: str) -> None:
        """Persist the destination."""
        if option not in self.runtime.collections:
            raise ValueError(f"Unknown collection: {option}")
        await self.runtime.async_set_option(CONF_IMPORT_DESTINATION, option)


class ScreensaverCollectionSelect(ImporterEntity, SelectEntity):
    """Choose the local collection materialized for WallPanel."""

    _attr_translation_key = "screensaver_collection"
    _attr_suggested_object_id = "photo_frame_screensaver_collection"
    _attr_icon = "mdi:image-filter"

    def __init__(self, runtime: ImporterRuntime) -> None:
        super().__init__(runtime, "screensaver_collection")

    @property
    def options(self) -> list[str]:
        """Return current SQLite-backed collection names."""
        return list(self.runtime.collections)

    @property
    def current_option(self) -> str | None:
        """Return the active screensaver collection."""
        selected = str(
            self.runtime.entry.options.get(
                CONF_SCREENSAVER_COLLECTION,
                DEFAULT_OPTIONS[CONF_SCREENSAVER_COLLECTION],
            )
        )
        if selected in self.runtime.collections:
            return selected
        if DEFAULT_COLLECTION in self.runtime.collections:
            return DEFAULT_COLLECTION
        return self.runtime.collections[0] if self.runtime.collections else None

    async def async_select_option(self, option: str) -> None:
        """Select and immediately materialize the WallPanel view."""
        if option not in self.runtime.collections:
            raise ValueError(f"Unknown collection: {option}")
        await self.runtime.async_set_option(CONF_SCREENSAVER_COLLECTION, option)


class OptionSelect(ImporterEntity, SelectEntity):
    """Generic config-entry option select."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self,
        runtime: ImporterRuntime,
        key: str,
        option_key: str,
        options: Iterable[str],
        object_id: str,
        icon: str,
    ) -> None:
        super().__init__(runtime, key)
        self._option_key = option_key
        self._attr_options = list(options)
        self._attr_translation_key = key
        self._attr_suggested_object_id = object_id
        self._attr_icon = icon
        self.suggest_entity_id("select", object_id)

    @property
    def current_option(self) -> str:
        """Return the current option."""
        return str(
            self.runtime.entry.options.get(
                self._option_key, DEFAULT_OPTIONS[self._option_key]
            )
        )

    async def async_select_option(self, option: str) -> None:
        """Validate and persist one enum option."""
        if option not in self.options:
            raise ValueError(option)
        await self.runtime.async_set_option(self._option_key, option)
