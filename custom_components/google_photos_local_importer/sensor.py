"""Import, library, and On This Week sensors."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfInformation, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ImporterConfigEntry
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
            LastImportSensor(runtime),
            LastImportCountSensor(runtime),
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
            HistoryCountSensor(runtime),
            HistoryYearsSensor(runtime),
            HistoryWindowSensor(runtime),
        ]
    )


class ImportStatusSensor(ImporterEntity, SensorEntity):
    """Expose durable workflow state and the short-lived Picker link."""

    _attr_translation_key = "import_status"
    _attr_suggested_object_id = "google_photos_import_status"
    _attr_icon = "mdi:cloud-download"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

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
            "picker_uri": status.picker_uri,
            "expires_at": (
                status.expires_at.isoformat() if status.expires_at else None
            ),
            "destination": status.destination,
            "progress": round(status.progress, 1),
            "current": status.current,
            "total": status.total,
            "last_error": status.last_error,
        }


class LastImportSensor(ImporterEntity, SensorEntity):
    """Timestamp of the latest terminal import."""

    _attr_translation_key = "last_import"
    _attr_suggested_object_id = "google_photos_last_import"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, runtime: ImporterRuntime) -> None:
        super().__init__(runtime, "last_import")

    @property
    def native_value(self) -> datetime | None:
        """Return the last terminal import timestamp."""
        return self.runtime.importer.status.last_import_at


class LastImportCountSensor(ImporterEntity, SensorEntity):
    """Count successfully indexed by the latest import."""

    _attr_translation_key = "last_import_count"
    _attr_suggested_object_id = "google_photos_last_import_count"
    _attr_icon = "mdi:counter"

    def __init__(self, runtime: ImporterRuntime) -> None:
        super().__init__(runtime, "last_import_count")

    @property
    def native_value(self) -> int:
        """Return imported plus deduplicated selected assets."""
        summary = self.runtime.importer.status.last_summary
        return summary.imported + summary.deduplicated

    @property
    def extra_state_attributes(self) -> dict[str, int]:
        """Return compact latest-import counters."""
        summary = self.runtime.importer.status.last_summary
        return {
            "selected": summary.selected,
            "imported": summary.imported,
            "deduplicated": summary.deduplicated,
            "failed": summary.failed,
            "photos": summary.photos,
            "videos": summary.videos,
        }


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


class HistoryCountSensor(ImporterEntity, SensorEntity):
    """Count of current seasonal plus fallback photos."""

    _attr_translation_key = "on_this_week_count"
    _attr_suggested_object_id = "photo_frame_on_this_week_count"
    _attr_icon = "mdi:image-filter-hdr"

    def __init__(self, runtime: ImporterRuntime) -> None:
        super().__init__(runtime, "on_this_week_count")

    @property
    def native_value(self) -> int:
        """Return current materialized view size."""
        selection = self.runtime.history_selection
        return len(selection.asset_ids) if selection else 0

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return only compact selection provenance."""
        selection = self.runtime.history_selection
        if selection is None:
            return {}
        return {
            "historical_count": selection.historical_count,
            "fallback_count": selection.fallback_count,
            "years": list(selection.years),
            "window_start": selection.window_start.strftime("%m-%d"),
            "window_end": selection.window_end.strftime("%m-%d"),
            "effective_window_days": selection.effective_window_days,
            "mode": selection.mode,
        }


class HistoryYearsSensor(ImporterEntity, SensorEntity):
    """Number and list of historical years represented."""

    _attr_translation_key = "on_this_week_years"
    _attr_suggested_object_id = "photo_frame_on_this_week_years"
    _attr_icon = "mdi:calendar-multiple"

    def __init__(self, runtime: ImporterRuntime) -> None:
        super().__init__(runtime, "on_this_week_years")

    @property
    def native_value(self) -> int:
        """Return number of represented historical years."""
        selection = self.runtime.history_selection
        return len(selection.years) if selection else 0

    @property
    def extra_state_attributes(self) -> dict[str, list[int]]:
        """Return the actual year list."""
        selection = self.runtime.history_selection
        return {"years": list(selection.years) if selection else []}


class HistoryWindowSensor(ImporterEntity, SensorEntity):
    """Effective rolling half-window after optional expansion."""

    _attr_translation_key = "on_this_week_window"
    _attr_suggested_object_id = "photo_frame_on_this_week_window"
    _attr_icon = "mdi:calendar-range"
    _attr_native_unit_of_measurement = UnitOfTime.DAYS

    def __init__(self, runtime: ImporterRuntime) -> None:
        super().__init__(runtime, "on_this_week_window")

    @property
    def native_value(self) -> int:
        """Return the effective plus/minus day count."""
        selection = self.runtime.history_selection
        return selection.effective_window_days if selection else 0

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return human-readable window boundaries."""
        selection = self.runtime.history_selection
        if selection is None:
            return {}
        return {
            "window_start": selection.window_start.strftime("%m-%d"),
            "window_end": selection.window_end.strftime("%m-%d"),
            "base_window_days": selection.base_window_days,
            "mode": selection.mode,
        }
