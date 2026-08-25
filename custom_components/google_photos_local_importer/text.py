"""Exact-years history control."""

from __future__ import annotations

from homeassistant.components.text import TextEntity, TextMode
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ImporterConfigEntry
from .const import CONF_EXACT_YEARS_AGO, DEFAULT_OPTIONS
from .entity import ImporterEntity
from .history import parse_exact_years
from .runtime import ImporterRuntime


async def async_setup_entry(
    _hass: HomeAssistant,
    entry: ImporterConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add exact-year offsets control."""
    async_add_entities([ExactYearsText(entry.runtime_data)])


class ExactYearsText(ImporterEntity, TextEntity):
    """Comma-separated exact year offsets such as 1,3,5."""

    _attr_translation_key = "history_exact_years_ago"
    _attr_suggested_object_id = "photo_frame_history_exact_years_ago"
    _attr_icon = "mdi:calendar-clock"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = TextMode.TEXT
    _attr_native_min = 1
    _attr_native_max = 128
    _attr_pattern = r"\s*\d+(\s*[,;]\s*\d+)*\s*"

    def __init__(self, runtime: ImporterRuntime) -> None:
        super().__init__(runtime, "history_exact_years_ago")

    @property
    def native_value(self) -> str:
        """Return current year offsets."""
        return str(
            self.runtime.entry.options.get(
                CONF_EXACT_YEARS_AGO, DEFAULT_OPTIONS[CONF_EXACT_YEARS_AGO]
            )
        )

    async def async_set_value(self, value: str) -> None:
        """Validate, normalize, and persist year offsets."""
        years = parse_exact_years(value)
        await self.runtime.async_set_option(
            CONF_EXACT_YEARS_AGO, ",".join(str(year) for year in years)
        )
