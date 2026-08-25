"""Boolean history controls."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ImporterConfigEntry
from .const import (
    CONF_AUTO_EXPAND,
    CONF_INCLUDE_CURRENT_YEAR,
    DEFAULT_OPTIONS,
)
from .entity import ImporterEntity
from .runtime import ImporterRuntime


async def async_setup_entry(
    _hass: HomeAssistant,
    entry: ImporterConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add boolean controls."""
    runtime = entry.runtime_data
    async_add_entities(
        [
            OptionSwitch(
                runtime,
                "history_auto_expand",
                CONF_AUTO_EXPAND,
                "photo_frame_history_auto_expand",
                "mdi:arrow-expand-all",
            ),
            OptionSwitch(
                runtime,
                "history_include_current_year",
                CONF_INCLUDE_CURRENT_YEAR,
                "photo_frame_history_include_current_year",
                "mdi:calendar-today",
            ),
        ]
    )


class OptionSwitch(ImporterEntity, SwitchEntity):
    """Boolean config-entry option switch."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self,
        runtime: ImporterRuntime,
        key: str,
        option_key: str,
        object_id: str,
        icon: str,
    ) -> None:
        super().__init__(runtime, key)
        self._option_key = option_key
        self._attr_translation_key = key
        self._attr_suggested_object_id = object_id
        self._attr_icon = icon
        self.suggest_entity_id("switch", object_id)

    @property
    def is_on(self) -> bool:
        """Return current boolean option."""
        return bool(
            self.runtime.entry.options.get(
                self._option_key, DEFAULT_OPTIONS[self._option_key]
            )
        )

    async def async_turn_on(self, **_kwargs: Any) -> None:
        """Enable the option."""
        await self.runtime.async_set_option(self._option_key, True)

    async def async_turn_off(self, **_kwargs: Any) -> None:
        """Disable the option."""
        await self.runtime.async_set_option(self._option_key, False)
