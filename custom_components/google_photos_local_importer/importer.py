"""Durable Google Picker to local-library import orchestration."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant, callback

from .api import GooglePhotosPickerClient
from .const import PERSISTENT_NOTIFICATION_ID, ImportState
from .database import LibraryDatabase
from .metadata import extract_capture_metadata
from .models import (
    ApiError,
    AuthenticationError,
    ImportAlreadyRunningError,
    ImportSummary,
    MediaKind,
    PickedMediaItem,
    PickingSession,
    RuntimeStatus,
    SessionExpiredError,
    StagedAsset,
)
from .storage import MediaStorage

_LOGGER = logging.getLogger(__name__)
_TERMINAL_STATES = {
    ImportState.COMPLETED,
    ImportState.PARTIAL,
    ImportState.CANCELLED,
    ImportState.EXPIRED,
    ImportState.ERROR,
    ImportState.LOGIN_REQUIRED,
}
ItemOutcome = Literal["imported", "deduplicated", "failed"]


class ImportManager:
    """Run at most one explicit Picker import per config entry."""

    def __init__(
        self,
        hass: HomeAssistant,
        api: GooglePhotosPickerClient,
        database: LibraryDatabase,
        storage: MediaStorage,
        *,
        concurrency: int,
        include_videos: bool = False,
        after_import: Callable[[], Awaitable[None]],
        on_auth_failure: Callable[[], None],
    ) -> None:
        """Initialize the import manager."""
        self._hass = hass
        self._api = api
        self._database = database
        self._storage = storage
        self._concurrency = concurrency
        self._include_videos = include_videos
        self._after_import = after_import
        self._on_auth_failure = on_auth_failure
        self._timezone = ZoneInfo(hass.config.time_zone)
        self._task: asyncio.Task[None] | None = None
        self._shutdown_requested = False
        self._lock = asyncio.Lock()
        self._listeners: set[Callable[[], None]] = set()
        self.status = RuntimeStatus()

    @property
    def active(self) -> bool:
        """Return whether an import task is active."""
        return self._task is not None and not self._task.done()

    @callback
    def set_concurrency(self, concurrency: int) -> None:
        """Apply validated download concurrency to the next item batch."""
        self._concurrency = max(1, min(8, concurrency))

    @callback
    def set_include_videos(self, include_videos: bool) -> None:
        """Apply the configured photo/video selection to the next import."""
        self._include_videos = include_videos

    @callback
    def async_add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Register an entity update listener."""
        self._listeners.add(listener)

        @callback
        def remove_listener() -> None:
            self._listeners.discard(listener)

        return remove_listener

    async def async_restore(self) -> None:
        """Restore sensors and resume a still-valid Picker session."""
        unfinished = await self._database.async_resumable_import()
        if unfinished is None:
            self._notify()
            return
        if unfinished["state"] == ImportState.FINALIZING:
            session_id = str(unfinished["session_id"])
            self.status.state = ImportState.FINALIZING
            self._notify()
            try:
                await self._after_import()
            except Exception as err:
                self.status.state = ImportState.ERROR
                self.status.last_error = str(err)
                await self._database.async_update_import(
                    session_id, state=ImportState.ERROR, error=str(err)
                )
            else:
                failed = int(unfinished["failed_count"])
                state = ImportState.PARTIAL if failed else ImportState.COMPLETED
                self.status.last_summary = ImportSummary(
                    selected=int(unfinished["selected_count"]),
                    imported=int(unfinished["imported_count"]),
                    deduplicated=int(unfinished["deduplicated_count"]),
                    skipped=int(unfinished["skipped_count"]),
                    failed=failed,
                )
                self.status.state = state
                if state is ImportState.COMPLETED:
                    self.status.current = 0
                    self.status.total = 0
                    self.status.progress = 0.0
                await self._database.async_update_import(session_id, state=state)
                await self._database.async_delete_import(session_id)
            self._notify()
            return
        expires_at = datetime.fromisoformat(str(unfinished["expire_time"]))
        if expires_at <= datetime.now(UTC):
            await self._database.async_update_import(
                str(unfinished["session_id"]),
                state=ImportState.EXPIRED,
                error="Picker session expired while Home Assistant was offline",
                clear_picker_uri=True,
            )
            self.status.state = ImportState.EXPIRED
            self.status.picker_uri = None
            self.status.last_error = "Picker session expired while offline"
            await self._database.async_delete_import(str(unfinished["session_id"]))
            self._notify()
            return
        self.status.state = ImportState.WAITING_FOR_SELECTION
        self._shutdown_requested = False
        self._task = self._hass.async_create_task(
            self._async_run_session(
                str(unfinished["session_id"]),
            ),
            f"{__package__}.resume_import",
        )
        self._show_picker_notification()

    async def async_start(self) -> PickingSession:
        """Create a Picker session and begin server-guided polling."""
        async with self._lock:
            if self.active:
                raise ImportAlreadyRunningError("A Google Photos import is active")
            self.status = RuntimeStatus(
                state=ImportState.CREATING_SESSION,
            )
            self._notify()
            try:
                session = await self._api.async_create_session()
            except AuthenticationError as err:
                self._on_auth_failure()
                self.status.state = ImportState.LOGIN_REQUIRED
                self.status.last_error = str(err)
                self._notify()
                raise
            except Exception as err:
                self.status.state = ImportState.ERROR
                self.status.last_error = str(err)
                self._notify()
                raise
            self.status.state = ImportState.WAITING_FOR_SELECTION
            self.status.picker_uri = session.picker_uri
            self.status.expires_at = session.expire_time
            try:
                await self._database.async_save_import(
                    session.session_id,
                    ImportState.WAITING_FOR_SELECTION,
                    session.picker_uri,
                    session.expire_time,
                )
            except Exception as err:
                self.status.state = ImportState.ERROR
                self.status.picker_uri = None
                self.status.last_error = str(err)
                try:
                    await self._api.async_delete_session(session.session_id)
                except Exception:
                    _LOGGER.debug("Could not delete an unpersisted Picker session")
                self._notify()
                raise
            self._shutdown_requested = False
            self._task = self._hass.async_create_task(
                self._async_run_session(session.session_id, session),
                f"{__package__}.picker_import",
            )
            self._show_picker_notification()
            self._notify()
            return session

    async def async_cancel(self) -> None:
        """Cancel the active local workflow and delete its Picker session."""
        task = self._task
        if task is None or task.done():
            return
        self._shutdown_requested = False
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task

    async def async_shutdown(self) -> None:
        """Stop background work during config-entry unload."""
        task = self._task
        if task is None or task.done():
            return
        self._shutdown_requested = True
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task

    async def _async_run_session(
        self,
        session_id: str,
        session: PickingSession | None = None,
    ) -> None:
        try:
            session = session or await self._api.async_get_session(session_id)
            loop = asyncio.get_running_loop()
            poll_deadline = (
                loop.time() + session.polling.timeout_seconds
                if session.polling
                else None
            )
            while not session.media_items_set:
                if session.expire_time <= datetime.now(UTC):
                    raise SessionExpiredError("The Picker session expired")
                if poll_deadline is not None and loop.time() >= poll_deadline:
                    raise SessionExpiredError("Google's Picker polling window ended")
                interval = session.polling.interval_seconds if session.polling else 5.0
                remaining = (session.expire_time - datetime.now(UTC)).total_seconds()
                if poll_deadline is not None:
                    remaining = min(remaining, poll_deadline - loop.time())
                await asyncio.sleep(max(0.5, min(interval, remaining)))
                session = await self._api.async_get_session(session_id)
                if session.polling is not None:
                    candidate = loop.time() + session.polling.timeout_seconds
                    poll_deadline = (
                        candidate
                        if poll_deadline is None
                        else min(poll_deadline, candidate)
                    )

            self.status.state = ImportState.LISTING
            self._notify()
            await self._database.async_update_import(
                session_id, state=ImportState.LISTING
            )
            selected_items = await self._api.async_list_media_items(session_id)
            skipped_by_type = sum(
                item.kind is MediaKind.VIDEO and not self._include_videos
                for item in selected_items
            )
            items = [
                item
                for item in selected_items
                if self._include_videos or item.kind is MediaKind.PHOTO
            ]
            self.status.state = ImportState.DOWNLOADING
            self.status.total = len(selected_items)
            self.status.current = skipped_by_type
            self.status.progress = 0.0
            self.status.picker_uri = None
            self._notify()
            await self._database.async_update_import(
                session_id,
                state=ImportState.DOWNLOADING,
                selected=len(selected_items),
                clear_picker_uri=True,
            )
            persistent_notification.async_dismiss(
                self._hass, PERSISTENT_NOTIFICATION_ID
            )

            summary = await self._async_import_items(session_id, items, skipped_by_type)
            self.status.last_summary = summary
            self.status.state = ImportState.FINALIZING
            self._notify()
            await self._database.async_update_import(
                session_id,
                state=ImportState.FINALIZING,
                selected=summary.selected,
                imported=summary.imported,
                deduplicated=summary.deduplicated,
                skipped=summary.skipped,
                failed=summary.failed,
                clear_picker_uri=True,
            )
            await self._after_import()
            state = ImportState.PARTIAL if summary.failed else ImportState.COMPLETED
            self.status.last_error = (
                f"{summary.failed} selected item(s) failed" if summary.failed else None
            )
            await self._database.async_update_import(
                session_id,
                state=state,
                selected=summary.selected,
                imported=summary.imported,
                deduplicated=summary.deduplicated,
                skipped=summary.skipped,
                failed=summary.failed,
                error=self.status.last_error,
                clear_picker_uri=True,
            )
            if state is ImportState.COMPLETED:
                self.status.current = 0
                self.status.total = 0
                self.status.progress = 0.0
            self.status.state = state
            self._notify()
            try:
                await self._api.async_delete_session(session_id)
            except ApiError:
                _LOGGER.debug("Could not delete completed Picker session")
        except asyncio.CancelledError:
            if self._shutdown_requested:
                raise
            self.status.state = ImportState.CANCELLED
            self.status.picker_uri = None
            await self._database.async_update_import(
                session_id,
                state=ImportState.CANCELLED,
                error="Import cancelled",
                clear_picker_uri=True,
            )
            try:
                await self._api.async_delete_session(session_id)
            except ApiError:
                _LOGGER.debug("Could not delete cancelled Picker session")
            raise
        except SessionExpiredError as err:
            self.status.state = ImportState.EXPIRED
            self.status.picker_uri = None
            self.status.last_error = str(err)
            await self._database.async_update_import(
                session_id,
                state=ImportState.EXPIRED,
                error=str(err),
                clear_picker_uri=True,
            )
        except AuthenticationError as err:
            self._on_auth_failure()
            self.status.state = ImportState.LOGIN_REQUIRED
            self.status.picker_uri = None
            self.status.last_error = str(err)
            await self._database.async_update_import(
                session_id,
                state=ImportState.LOGIN_REQUIRED,
                error=str(err),
                clear_picker_uri=True,
            )
        except Exception as err:
            _LOGGER.exception("Google Photos local import failed")
            self.status.state = ImportState.ERROR
            self.status.picker_uri = None
            self.status.last_error = str(err)
            await self._database.async_update_import(
                session_id,
                state=ImportState.ERROR,
                error=str(err),
                clear_picker_uri=True,
            )
        finally:
            persistent_notification.async_dismiss(
                self._hass, PERSISTENT_NOTIFICATION_ID
            )
            if not self._shutdown_requested and self.status.state in _TERMINAL_STATES:
                try:
                    await self._database.async_delete_import(session_id)
                except Exception:
                    _LOGGER.debug("Could not remove finished Picker session history")
            self._notify()

    async def _async_import_items(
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
                self._notify()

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

    @callback
    def _show_picker_notification(self) -> None:
        if not self.status.picker_uri:
            return
        persistent_notification.async_create(
            self._hass,
            "Open the official Picker, select "
            + (
                "photos and videos"
                if self._include_videos
                else "photos only (selected videos will be skipped)"
            )
            + ", then confirm the selection. "
            f"[Open Google Photos]({self.status.picker_uri})",
            title="Google Photos selection required",
            notification_id=PERSISTENT_NOTIFICATION_ID,
        )

    @callback
    def _notify(self) -> None:
        for listener in self._listeners:
            listener()


def _safe_item_error(err: Exception) -> str:
    """Keep actionable API detail without logging item identifiers or paths."""
    if isinstance(err, ApiError) and str(err):
        return f"{type(err).__name__}: {err}"[:256]
    return type(err).__name__
