"""Manual import and refresh buttons."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ImporterConfigEntry
from .const import CONF_IMPORT_DESTINATION, DEFAULT_COLLECTION, DEFAULT_OPTIONS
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
            RefreshHistoryButton(entry.runtime_data),
            RebuildViewsButton(entry.runtime_data),
            CancelImportButton(entry.runtime_data),
        ]
    )


class ImportMediaButton(ImporterEntity, ButtonEntity):
    """Create a Picker session for the selected destination."""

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
        destination = str(
            self.runtime.entry.options.get(
                CONF_IMPORT_DESTINATION,
                DEFAULT_OPTIONS[CONF_IMPORT_DESTINATION],
            )
        )
        if destination not in self.runtime.collections:
            destination = DEFAULT_COLLECTION
        try:
            await self.runtime.importer.async_start(destination)
        except AuthenticationError:
            # Home Assistant has already started the config-entry reauth flow.
            # Keep the login-required state without showing a button error.
            return


class RefreshHistoryButton(ImporterEntity, ButtonEntity):
    """Recompute the seasonal view now."""

    _attr_translation_key = "refresh_on_this_week"
    _attr_suggested_object_id = "google_photos_refresh_on_this_week"
    _attr_icon = "mdi:calendar-refresh"

    def __init__(self, runtime: ImporterRuntime) -> None:
        super().__init__(runtime, "refresh_on_this_week")

    async def async_press(self) -> None:
        """Refresh the indexed seasonal selection."""
        await self.runtime.async_refresh_history()


class RebuildViewsButton(ImporterEntity, ButtonEntity):
    """Re-materialize all collection folders."""

    _attr_translation_key = "rebuild_views"
    _attr_suggested_object_id = "google_photos_rebuild_views"
    _attr_icon = "mdi:folder-refresh"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, runtime: ImporterRuntime) -> None:
        super().__init__(runtime, "rebuild_views")

    async def async_press(self) -> None:
        """Rebuild all zero-copy views."""
        await self.runtime.async_rebuild_all_views()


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
