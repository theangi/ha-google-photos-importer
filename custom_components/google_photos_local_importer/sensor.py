"""Import status and local library sensors."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import UnitOfInformation
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ImporterConfigEntry
from .const import ImportState
from .entity import ImporterEntity
from .runtime import ImporterRuntime


async def async_setup_entry(
    _hass: HomeAssistant,
    entry: ImporterConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add all read-only sensors."""
    runtime = entry.runtime_data
    async_add_entities(
        [
            ImportStatusSensor(runtime),
            LibraryStatSensor(
                runtime,
                "local_photo_count",
                "photos",
                "google_photos_local_photo_count",
                "mdi:image-multiple",
            ),
            LibraryStatSensor(
                runtime,
                "local_video_count",
                "videos",
                "google_photos_local_video_count",
                "mdi:video",
            ),
            StorageSizeSensor(runtime),
        ]
    )


class ImportStatusSensor(ImporterEntity, SensorEntity):
    """Expose durable workflow state and the short-lived Picker link."""

    _attr_translation_key = "import_status"
    _attr_suggested_object_id = "google_photos_import_status"
    _attr_icon = "mdi:cloud-download"

    def __init__(self, runtime: ImporterRuntime) -> None:
        super().__init__(runtime, "import_status")

    @property
    def native_value(self) -> str:
        """Return the current importer state."""
        return self.runtime.importer.status.state.value

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return small status metadata, never file paths or tokens."""
        status = self.runtime.importer.status
        return {
            "message": self._status_message(),
            "picker_uri": status.picker_uri,
            "expires_at": (
                status.expires_at.isoformat() if status.expires_at else None
            ),
            "progress": round(status.progress, 1),
            "current": status.current,
            "total": status.total,
            "last_error": status.last_error,
            "last_imported": status.last_summary.imported,
            "last_already_present": status.last_summary.deduplicated,
            "last_skipped": status.last_summary.skipped,
            "last_failed": status.last_summary.failed,
        }

    def _status_message(self) -> str:
        status = self.runtime.importer.status
        if status.state is ImportState.WAITING_FOR_SELECTION:
            return "Select photos in Google Photos and press Done."
        if status.state is ImportState.DOWNLOADING:
            return (
                f"Importing {status.current} of {status.total} items. "
                "This may take a few minutes."
            )
        if status.state is ImportState.FINALIZING:
            return "Finalizing local files. Please wait a moment."
        if status.state in (ImportState.COMPLETED, ImportState.PARTIAL):
            summary = status.last_summary
            return (
                f"Imported {summary.imported}, already present "
                f"{summary.deduplicated}, skipped {summary.skipped}, "
                f"failed {summary.failed}."
            )
        if status.state is ImportState.EXPIRED:
            return "The selection expired. Start a new import."
        if status.state is ImportState.LOGIN_REQUIRED:
            return "Reconnect Google in Home Assistant, then try again."
        if status.state is ImportState.ERROR:
            return "Import failed. Check the error and storage path, then retry."
        return status.state.value.replace("_", " ").capitalize()


class LibraryStatSensor(ImporterEntity, SensorEntity):
    """One database-backed library counter."""

    _attr_state_class = SensorStateClass.TOTAL

    def __init__(
        self,
        runtime: ImporterRuntime,
        key: str,
        stat_key: str,
        object_id: str,
        icon: str,
    ) -> None:
        super().__init__(runtime, key)
        self._stat_key = stat_key
        self._attr_translation_key = key
        self._attr_suggested_object_id = object_id
        self._attr_icon = icon
        self.suggest_entity_id("sensor", object_id)

    @property
    def native_value(self) -> int:
        """Return an indexed total."""
        return self.runtime.library_stats[self._stat_key]


class StorageSizeSensor(ImporterEntity, SensorEntity):
    """Total storage size in decimal megabytes from SQLite."""

    _attr_translation_key = "local_storage_size"
    _attr_suggested_object_id = "google_photos_local_storage_size"
    _attr_device_class = SensorDeviceClass.DATA_SIZE
    _attr_native_unit_of_measurement = UnitOfInformation.MEGABYTES
    _attr_suggested_display_precision = 1
    _attr_state_class = SensorStateClass.TOTAL

    def __init__(self, runtime: ImporterRuntime) -> None:
        super().__init__(runtime, "local_storage_size")

    @property
    def native_value(self) -> float:
        """Return total indexed bytes converted to decimal megabytes."""
        return round(self.runtime.library_stats["bytes"] / 1_000_000, 1)
