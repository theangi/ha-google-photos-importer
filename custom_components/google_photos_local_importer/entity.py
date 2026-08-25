"""Shared entity base."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, NAME
from .runtime import ImporterRuntime


class ImporterEntity(Entity):
    """Base entity attached to the single integration service device."""

    _attr_has_entity_name = True

    def __init__(self, runtime: ImporterRuntime, key: str) -> None:
        """Initialize common entity identity."""
        self.runtime = runtime
        self._attr_unique_id = f"{runtime.entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, runtime.entry.entry_id)},
            entry_type=DeviceEntryType.SERVICE,
            manufacturer="Google / local Home Assistant storage",
            model="Photos Picker local library",
            name=NAME,
        )
        suggested = getattr(type(self), "_attr_suggested_object_id", None)
        platform_domain = type(self).__module__.rsplit(".", maxsplit=1)[-1]
        if isinstance(suggested, str):
            self.suggest_entity_id(platform_domain, suggested)

    def suggest_entity_id(self, platform_domain: str, object_id: str) -> None:
        """Suggest the stable public entity ID promised by this integration."""
        self.entity_id = f"{platform_domain}.{object_id}"

    async def async_added_to_hass(self) -> None:
        """Subscribe to both library and importer updates."""
        await super().async_added_to_hass()
        self.async_on_remove(self.runtime.async_add_listener(self.async_write_ha_state))
        self.async_on_remove(
            self.runtime.importer.async_add_listener(self.async_write_ha_state)
        )
