"""Home Assistant config-entry and importer options-flow tests."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.components.frontend import DATA_PANELS
from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.google_photos_local_importer.const import (
    CONF_MEDIA_DIR,
    CONF_MEDIA_TYPES,
    CONF_ROOT_FOLDER,
    CONF_STORAGE_PATH,
    DEFAULT_OPTIONS,
    DOMAIN,
    MediaKind,
)
from custom_components.google_photos_local_importer.models import StorageError

from .conftest import add_asset


def _entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="Google Photos Local Importer",
        unique_id=DOMAIN,
        data={
            "auth_implementation": "fake",
            "token": {"access_token": "access", "expires_at": 9999999999},
            CONF_MEDIA_DIR: "local",
            CONF_ROOT_FOLDER: "photo-frame",
        },
        options={**DEFAULT_OPTIONS, "github_release_token": "obsolete-private-token"},
        version=2,
    )


@pytest.mark.asyncio
async def test_entry_setup_exposes_only_importer_entities(hass, tmp_path: Path) -> None:
    hass.config.media_dirs = {"local": str(tmp_path)}
    legacy_file = tmp_path / "photo-frame" / "legacy" / "keep.jpg"
    legacy_file.parent.mkdir(parents=True)
    legacy_file.write_bytes(b"existing library content")
    entry = _entry()
    entry.add_to_hass(hass)
    ir.async_create_issue(
        hass,
        DOMAIN,
        "restart_required",
        is_fixable=False,
        is_persistent=True,
        severity=ir.IssueSeverity.WARNING,
        translation_key="restart_required",
        translation_placeholders={"version": "0.1.5"},
    )
    registry = er.async_get(hass)
    retired = (
        ("sensor", "last_import", "google_photos_last_import"),
        ("select", "year_filter", "photo_frame_history_year_filter"),
        ("select", "fallback_mode", "photo_frame_history_fallback_mode"),
    )
    for domain, key, object_id in retired:
        entity_id = f"{domain}.{object_id}"
        registry.async_get_or_create(
            domain,
            DOMAIN,
            f"{entry.entry_id}_{key}",
            config_entry=entry,
            suggested_object_id=object_id,
        )
        assert registry.async_get(entity_id) is not None
    with (
        patch(
            "custom_components.google_photos_local_importer.async_get_config_entry_implementation",
            AsyncMock(return_value=object()),
        ),
        patch(
            "custom_components.google_photos_local_importer.update.ImporterUpdate.async_update",
            AsyncMock(),
        ),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert ir.async_get(hass).async_get_issue(DOMAIN, "restart_required") is None
    assert entry.options == DEFAULT_OPTIONS
    assert "google-photos" in hass.data[DATA_PANELS]
    for domain, _key, object_id in retired:
        assert registry.async_get(f"{domain}.{object_id}") is None
    assert legacy_file.read_bytes() == b"existing library content"
    assert entry.runtime_data.storage.database_path.is_file()
    assert (tmp_path / "photo-frame" / "photos").is_dir()
    assert (tmp_path / "photo-frame" / "videos").is_dir()
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    entity_ids = {entity.entity_id for entity in entities}
    assert entity_ids == {
        "button.google_photos_import",
        "button.google_photos_cancel_import",
        "sensor.google_photos_import_status",
        "sensor.google_photos_local_photo_count",
        "sensor.google_photos_local_video_count",
        "sensor.google_photos_local_storage_size",
        "update.google_photos_local_importer",
    }
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert "google-photos" not in hass.data[DATA_PANELS]


@pytest.mark.asyncio
async def test_config_flow_rejects_path_traversal(hass, tmp_path: Path) -> None:
    hass.config.media_dirs = {"local": str(tmp_path)}
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": "user"},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MEDIA_DIR: "local", CONF_ROOT_FOLDER: "../"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_ROOT_FOLDER: "invalid_folder"}


@pytest.mark.asyncio
async def test_config_flow_checks_storage_before_google_oauth(
    hass, tmp_path: Path
) -> None:
    hass.config.media_dirs = {"local": str(tmp_path)}
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    assert result["description_placeholders"]["destination_path"] == str(
        tmp_path / "photo-frame"
    )
    with patch(
        "custom_components.google_photos_local_importer.config_flow.resolve_library_path",
        side_effect=StorageError("not writable"),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_MEDIA_DIR: "local", CONF_ROOT_FOLDER: "photo-frame"},
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_ROOT_FOLDER: "storage_not_writable"}


@pytest.mark.asyncio
async def test_config_flow_requires_encrypted_storage_confirmation_before_oauth(
    hass, tmp_path: Path
) -> None:
    hass.config.media_dirs = {"local": str(tmp_path)}
    implementations = {"fake": SimpleNamespace(name="Test OAuth app")}
    with (
        patch(
            "homeassistant.helpers.config_entry_oauth2_flow.async_get_implementations",
            AsyncMock(return_value=implementations),
        ),
        patch(
            "homeassistant.helpers.config_entry_oauth2_flow.AbstractOAuth2FlowHandler.async_generate_authorize_url",
            AsyncMock(return_value="https://accounts.google.com/test"),
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": "user"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_MEDIA_DIR: "local", CONF_ROOT_FOLDER: "photo-frame"},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"implementation": "fake"}
        )
        assert result["step_id"] == "security_confirm"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"confirm_encrypted_storage": False}
        )
        assert result["errors"] == {
            "confirm_encrypted_storage": "encrypted_storage_required"
        }
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"confirm_encrypted_storage": True}
        )
        assert result["type"] is FlowResultType.EXTERNAL_STEP
        assert result["step_id"] == "auth"


@pytest.mark.asyncio
async def test_options_confirm_path_change_and_warn_about_duplicates(
    hass, tmp_path: Path
) -> None:
    hass.config.media_dirs = {"local": str(tmp_path)}
    entry = _entry()
    entry.add_to_hass(hass)
    with (
        patch(
            "custom_components.google_photos_local_importer.async_get_config_entry_implementation",
            AsyncMock(return_value=object()),
        ),
        patch(
            "custom_components.google_photos_local_importer.update.ImporterUpdate.async_update",
            AsyncMock(),
        ),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        flow = await hass.config_entries.options.async_init(entry.entry_id)
        settings = flow
        fields = {
            field.schema: field.default() for field in settings["data_schema"].schema
        }
        assert fields[CONF_STORAGE_PATH] == str(tmp_path / "photo-frame")
        assert fields[CONF_MEDIA_TYPES] == "photos"
        new_root = tmp_path / "new-library"
        confirmation = await hass.config_entries.options.async_configure(
            flow["flow_id"], {**fields, CONF_STORAGE_PATH: str(new_root)}
        )
        assert confirmation["step_id"] == "path_change_confirm"
        assert confirmation["description_placeholders"]["previous_path"] == str(
            tmp_path / "photo-frame"
        )
        assert confirmation["description_placeholders"]["new_path"] == str(new_root)
        result = await hass.config_entries.options.async_configure(flow["flow_id"], {})
        assert result["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()
        assert entry.runtime_data.storage.root == new_root
        assert (tmp_path / "photo-frame" / ".google_photos_local_importer").is_dir()
        assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.asyncio
async def test_delete_all_service_removes_imported_media_after_confirmation(
    hass, tmp_path: Path
) -> None:
    hass.config.media_dirs = {"local": str(tmp_path)}
    entry = _entry()
    entry.add_to_hass(hass)
    with patch(
        "custom_components.google_photos_local_importer.async_get_config_entry_implementation",
        AsyncMock(return_value=object()),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    runtime = entry.runtime_data
    await add_asset(
        runtime.database,
        runtime.storage.assets_dir,
        datetime(2026, 12, 1, tzinfo=UTC),
        google_id="delete-all-photo",
        sha256="e" * 64,
        kind=MediaKind.PHOTO,
    )
    await runtime.async_after_import()
    assert runtime.library_stats["photos"] == 1
    assert list((runtime.storage.views_dir / "photos").iterdir())

    await hass.services.async_call(
        DOMAIN,
        "delete_all_local_data",
        {"confirm": "DELETE"},
        blocking=True,
    )

    assert runtime.library_stats["photos"] == 0
    assert await runtime.database.async_all_assets() == []
    assert list((runtime.storage.views_dir / "photos").iterdir()) == []
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.asyncio
async def test_options_can_enable_video_imports(hass, tmp_path: Path) -> None:
    hass.config.media_dirs = {"local": str(tmp_path)}
    entry = _entry()
    entry.add_to_hass(hass)
    with (
        patch(
            "custom_components.google_photos_local_importer.async_get_config_entry_implementation",
            AsyncMock(return_value=object()),
        ),
        patch(
            "custom_components.google_photos_local_importer.update.ImporterUpdate.async_update",
            AsyncMock(),
        ),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        flow = await hass.config_entries.options.async_init(entry.entry_id)
        fields = {field.schema: field.default() for field in flow["data_schema"].schema}
        fields[CONF_MEDIA_TYPES] = "photos_and_videos"
        result = await hass.config_entries.options.async_configure(
            flow["flow_id"], fields
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()

    assert entry.options[CONF_MEDIA_TYPES] == "photos_and_videos"
    assert entry.runtime_data.importer._include_videos is True
    assert await hass.config_entries.async_unload(entry.entry_id)
