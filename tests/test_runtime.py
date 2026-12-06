"""Config-entry runtime behavior tests."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

import pytest

from custom_components.google_photos_local_importer.models import MediaKind
from custom_components.google_photos_local_importer.runtime import ImporterRuntime
from custom_components.google_photos_local_importer.storage import MediaStorage

from .conftest import add_asset


@pytest.mark.asyncio
async def test_delete_photo_removes_view_index_and_local_asset(
    fake_hass, tmp_path: Path
) -> None:
    """The gallery delete removes the photo from every local representation."""
    root = tmp_path / "photo-frame"
    runtime = ImporterRuntime(
        fake_hass,
        SimpleNamespace(options={}, entry_id="test-entry"),
        object(),
        MediaStorage(fake_hass, root),
        download_concurrency=1,
    )
    await runtime.async_setup()
    try:
        await add_asset(
            runtime.database,
            runtime.storage.assets_dir,
            datetime(2026, 1, 2, tzinfo=UTC),
            google_id="google-photo",
            sha256="c" * 64,
            kind=MediaKind.PHOTO,
        )
        assets = await runtime.database.async_all_assets()
        await runtime.storage.async_rebuild_output(assets)
        view_path = runtime.storage.photo_view_path(assets[0])
        relative_path = PurePosixPath(view_path.relative_to(root).as_posix())

        assert await runtime.async_delete_photo(relative_path)
        assert not view_path.exists()
        assert not assets[0].local_path.exists()
        assert await runtime.database.async_all_assets() == []
        assert runtime.library_stats["photos"] == 0
    finally:
        await runtime.async_unload()
