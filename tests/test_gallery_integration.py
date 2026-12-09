"""HTTP integration tests for gallery listing and photo deletion."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.google_photos_local_importer.const import (
    DEFAULT_OPTIONS,
    DOMAIN,
    MediaKind,
)

from .conftest import add_asset


async def _load_importer(hass, media_root: Path) -> tuple[MockConfigEntry, Path]:
    """Set up the real HTTP view and importer runtime against a temporary folder."""
    hass.config.media_dirs = {"local": str(media_root)}
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Google Photos Local Importer",
        unique_id=DOMAIN,
        data={
            "auth_implementation": "fake",
            "token": {"access_token": "test", "expires_at": 9999999999},
            "media_dir": "local",
            "root_folder": "photo-frame",
        },
        options=DEFAULT_OPTIONS.copy(),
        version=2,
    )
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
    return entry, media_root / "photo-frame"


async def _gallery(client, offset: int = 0) -> dict:
    """Fetch one real page through Home Assistant's authenticated HTTP API."""
    response = await client.get(
        f"/api/google_photos_local_importer/gallery?offset={offset}"
    )
    assert response.status == 200
    return await response.json()


@pytest.mark.asyncio
async def test_delete_removes_hardlink_aliases_and_stays_deleted(
    hass, hass_client, tmp_path: Path
) -> None:
    """Deleting the selected legacy alias removes every link to that photo."""
    root = tmp_path / "photo-frame"
    assets = root / "assets"
    views = root / "views"
    assets.mkdir(parents=True)
    views.mkdir()
    original = assets / "original.jpg"
    original.write_bytes(b"same photo")
    view_alias = views / "display-name.jpg"
    view_alias.hardlink_to(original)
    entry, root = await _load_importer(hass, tmp_path)
    client = await hass_client()
    try:
        photo_alias = root / "photos" / "output-name.jpg"
        photo_alias.hardlink_to(original)
        page = await _gallery(client)
        assert page["total"] == 1
        assert len(page["items"]) == 1

        response = await client.delete(
            "/api/google_photos_local_importer/gallery",
            json={"path": page["items"][0]["path"]},
        )

        assert response.status == 200
        assert await response.json() == {"deleted": True}
        refreshed = await _gallery(client)
        assert refreshed["total"] == 0
        assert not original.exists()
        assert not view_alias.exists()
        assert not photo_alias.exists()
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.asyncio
async def test_delete_removes_symlink_and_target_aliases(
    hass, hass_client, tmp_path: Path
) -> None:
    """Deleting one symlinked legacy item also removes its hardlink copies."""
    root = tmp_path / "photo-frame"
    assets = root / "assets"
    views = root / "views"
    assets.mkdir(parents=True)
    views.mkdir()
    original = assets / "original.jpg"
    original.write_bytes(b"same photo")
    alias = views / "alias.jpg"
    alias.symlink_to(original)
    entry, root = await _load_importer(hass, tmp_path)
    client = await hass_client()
    try:
        page = await _gallery(client)
        assert page["total"] == 1
        response = await client.delete(
            "/api/google_photos_local_importer/gallery",
            json={"path": page["items"][0]["path"]},
        )

        assert response.status == 200
        assert (await _gallery(client))["total"] == 0
        assert not original.exists()
        assert not alias.is_symlink()
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.asyncio
async def test_delete_managed_photo_cleans_database_and_legacy_aliases(
    hass, hass_client, tmp_path: Path
) -> None:
    """The endpoint removes a managed asset and every public photo alias."""
    entry, root = await _load_importer(hass, tmp_path)
    client = await hass_client()
    try:
        runtime = entry.runtime_data
        await add_asset(
            runtime.database,
            runtime.storage.assets_dir,
            datetime(2026, 1, 2, tzinfo=UTC),
            google_id="google-photo",
            sha256="d" * 64,
            kind=MediaKind.PHOTO,
        )
        assets = await runtime.database.async_all_assets()
        await runtime.storage.async_rebuild_output(assets)
        legacy = root / "assets" / "legacy-alias.jpg"
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.hardlink_to(assets[0].local_path)
        view_path = runtime.storage.photo_view_path(assets[0])

        page = await _gallery(client)
        assert page["total"] == 1
        response = await client.delete(
            "/api/google_photos_local_importer/gallery",
            json={"path": page["items"][0]["path"]},
        )

        assert response.status == 200
        assert (await _gallery(client))["total"] == 0
        assert await runtime.database.async_all_assets() == []
        assert not assets[0].local_path.exists()
        assert not view_path.exists()
        assert not legacy.exists()
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.asyncio
async def test_delete_one_photo_preserves_distinct_same_named_photo(
    hass, hass_client, tmp_path: Path
) -> None:
    """A different file with the same basename remains in the gallery."""
    root = tmp_path / "photo-frame"
    assets = root / "assets"
    views = root / "views"
    assets.mkdir(parents=True)
    views.mkdir()
    first = assets / "same-name.jpg"
    second = views / "same-name.jpg"
    first.write_bytes(b"first image")
    second.write_bytes(b"second image")
    entry, _ = await _load_importer(hass, tmp_path)
    client = await hass_client()
    try:
        page = await _gallery(client)
        assert page["total"] == 2
        target = next(
            item for item in page["items"] if item["path"].startswith("assets/")
        )
        response = await client.delete(
            "/api/google_photos_local_importer/gallery",
            json={"path": target["path"]},
        )

        assert response.status == 200
        refreshed = await _gallery(client)
        assert refreshed["total"] == 1
        assert refreshed["items"][0]["path"] == "views/same-name.jpg"
        assert not first.exists()
        assert second.exists()
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.asyncio
async def test_gallery_paginates_without_repeating_items(
    hass, hass_client, tmp_path: Path
) -> None:
    """Adjacent gallery pages contain unique paths and the expected total."""
    root = tmp_path / "photo-frame" / "assets"
    root.mkdir(parents=True)
    for index in range(50):
        (root / f"photo-{index:03}.jpg").write_bytes(f"photo-{index}".encode())
    entry, _ = await _load_importer(hass, tmp_path)
    client = await hass_client()
    try:
        first = await _gallery(client)
        second = await _gallery(client, first["next_offset"])

        paths = [item["path"] for item in [*first["items"], *second["items"]]]
        assert first["total"] == second["total"] == 50
        assert first["next_offset"] == 48
        assert second["next_offset"] is None
        assert len(paths) == len(set(paths)) == 50
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.asyncio
async def test_gallery_returns_capture_order_across_pages(
    hass, hass_client, tmp_path: Path
) -> None:
    """The HTTP gallery keeps generated capture timestamps newest first."""
    root = tmp_path / "photo-frame" / "assets"
    root.mkdir(parents=True)
    names = [
        "20240201T120000_00000001.jpg",
        "20250301T120000_00000002.jpg",
        "20240101T120000_00000003.jpg",
    ]
    for name in names:
        (root / name).write_bytes(b"not decoded because timestamp is in filename")
    entry, _ = await _load_importer(hass, tmp_path)
    client = await hass_client()
    try:
        page = await _gallery(client)

        assert [item["name"] for item in page["items"]] == [
            "20250301T120000_00000002.jpg",
            "20240201T120000_00000001.jpg",
            "20240101T120000_00000003.jpg",
        ]
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.asyncio
async def test_delete_rejects_traversal_and_active_import(
    hass, hass_client, tmp_path: Path
) -> None:
    """Unsafe paths and active imports cannot remove a local photo."""
    root = tmp_path / "photo-frame" / "assets"
    root.mkdir(parents=True)
    photo = root / "photo.jpg"
    photo.write_bytes(b"local photo")
    entry, _ = await _load_importer(hass, tmp_path)
    client = await hass_client()
    try:
        response = await client.delete(
            "/api/google_photos_local_importer/gallery",
            json={"path": "assets/../../outside.jpg"},
        )
        assert response.status == 400
        assert photo.exists()

        task = asyncio.create_task(asyncio.sleep(30))
        entry.runtime_data.importer._task = task
        try:
            response = await client.delete(
                "/api/google_photos_local_importer/gallery",
                json={"path": "assets/photo.jpg"},
            )
            assert response.status == 409
            assert photo.exists()
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            entry.runtime_data.importer._task = None
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.asyncio
async def test_gallery_panel_module_is_served(
    hass, hass_client, tmp_path: Path
) -> None:
    """The registered sidebar module URL serves the current panel source."""
    await _load_importer(hass, tmp_path)
    client = await hass_client()
    response = await client.get(
        "/google_photos_local_importer/google_photos_local_importer-panel.js"
    )

    assert response.status == 200
    assert "class GooglePhotosGalleryPanel extends HTMLElement" in await response.text()


@pytest.mark.asyncio
async def test_gallery_response_includes_newly_imported_photos(
    hass, hass_client, tmp_path: Path
) -> None:
    """The gallery API exposes newly imported photos regardless of sort page."""
    entry, root = await _load_importer(hass, tmp_path)
    client = await hass_client()
    runtime = entry.runtime_data
    await add_asset(
        runtime.database,
        runtime.storage.assets_dir,
        datetime(2026, 1, 2, tzinfo=UTC),
        google_id="fresh-google-photo",
        sha256="e" * 64,
        kind=MediaKind.PHOTO,
    )
    assets = await runtime.database.async_all_assets()
    await runtime.storage.async_rebuild_output(assets)
    new_path = runtime.storage.photo_view_path(assets[0])
    runtime.importer.status.new_photo_paths.add(new_path.relative_to(root).as_posix())

    try:
        page = await _gallery(client)

        assert page["items"][0]["path"] == new_path.relative_to(root).as_posix()
        assert page["new_items"] == [
            {
                "name": page["items"][0]["name"],
                "path": new_path.relative_to(root).as_posix(),
                "url": page["items"][0]["url"],
                "position": 0,
            }
        ]
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
