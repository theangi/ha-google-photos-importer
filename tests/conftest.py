"""Shared lightweight test helpers."""

from __future__ import annotations

import asyncio
from datetime import datetime
from functools import partial
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest_asyncio

from custom_components.google_photos_local_importer.const import MediaKind
from custom_components.google_photos_local_importer.database import LibraryDatabase
from custom_components.google_photos_local_importer.models import (
    CaptureMetadata,
    PickedMediaItem,
    StagedAsset,
)


@pytest_asyncio.fixture(autouse=True)
async def _enable_custom_components(enable_custom_integrations):
    """Allow Home Assistant to load this repository's custom component."""
    yield


class FakeConfig:
    """Small subset of Home Assistant config needed by core classes."""

    time_zone = "Europe/Rome"


class FakeHass:
    """Executor-capable Home Assistant stand-in for unit tests."""

    config = FakeConfig()

    async def async_add_executor_job(self, target, *args):
        """Run blocking code outside the test event loop."""
        return await asyncio.get_running_loop().run_in_executor(
            None, partial(target, *args)
        )


@pytest_asyncio.fixture
async def fake_hass() -> FakeHass:
    """Return a lightweight Home Assistant stand-in."""
    return FakeHass()


@pytest_asyncio.fixture
async def database(fake_hass: FakeHass, tmp_path: Path) -> LibraryDatabase:
    """Open and close an isolated SQLite library."""
    db = LibraryDatabase(fake_hass, tmp_path / "metadata" / "library.sqlite3")
    await db.async_open()
    try:
        yield db
    finally:
        await db.async_close()


async def add_asset(
    database: LibraryDatabase,
    tmp_path: Path,
    capture_datetime: datetime,
    *,
    google_id: str,
    sha256: str,
    collection: str = "normale",
    kind: MediaKind = MediaKind.PHOTO,
    renderable: bool = True,
) -> tuple[int, bool]:
    """Insert one deterministic asset through the public database API."""
    if capture_datetime.tzinfo is None:
        capture_datetime = capture_datetime.replace(tzinfo=ZoneInfo("Europe/Rome"))
    capture_date = capture_datetime.date()
    suffix = ".jpg" if kind is MediaKind.PHOTO else ".mp4"
    final_path = tmp_path / "assets" / f"{sha256}{suffix}"
    final_path.parent.mkdir(parents=True, exist_ok=True)
    final_path.write_bytes(google_id.encode())
    capture = CaptureMetadata(
        capture_datetime=capture_datetime,
        capture_date=capture_date,
        source="test",
        day_of_year=capture_date.timetuple().tm_yday,
        month_day_key=capture_date.month * 100 + capture_date.day,
        iso_week=capture_date.isocalendar().week,
    )
    picked = PickedMediaItem(
        google_id=google_id,
        create_time=capture_datetime,
        kind=kind,
        base_url="https://lh3.googleusercontent.com/test",
        mime_type="image/jpeg" if kind is MediaKind.PHOTO else "video/mp4",
        filename=f"{google_id}{suffix}",
        width=100,
        height=100,
        raw={},
    )
    staged = StagedAsset(
        path=final_path,
        sha256=sha256,
        byte_size=final_path.stat().st_size,
        mime_type=picked.mime_type,
        extension=suffix,
        kind=kind,
        renderable=renderable,
        capture=capture,
    )
    asset, inserted = await database.async_register_asset(
        picked, staged, final_path, collection
    )
    return asset.asset_id, inserted
