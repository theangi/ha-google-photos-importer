"""End-to-end import state-machine tests with the real DB and storage."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from PIL import Image

from custom_components.google_photos_local_importer.const import (
    ImportState,
    MediaKind,
)
from custom_components.google_photos_local_importer.database import LibraryDatabase
from custom_components.google_photos_local_importer.importer import (
    ImportManager,
    _safe_item_error,
)
from custom_components.google_photos_local_importer.models import (
    ApiError,
    AuthenticationError,
    PickedMediaItem,
    PickingSession,
    PollingConfig,
    StorageError,
)
from custom_components.google_photos_local_importer.storage import MediaStorage


class ReadyApi:
    """Picker stand-in returning one ready JPEG in each session."""

    def __init__(self) -> None:
        self.session_number = 0
        self.deleted: list[str] = []
        self.item = PickedMediaItem(
            google_id="persistent-google-id",
            create_time=datetime(2020, 8, 24, 10, tzinfo=UTC),
            kind=MediaKind.PHOTO,
            base_url="https://lh3.googleusercontent.com/test",
            mime_type="image/jpeg",
            filename="family.jpg",
            width=24,
            height=16,
            raw={},
        )

    async def async_create_session(self) -> PickingSession:
        """Return a session that is immediately ready to list."""
        self.session_number += 1
        return PickingSession(
            session_id=f"session_{self.session_number}",
            picker_uri=f"https://photos.google.com/picker/{self.session_number}",
            expire_time=datetime.now(UTC) + timedelta(minutes=30),
            media_items_set=True,
            polling=None,
        )

    async def async_list_media_items(self, _session_id: str) -> list[PickedMediaItem]:
        """Return the same persistent Google item across sessions."""
        return [self.item]

    async def async_download(self, _item: PickedMediaItem, target: Path) -> str:
        """Write a valid tiny JPEG to the allocated stage path."""
        await asyncio.to_thread(
            Image.new("RGB", (24, 16), "green").save,
            target,
            "JPEG",
        )
        return "image/jpeg"

    async def async_delete_session(self, session_id: str) -> None:
        """Record proactive cleanup."""
        self.deleted.append(session_id)


class MixedMediaApi(ReadyApi):
    """Picker stand-in returning a photo and a video."""

    async def async_list_media_items(self, _session_id: str) -> list[PickedMediaItem]:
        return [
            self.item,
            replace(
                self.item,
                google_id="video-id",
                kind=MediaKind.VIDEO,
                mime_type="video/mp4",
                filename="clip.mp4",
            ),
        ]


class WaitingApi(ReadyApi):
    """Picker stand-in that waits until Home Assistant shuts down."""

    async def async_create_session(self) -> PickingSession:
        """Return a long-lived unfinished session."""
        self.session_number += 1
        return PickingSession(
            session_id="waiting_session",
            picker_uri="https://photos.google.com/picker/waiting",
            expire_time=datetime.now(UTC) + timedelta(minutes=30),
            media_items_set=False,
            polling=PollingConfig(interval_seconds=30, timeout_seconds=300),
        )

    async def async_get_session(self, _session_id: str) -> PickingSession:
        """Remain unfinished if polling occurs."""
        return await self.async_create_session()


class AuthenticationFailureApi(ReadyApi):
    """Fail one download only after a sibling download has started."""

    def __init__(self) -> None:
        super().__init__()
        self.slow_started = asyncio.Event()
        self.slow_cancelled = False

    async def async_list_media_items(self, _session_id: str) -> list[PickedMediaItem]:
        """Return two items so cancellation behavior is observable."""
        return [
            replace(self.item, google_id="authentication-failure"),
            replace(self.item, google_id="slow-download"),
        ]

    async def async_download(self, item: PickedMediaItem, _target: Path) -> str:
        """Raise authentication failure while the other item is blocked."""
        if item.google_id == "authentication-failure":
            await self.slow_started.wait()
            raise AuthenticationError("expired token")
        self.slow_started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.slow_cancelled = True
            raise
        raise AssertionError("Unreachable")


@pytest.mark.asyncio
async def test_picker_to_local_pipeline_and_repeat_dedup(hass, tmp_path: Path) -> None:
    """The local index deduplicates items selected in later import sessions."""
    hass.config.time_zone = "Europe/Rome"
    storage = MediaStorage(hass, tmp_path / "photo-frame")
    await storage.async_prepare()
    database = LibraryDatabase(hass, storage.database_path)
    await database.async_open()
    api = ReadyApi()

    async def after_import() -> None:
        await storage.async_rebuild_output(await database.async_all_assets())

    manager = ImportManager(
        hass,
        api,  # type: ignore[arg-type]
        database,
        storage,
        concurrency=2,
        after_import=after_import,
        on_auth_failure=lambda: None,
    )
    try:
        await manager.async_start()
        assert manager._task is not None
        await manager._task
        assert manager.status.state is ImportState.COMPLETED
        assert manager.status.last_summary.imported == 1
        assert (await database.async_library_stats())["assets"] == 1
        assert len(list((storage.views_dir / "photos").iterdir())) == 1
        assert database._connection is not None
        assert (
            database._connection.execute("SELECT COUNT(*) FROM imports").fetchone()[0]
            == 0
        )

        await manager.async_start()
        assert manager._task is not None
        await manager._task
        assert manager.status.last_summary.deduplicated == 1
        assert (await database.async_library_stats())["assets"] == 1
        assert len(list((storage.views_dir / "photos").iterdir())) == 1
        assert api.deleted == ["session_1", "session_2"]
    finally:
        await manager.async_shutdown()
        await database.async_close()


@pytest.mark.asyncio
async def test_restore_finishes_publication_after_picker_expiry(
    hass, tmp_path: Path
) -> None:
    """An interrupted finalization does not depend on the Picker remaining open."""
    storage = MediaStorage(hass, tmp_path / "photo-frame")
    await storage.async_prepare()
    database = LibraryDatabase(hass, storage.database_path)
    await database.async_open()
    await database.async_save_import(
        "finalizing_session",
        ImportState.WAITING_FOR_SELECTION,
        "https://photos.google.com/picker/example",
        datetime.now(UTC) - timedelta(minutes=1),
    )
    await database.async_update_import(
        "finalizing_session",
        state=ImportState.FINALIZING,
        selected=2,
        imported=1,
        deduplicated=1,
        clear_picker_uri=True,
    )
    published = 0

    async def after_import() -> None:
        nonlocal published
        published += 1

    manager = ImportManager(
        hass,
        ReadyApi(),  # type: ignore[arg-type]
        database,
        storage,
        concurrency=1,
        after_import=after_import,
        on_auth_failure=lambda: None,
    )
    try:
        await manager.async_restore()
        assert published == 1
        assert manager.status.state is ImportState.COMPLETED
        assert manager.status.last_summary.imported == 1
        assert manager.status.last_summary.deduplicated == 1
        assert await database.async_resumable_import() is None
    finally:
        await database.async_close()


@pytest.mark.asyncio
async def test_failed_publication_recovers_on_next_import(hass, tmp_path: Path) -> None:
    """An indexed download is published on retry without another download."""
    storage = MediaStorage(hass, tmp_path / "photo-frame")
    await storage.async_prepare()
    database = LibraryDatabase(hass, storage.database_path)
    await database.async_open()
    api = ReadyApi()
    attempts = 0

    async def after_import() -> None:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise StorageError("Output unavailable")
        await storage.async_rebuild_output(await database.async_all_assets())

    manager = ImportManager(
        hass,
        api,  # type: ignore[arg-type]
        database,
        storage,
        concurrency=1,
        after_import=after_import,
        on_auth_failure=lambda: None,
    )
    try:
        await manager.async_start()
        assert manager._task is not None
        await manager._task
        assert manager.status.state is ImportState.ERROR
        assert list((storage.views_dir / "photos").iterdir()) == []

        await manager.async_start()
        assert manager._task is not None
        await manager._task
        assert manager.status.state is ImportState.COMPLETED
        assert manager.status.last_summary.deduplicated == 1
        assert len(list((storage.views_dir / "photos").iterdir())) == 1
    finally:
        await manager.async_shutdown()
        await database.async_close()


@pytest.mark.asyncio
async def test_photos_only_skips_selected_videos_without_downloading(
    hass, tmp_path: Path
) -> None:
    hass.config.time_zone = "Europe/Rome"
    storage = MediaStorage(hass, tmp_path / "photo-frame")
    await storage.async_prepare()
    database = LibraryDatabase(hass, storage.database_path)
    await database.async_open()
    api = MixedMediaApi()
    downloaded: list[str] = []

    async def download(item: PickedMediaItem, target: Path) -> str:
        downloaded.append(item.google_id)
        await asyncio.to_thread(
            Image.new("RGB", (24, 16), "green").save, target, "JPEG"
        )
        return "image/jpeg"

    api.async_download = download  # type: ignore[method-assign]

    async def after_import() -> None:
        await storage.async_rebuild_output(await database.async_all_assets())

    manager = ImportManager(
        hass,
        api,  # type: ignore[arg-type]
        database,
        storage,
        concurrency=1,
        include_videos=False,
        after_import=after_import,
        on_auth_failure=lambda: None,
    )
    try:
        await manager.async_start()
        assert manager._task is not None
        await manager._task
        assert manager.status.last_summary.selected == 2
        assert manager.status.last_summary.imported == 1
        assert manager.status.last_summary.skipped == 1
        assert downloaded == ["persistent-google-id"]
        assert list((storage.root / "photos").iterdir())
        assert not list((storage.root / "videos").iterdir())
    finally:
        await manager.async_shutdown()
        await database.async_close()


@pytest.mark.asyncio
async def test_photos_and_videos_option_imports_both_media_kinds(
    hass, tmp_path: Path
) -> None:
    hass.config.time_zone = "Europe/Rome"
    storage = MediaStorage(hass, tmp_path / "photo-frame")
    await storage.async_prepare()
    database = LibraryDatabase(hass, storage.database_path)
    await database.async_open()
    api = MixedMediaApi()

    async def download(item: PickedMediaItem, target: Path) -> str:
        if item.kind is MediaKind.VIDEO:
            target.write_bytes(b"\x00\x00\x00\x18ftypisom\x00\x00\x00\x00isommp42")
            return "video/mp4"
        return await ReadyApi.async_download(api, item, target)

    api.async_download = download  # type: ignore[method-assign]

    async def after_import() -> None:
        await storage.async_rebuild_output(await database.async_all_assets())

    manager = ImportManager(
        hass,
        api,  # type: ignore[arg-type]
        database,
        storage,
        concurrency=1,
        include_videos=True,
        after_import=after_import,
        on_auth_failure=lambda: None,
    )
    try:
        await manager.async_start()
        assert manager._task is not None
        await manager._task

        assert manager.status.last_summary.imported == 2
        assert len(list((storage.views_dir / "photos").iterdir())) == 1
        assert len(list((storage.views_dir / "videos").iterdir())) == 1
        assert (await database.async_library_stats())["videos"] == 1
    finally:
        await manager.async_shutdown()
        await database.async_close()


@pytest.mark.asyncio
async def test_ha_shutdown_preserves_resumable_picker_session(
    hass, tmp_path: Path
) -> None:
    """Config-entry unload does not turn an unfinished session into cancellation."""
    hass.config.time_zone = "Europe/Rome"
    storage = MediaStorage(hass, tmp_path / "photo-frame")
    await storage.async_prepare()
    database = LibraryDatabase(hass, storage.database_path)
    await database.async_open()
    api = WaitingApi()
    manager = ImportManager(
        hass,
        api,  # type: ignore[arg-type]
        database,
        storage,
        concurrency=1,
        after_import=_noop,
        on_auth_failure=lambda: None,
    )
    try:
        await manager.async_start()
        await asyncio.sleep(0)
        await manager.async_shutdown()
        resumable = await database.async_resumable_import()
        assert resumable is not None
        assert resumable["session_id"] == "waiting_session"
        assert resumable["state"] == ImportState.WAITING_FOR_SELECTION
        assert api.deleted == []
    finally:
        await database.async_close()


@pytest.mark.asyncio
async def test_auth_failure_cancels_sibling_downloads(hass, tmp_path: Path) -> None:
    """A batch-wide credential failure stops all in-flight media requests."""
    hass.config.time_zone = "Europe/Rome"
    storage = MediaStorage(hass, tmp_path / "photo-frame")
    await storage.async_prepare()
    database = LibraryDatabase(hass, storage.database_path)
    await database.async_open()
    api = AuthenticationFailureApi()
    reauth_requests: list[None] = []
    manager = ImportManager(
        hass,
        api,  # type: ignore[arg-type]
        database,
        storage,
        concurrency=2,
        after_import=_noop,
        on_auth_failure=lambda: reauth_requests.append(None),
    )
    try:
        await manager.async_start()
        assert manager._task is not None
        await manager._task
        assert manager.status.state is ImportState.LOGIN_REQUIRED
        assert api.slow_cancelled
        assert reauth_requests == [None]
        assert not list(storage.staging_dir.glob("*.part"))
    finally:
        await manager.async_shutdown()
        await database.async_close()


@pytest.mark.asyncio
async def test_unpersisted_picker_session_is_deleted(hass, tmp_path: Path) -> None:
    """A local DB failure cannot leave an unreachable remote Picker session."""
    hass.config.time_zone = "Europe/Rome"
    storage = MediaStorage(hass, tmp_path / "photo-frame")
    await storage.async_prepare()
    database = LibraryDatabase(hass, storage.database_path)
    await database.async_open()
    database.async_save_import = AsyncMock(  # type: ignore[method-assign]
        side_effect=RuntimeError("database unavailable")
    )
    api = ReadyApi()
    manager = ImportManager(
        hass,
        api,  # type: ignore[arg-type]
        database,
        storage,
        concurrency=1,
        after_import=_noop,
        on_auth_failure=lambda: None,
    )
    try:
        with pytest.raises(RuntimeError, match="database unavailable"):
            await manager.async_start()
        assert api.deleted == ["session_1"]
        assert manager.status.state is ImportState.ERROR
        assert not manager.active
    finally:
        await database.async_close()


async def _noop() -> None:
    """Async no-op callback for shutdown behavior."""


def test_api_item_error_keeps_safe_reason() -> None:
    """Per-item diagnostics retain the HTTP class without media identifiers."""
    assert _safe_item_error(ApiError("Google media request failed with HTTP 302")) == (
        "ApiError: Google media request failed with HTTP 302"
    )
    assert _safe_item_error(OSError("/private/photo.jpg")) == "OSError"
