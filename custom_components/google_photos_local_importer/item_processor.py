"""Import selected media items into the local library."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from homeassistant.core import HomeAssistant

from .api import GooglePhotosPickerClient
from .database import LibraryDatabase
from .metadata import extract_capture_metadata
from .models import (
    ApiError,
    AuthenticationError,
    ImportSummary,
    MediaKind,
    PickedMediaItem,
    RuntimeStatus,
    StagedAsset,
)
from .storage import MediaStorage

_LOGGER = logging.getLogger(__name__)
ItemOutcome = Literal["imported", "deduplicated", "failed"]


class ImportItemProcessor:
    """Download, validate, persist, and account for selected media."""

    def __init__(
        self,
        hass: HomeAssistant,
        api: GooglePhotosPickerClient,
        database: LibraryDatabase,
        storage: MediaStorage,
        *,
        concurrency: int,
        timezone: ZoneInfo,
        status: RuntimeStatus,
        on_update: Callable[[], None],
    ) -> None:
        """Initialize dependencies shared by each item worker."""
        self._hass = hass
        self._api = api
        self._database = database
        self._storage = storage
        self._concurrency = concurrency
        self._timezone = timezone
        self.status = status
        self._on_update = on_update

    def set_concurrency(self, concurrency: int) -> None:
        """Apply validated concurrency to the next item batch."""
        self._concurrency = max(1, min(8, concurrency))

    async def async_import_items(
        self,
        session_id: str,
        items: list[PickedMediaItem],
        skipped_by_type: int = 0,
    ) -> ImportSummary:
        summary = ImportSummary(
            selected=len(items) + skipped_by_type,
            skipped=skipped_by_type,
        )
        semaphore = asyncio.Semaphore(self._concurrency)
        summary_lock = asyncio.Lock()

        async def process(item: PickedMediaItem) -> None:
            async with semaphore:
                outcome = await self._async_import_one(session_id, item)
            async with summary_lock:
                if outcome == "imported":
                    summary.imported += 1
                elif outcome == "deduplicated":
                    summary.deduplicated += 1
                else:
                    summary.failed += 1
                if outcome != "failed":
                    if item.kind is MediaKind.PHOTO:
                        summary.photos += 1
                    else:
                        summary.videos += 1
                self.status.current += 1
                self.status.progress = (
                    100.0 * self.status.current / self.status.total
                    if self.status.total
                    else 100.0
                )
                self._on_update()

        tasks = [asyncio.create_task(process(item)) for item in items]
        try:
            await asyncio.gather(*tasks)
        except BaseException:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise
        return summary

    async def _async_import_one(
        self,
        session_id: str,
        item: PickedMediaItem,
    ) -> ItemOutcome:
        stage: Path | None = None
        final_path: Path | None = None
        finalized_new = False
        try:
            existing = await self._database.async_asset_for_google_id(item.google_id)
            if existing is not None:
                await self._database.async_mark_google_item_seen(item.google_id)
                await self._database.async_update_import_item(
                    session_id, item.google_id, "deduplicated"
                )
                return "deduplicated"

            await self._database.async_update_import_item(
                session_id, item.google_id, "downloading"
            )
            stage = await self._storage.async_new_stage_path()
            response_mime = await self._api.async_download(item, stage)
            (
                sha256,
                byte_size,
                mime_type,
                extension,
                renderable,
            ) = await self._storage.async_hash_and_validate(
                stage,
                item.mime_type,
                response_mime,
                item.kind,
            )
            capture = await self._hass.async_add_executor_job(
                extract_capture_metadata,
                stage,
                item,
                self._timezone,
            )
            staged = StagedAsset(
                path=stage,
                sha256=sha256,
                byte_size=byte_size,
                mime_type=mime_type,
                extension=extension,
                kind=item.kind,
                renderable=renderable,
                capture=capture,
            )
            final_path, finalized_new = await self._storage.async_finalize(
                stage,
                sha256,
                extension,
                item.kind,
                capture.capture_datetime,
            )
            stage = None
            asset, inserted = await self._database.async_register_asset(
                item, staged, final_path
            )
            if inserted and asset.kind is MediaKind.PHOTO and asset.renderable:
                view_path = self._storage.photo_view_path(asset)
                self.status.new_photo_paths.add(
                    view_path.relative_to(self._storage.root).as_posix()
                )
            if finalized_new and asset.local_path != final_path:
                await self._storage.async_discard(final_path)
            outcome: ItemOutcome = "imported" if inserted else "deduplicated"
            await self._database.async_update_import_item(
                session_id, item.google_id, outcome
            )
            return outcome
        except AuthenticationError:
            await self._async_cleanup_failed_item(stage, final_path, finalized_new)
            raise
        except asyncio.CancelledError:
            await self._async_cleanup_failed_item(stage, final_path, finalized_new)
            raise
        except Exception as err:
            error_label = _safe_item_error(err)
            _LOGGER.warning("A selected Google Photos item failed: %s", error_label)
            await self._async_cleanup_failed_item(stage, final_path, finalized_new)
            await self._database.async_update_import_item(
                session_id,
                item.google_id,
                "failed",
                error_label,
            )
            return "failed"

    async def _async_cleanup_failed_item(
        self,
        stage: Path | None,
        final_path: Path | None,
        finalized_new: bool,
    ) -> None:
        if stage is not None:
            await self._storage.async_discard(stage)
        if final_path is not None and finalized_new:
            existing = await self._database.async_asset_for_sha256(final_path.stem)
            if existing is None:
                await self._storage.async_discard(final_path)


def _safe_item_error(err: Exception) -> str:
    """Keep actionable API detail without logging item identifiers or paths."""
    if isinstance(err, ApiError) and str(err):
        return f"{type(err).__name__}: {err}"[:256]
    return type(err).__name__
