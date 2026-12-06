"""SQLite deduplication and persistence tests."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from .conftest import add_asset


@pytest.mark.asyncio
async def test_sha256_and_google_id_deduplication(database, tmp_path: Path) -> None:
    """Google IDs short-circuit and content hashes merge different Google IDs."""
    sha = "a" * 64
    asset_id, inserted = await add_asset(
        database,
        tmp_path,
        datetime(2020, 6, 1, tzinfo=UTC),
        google_id="google-one",
        sha256=sha,
    )
    assert inserted

    duplicate_id, inserted = await add_asset(
        database,
        tmp_path,
        datetime(2020, 6, 1, tzinfo=UTC),
        google_id="google-two",
        sha256=sha,
    )
    assert not inserted
    assert duplicate_id == asset_id
    assert (await database.async_asset_for_google_id("google-one")).asset_id == asset_id
    assert (await database.async_asset_for_google_id("google-two")).asset_id == asset_id

    stats = await database.async_library_stats()
    assert stats["assets"] == 1
    assert stats["photos"] == 1


@pytest.mark.asyncio
async def test_delete_asset_removes_its_google_links(database, tmp_path: Path) -> None:
    """Deleting a local photo also removes its index and Picker associations."""
    asset_id, _ = await add_asset(
        database,
        tmp_path,
        datetime(2026, 1, 2, tzinfo=UTC),
        google_id="google-photo",
        sha256="b" * 64,
    )

    local_path = await database.async_delete_asset(asset_id)

    assert local_path == tmp_path / "assets" / f"{'b' * 64}.jpg"
    assert await database.async_all_assets() == []
    assert await database.async_asset_for_google_id("google-photo") is None
    assert (await database.async_library_stats())["photos"] == 0


@pytest.mark.asyncio
async def test_import_state_is_resumable(database) -> None:
    """An unfinished Picker session survives a Home Assistant restart."""
    from custom_components.google_photos_local_importer.const import ImportState

    expires = datetime(2030, 1, 1, tzinfo=UTC)
    await database.async_save_import(
        "session-1",
        ImportState.WAITING_FOR_SELECTION,
        "https://photos.google.com/picker",
        expires,
    )
    row = await database.async_resumable_import()
    assert row is not None
    assert row["session_id"] == "session-1"
    assert row["picker_uri"] == "https://photos.google.com/picker"

    await database.async_update_import(
        "session-1", state=ImportState.COMPLETED, clear_picker_uri=True
    )
    assert await database.async_resumable_import() is None
