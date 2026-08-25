"""Home Assistant config-entry, entities, and options-flow smoke tests."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.google_photos_local_importer.const import (
    CONF_IMPORT_DESTINATION,
    CONF_MEDIA_DIR,
    CONF_ROOT_FOLDER,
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
        options=dict(DEFAULT_OPTIONS),
    )
    entry.add_to_hass(hass)

    with patch(
        "custom_components.google_photos_local_importer.async_get_config_entry_implementation",
        AsyncMock(return_value=object()),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.storage.database_path.exists()
    assert (tmp_path / "photo-frame" / "views" / "on-this-week").is_dir()

    registry = er.async_get(hass)
    entities = er.async_entries_for_config_entry(registry, entry.entry_id)
    platforms = {entity.domain for entity in entities}
    assert {"button", "number", "select", "sensor", "switch", "text"} <= platforms
    assert len(entities) >= 20
    entity_ids = {entity.entity_id for entity in entities}
    assert {
        "button.google_photos_import",
        "button.google_photos_refresh_on_this_week",
        "number.photo_frame_history_max_window_days",
        "number.photo_frame_history_minimum_photos",
        "number.photo_frame_history_window_days",
        "select.google_photos_import_destination",
        "select.photo_frame_history_mode",
        "sensor.google_photos_import_status",
        "sensor.google_photos_local_photo_count",
        "sensor.photo_frame_on_this_week_count",
        "switch.photo_frame_history_auto_expand",
        "switch.photo_frame_history_include_current_year",
    } <= entity_ids

    options_result = await hass.config_entries.options.async_init(entry.entry_id)
    assert options_result["type"] is FlowResultType.MENU
    assert set(options_result["menu_options"]) == {"settings", "import_media"}

    runtime = entry.runtime_data
    await runtime.async_create_collection("viaggio breve")
    await runtime.async_set_option(CONF_IMPORT_DESTINATION, "viaggio breve")
    await runtime.async_delete_collection("viaggio breve")
    assert entry.options[CONF_IMPORT_DESTINATION] == "normale"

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
