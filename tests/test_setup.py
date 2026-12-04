"""Home Assistant config-entry, entities, and options-flow smoke tests."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EntityCategory, UnitOfInformation
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.google_photos_local_importer.const import (
    CONF_IMPORT_DESTINATION,
    CONF_MEDIA_DIR,
    CONF_ROOT_FOLDER,
    CONF_SCREENSAVER_COLLECTION,
    CONF_STORAGE_PATH,
    DEFAULT_OPTIONS,
    DOMAIN,
)


@pytest.mark.asyncio
async def test_entry_setup_creates_runtime_views_and_entities(
    hass, tmp_path: Path
) -> None:
    """A real HA entry loads every platform against current HA APIs."""
    hass.config.media_dirs = {"local": str(tmp_path)}
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Google Photos Local Importer",
        unique_id=DOMAIN,
        data={
            "auth_implementation": "fake",
            "token": {
                "access_token": "access",
                "refresh_token": "refresh",
                "expires_at": 9999999999,
            },
            CONF_MEDIA_DIR: "local",
            CONF_ROOT_FOLDER: "photo-frame",
        },
        options={**DEFAULT_OPTIONS, "include_current_year": True},
        version=1,
    )
    entry.add_to_hass(hass)

    registry = er.async_get(hass)
    legacy_unique_id = f"{entry.entry_id}_history_include_current_year"
    registry.async_get_or_create(
        "switch",
        DOMAIN,
        legacy_unique_id,
        config_entry=entry,
        entity_category=EntityCategory.CONFIG,
    )
    registry.async_get_or_create(
        "select",
        DOMAIN,
        f"{entry.entry_id}_import_destination",
        config_entry=entry,
        entity_category=EntityCategory.CONFIG,
        suggested_object_id="google_photos_import_destination",
    )
    storage_registry_entry = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{entry.entry_id}_local_storage_size",
        config_entry=entry,
        suggested_object_id="google_photos_local_storage_size",
        unit_of_measurement=UnitOfInformation.BYTES,
    )
    registry.async_update_entity_options(
        storage_registry_entry.entity_id,
        "sensor.private",
        {"suggested_unit_of_measurement": UnitOfInformation.BYTES},
    )

    with patch(
        "custom_components.google_photos_local_importer.async_get_config_entry_implementation",
        AsyncMock(return_value=object()),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert entry.version == 2
    assert "include_current_year" not in entry.options
    assert registry.async_get_entity_id("switch", DOMAIN, legacy_unique_id) is None
    assert entry.runtime_data.storage.database_path.exists()
    assert (tmp_path / "photo-frame" / "views" / "on-this-week").is_dir()

    entities = er.async_entries_for_config_entry(registry, entry.entry_id)
    platforms = {entity.domain for entity in entities}
    assert {"button", "number", "select", "sensor", "switch", "text"} <= platforms
    assert len(entities) >= 19
    entity_ids = {entity.entity_id for entity in entities}
    assert {
        "button.google_photos_import",
        "button.google_photos_refresh_on_this_week",
        "number.photo_frame_history_max_window_days",
        "number.photo_frame_history_minimum_photos",
        "number.photo_frame_history_window_days",
        "select.google_photos_import_destination",
        "select.photo_frame_screensaver_collection",
        "select.photo_frame_history_mode",
        "sensor.google_photos_import_status",
        "sensor.google_photos_local_photo_count",
        "sensor.photo_frame_on_this_week_count",
        "switch.photo_frame_history_auto_expand",
    } <= entity_ids

    destination = registry.async_get("select.google_photos_import_destination")
    assert destination is not None
    assert destination.entity_category is None

    storage_registry_entry = registry.async_get(
        "sensor.google_photos_local_storage_size"
    )
    assert storage_registry_entry is not None
    assert storage_registry_entry.unit_of_measurement != UnitOfInformation.BYTES
    assert "sensor.private" not in storage_registry_entry.options

    storage_state = hass.states.get("sensor.google_photos_local_storage_size")
    assert storage_state is not None
    assert (
        storage_state.attributes["unit_of_measurement"] == UnitOfInformation.MEGABYTES
    )
    runtime = entry.runtime_data
    runtime.library_stats["bytes"] = 1_500_000
    runtime._notify()
    await hass.async_block_till_done()
    updated_storage_state = hass.states.get("sensor.google_photos_local_storage_size")
    assert updated_storage_state is not None
    assert updated_storage_state.state == "1.5"

    options_result = await hass.config_entries.options.async_init(entry.entry_id)
    assert options_result["type"] is FlowResultType.MENU
    assert set(options_result["menu_options"]) == {
        "settings",
        "import_media",
        "github_updates",
    }

    await runtime.async_create_collection("viaggio breve")
    await runtime.async_set_option(CONF_IMPORT_DESTINATION, "viaggio breve")
    await runtime.async_set_option(CONF_SCREENSAVER_COLLECTION, "viaggio breve")
    assert (tmp_path / "photo-frame" / "views" / "screensaver").is_dir()
    await runtime.async_delete_collection("viaggio breve")
    assert entry.options[CONF_IMPORT_DESTINATION] == "normale"
    assert entry.options[CONF_SCREENSAVER_COLLECTION] == "normale"

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED


@pytest.mark.asyncio
async def test_config_flow_rejects_path_traversal(hass, tmp_path: Path) -> None:
    """Initial storage input cannot escape a Home Assistant media root."""
    hass.config.media_dirs = {"local": str(tmp_path)}
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": "user"},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_MEDIA_DIR: "local", CONF_ROOT_FOLDER: "../"},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_ROOT_FOLDER: "invalid_folder"}


@pytest.mark.asyncio
async def test_storage_path_option_switches_library_without_moving_files(
    hass, tmp_path: Path
) -> None:
    """The settings form defaults to the current library and reloads on change."""
    hass.config.media_dirs = {"local": str(tmp_path)}
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            "auth_implementation": "fake",
            "token": {"access_token": "access", "expires_at": 9999999999},
            CONF_MEDIA_DIR: "local",
            CONF_ROOT_FOLDER: "photo-frame",
        },
        options=DEFAULT_OPTIONS,
        version=2,
    )
    entry.add_to_hass(hass)
    with patch(
        "custom_components.google_photos_local_importer.async_get_config_entry_implementation",
        AsyncMock(return_value=object()),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        old_storage = entry.runtime_data.storage
        original_index = old_storage.database_path
        menu = await hass.config_entries.options.async_init(entry.entry_id)
        form = await hass.config_entries.options.async_configure(
            menu["flow_id"], {"next_step_id": "settings"}
        )
        fields = {field.schema: field.default() for field in form["data_schema"].schema}
        assert fields[CONF_STORAGE_PATH] == str(tmp_path / "photo-frame")
        invalid = await hass.config_entries.options.async_configure(
            menu["flow_id"], {**fields, CONF_STORAGE_PATH: str(tmp_path.parent)}
        )
        assert invalid["errors"] == {CONF_STORAGE_PATH: "invalid_storage_path"}
        new_root = tmp_path / "new-library"
        result = await hass.config_entries.options.async_configure(
            menu["flow_id"], {**fields, CONF_STORAGE_PATH: str(new_root)}
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()
        assert entry.runtime_data.storage.root == new_root
        assert entry.runtime_data.storage.database_path.is_file()
        assert original_index.is_file()

        menu = await hass.config_entries.options.async_init(entry.entry_id)
        form = await hass.config_entries.options.async_configure(
            menu["flow_id"], {"next_step_id": "settings"}
        )
        fields = {field.schema: field.default() for field in form["data_schema"].schema}
        assert fields[CONF_STORAGE_PATH] == str(new_root)
        result = await hass.config_entries.options.async_configure(
            menu["flow_id"], {**fields, CONF_STORAGE_PATH: str(old_storage.root)}
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()
        assert entry.runtime_data.storage.database_path == original_index
        assert new_root.is_dir()
    assert await hass.config_entries.async_unload(entry.entry_id)
