"""Manual import and refresh buttons."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ImporterConfigEntry
from .entity import ImporterEntity
from .models import AuthenticationError
from .runtime import ImporterRuntime


async def async_setup_entry(
    _hass: HomeAssistant,
    entry: ImporterConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add integration buttons."""
    async_add_entities(
        [
            ImportMediaButton(entry.runtime_data),
            CancelImportButton(entry.runtime_data),
        ]
    )


class ImportMediaButton(ImporterEntity, ButtonEntity):
    """Create a new Google Photos Picker session."""

    _attr_translation_key = "import_media"
    _attr_suggested_object_id = "google_photos_import"
    _attr_icon = "mdi:google-photos"

    def __init__(self, runtime: ImporterRuntime) -> None:
        super().__init__(runtime, "import_media")

    @property
    def available(self) -> bool:
        """Prevent accidental overlapping imports."""
        return not self.runtime.importer.active

    async def async_press(self) -> None:
        """Start an import and publish the link via notification/status sensor."""
        try:
            await self.runtime.importer.async_start()
        except AuthenticationError:
            # Home Assistant has already started the config-entry reauth flow.
            # Keep the login-required state without showing a button error.
            return


class CancelImportButton(ImporterEntity, ButtonEntity):
    """Cancel a Picker wait or active download batch."""

    _attr_translation_key = "cancel_import"
    _attr_suggested_object_id = "google_photos_cancel_import"
    _attr_icon = "mdi:cancel"

    def __init__(self, runtime: ImporterRuntime) -> None:
        super().__init__(runtime, "cancel_import")

    @property
    def available(self) -> bool:
        """Expose cancellation only while work is active."""
        return self.runtime.importer.active

    async def async_press(self) -> None:
        """Cancel the active workflow."""
        await self.runtime.importer.async_cancel()
