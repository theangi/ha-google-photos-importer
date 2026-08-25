"""Numeric history controls."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ImporterConfigEntry
from .const import (
    CONF_CUSTOM_WINDOW_DAYS,
    CONF_MAX_WINDOW_DAYS,
    CONF_MINIMUM_PHOTOS,
    DEFAULT_OPTIONS,
    MAX_CONFIGURABLE_WINDOW_DAYS,
)
from .entity import ImporterEntity
from .runtime import ImporterRuntime


async def async_setup_entry(
    _hass: HomeAssistant,
    entry: ImporterConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add numeric option controls."""
    runtime = entry.runtime_data
    async_add_entities(
        [
            OptionNumber(
                runtime,
                "history_window_days",
                CONF_CUSTOM_WINDOW_DAYS,
                0,
                MAX_CONFIGURABLE_WINDOW_DAYS,
                "photo_frame_history_window_days",
                "mdi:arrow-expand-horizontal",
            ),
            OptionNumber(
                runtime,
                "history_minimum_photos",
                CONF_MINIMUM_PHOTOS,
                0,
                500,
                "photo_frame_history_minimum_photos",
                "mdi:image-multiple",
            ),
            OptionNumber(
                runtime,
                "history_max_window_days",
                CONF_MAX_WINDOW_DAYS,
                0,
                MAX_CONFIGURABLE_WINDOW_DAYS,
                "photo_frame_history_max_window_days",
                "mdi:arrow-collapse-horizontal",
            ),
        ]
    )


class OptionNumber(ImporterEntity, NumberEntity):
    """Integer-valued config entry option."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX

    def __init__(
        self,
        runtime: ImporterRuntime,
        key: str,
        option_key: str,
        minimum: int,
        maximum: int,
        object_id: str,
        icon: str,
    ) -> None:
        super().__init__(runtime, key)
        self._option_key = option_key
        self._attr_native_min_value = minimum
        self._attr_native_max_value = maximum
        self._attr_suggested_object_id = object_id
        self._attr_translation_key = key
        self._attr_icon = icon
        self.suggest_entity_id("number", object_id)

    @property
    def native_value(self) -> float:
        """Return current integral option as a number."""
        return float(
            self.runtime.entry.options.get(
                self._option_key, DEFAULT_OPTIONS[self._option_key]
            )
        )

    async def async_set_native_value(self, value: float) -> None:
        """Persist a bounded integer."""
        bounded = int(value)
        if not self.native_min_value <= bounded <= self.native_max_value:
            raise ValueError(value)
        await self.runtime.async_set_option(self._option_key, bounded)
