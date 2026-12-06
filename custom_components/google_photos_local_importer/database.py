"""SQLite persistence for Google Photos Local Importer."""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeVar

from homeassistant.core import HomeAssistant

from .const import ImportState, MediaKind
from .models import AssetRecord, PickedMediaItem, StagedAsset

SCHEMA_VERSION = 1
_T = TypeVar("_T")


class LibraryDatabase:
    """Own the integration's SQLite database and serialize all access."""

    def __init__(self, hass: HomeAssistant, path: Path) -> None:
        """Initialize the database wrapper."""
        self._hass = hass
        self.path = path
        self._connection: sqlite3.Connection | None = None
        self._lock = asyncio.Lock()

    async def async_open(self) -> None:
        """Open the database and apply migrations."""
        async with self._lock:
            await self._hass.async_add_executor_job(self._open)

    def _open(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(
            self.path,
            timeout=30,
            isolation_level=None,
            check_same_thread=False,
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA synchronous = NORMAL")
        connection.execute("PRAGMA busy_timeout = 30000")
        self._connection = connection
        self._migrate()

    def _migrate(self) -> None:
        connection = self._require_connection()
        current = int(connection.execute("PRAGMA user_version").fetchone()[0])
        if current > SCHEMA_VERSION:
            msg = (
                f"Database schema {current} is newer than supported "
                f"schema {SCHEMA_VERSION}"
            )
            raise RuntimeError(msg)
        if current == 0:
            connection.executescript(
                """
                BEGIN IMMEDIATE;
                CREATE TABLE assets (
                    id INTEGER PRIMARY KEY,
                    sha256 TEXT NOT NULL UNIQUE,
                    filename TEXT NOT NULL,
                    local_path TEXT NOT NULL UNIQUE,
                    mime_type TEXT NOT NULL,
                    media_kind TEXT NOT NULL CHECK(media_kind IN ('photo', 'video')),
                    renderable INTEGER NOT NULL CHECK(renderable IN (0, 1)),
                    capture_datetime TEXT NOT NULL,
                    capture_date TEXT NOT NULL,
                    capture_year INTEGER NOT NULL,
                    capture_month INTEGER NOT NULL,
                    capture_day INTEGER NOT NULL,
                    day_of_year INTEGER NOT NULL,
                    month_day_key INTEGER NOT NULL,
                    iso_week INTEGER NOT NULL,
                    capture_source TEXT NOT NULL,
                    width INTEGER,
                    height INTEGER,
                    byte_size INTEGER NOT NULL CHECK(byte_size >= 0),
                    imported_at TEXT NOT NULL
                );

                CREATE TABLE google_media_items (
                    google_media_item_id TEXT PRIMARY KEY,
                    asset_id INTEGER NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
                    first_seen_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL
                );

                CREATE TABLE imports (
                    session_id TEXT PRIMARY KEY,
                    state TEXT NOT NULL,
                    destination TEXT NOT NULL DEFAULT '',
                    picker_uri TEXT,
                    expire_time TEXT NOT NULL,
                    selected_count INTEGER NOT NULL DEFAULT 0,
                    imported_count INTEGER NOT NULL DEFAULT 0,
                    deduplicated_count INTEGER NOT NULL DEFAULT 0,
                    skipped_count INTEGER NOT NULL DEFAULT 0,
                    failed_count INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE import_items (
                    session_id TEXT NOT NULL
                        REFERENCES imports(session_id) ON DELETE CASCADE,
                    google_media_item_id TEXT NOT NULL,
                    state TEXT NOT NULL,
                    error TEXT,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY(session_id, google_media_item_id)
                );

                CREATE INDEX idx_assets_capture_year ON assets(capture_year);
                CREATE INDEX idx_assets_kind_renderable
                    ON assets(media_kind, renderable);
                CREATE INDEX idx_google_media_asset
                    ON google_media_items(asset_id);
                CREATE INDEX idx_imports_state ON imports(state);
                PRAGMA user_version = 1;
                COMMIT;
                """
            )

    async def async_close(self) -> None:
        """Checkpoint and close the database."""
        async with self._lock:
            await self._hass.async_add_executor_job(self._close)

    def _close(self) -> None:
        if self._connection is None:
            return
        self._connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self._connection.close()
        self._connection = None

    async def _async_call(self, func: Callable[..., _T], *args: Any) -> _T:
        async with self._lock:
            return await self._hass.async_add_executor_job(func, *args)

    def _require_connection(self) -> sqlite3.Connection:
        if self._connection is None:
            msg = "Database is not open"
            raise RuntimeError(msg)
        return self._connection

    async def async_asset_for_google_id(self, google_id: str) -> AssetRecord | None:
        """Find an asset already associated with a Google media item."""
        return await self._async_call(self._asset_for_google_id, google_id)

    def _asset_for_google_id(self, google_id: str) -> AssetRecord | None:
        row = (
            self._require_connection()
            .execute(
                """
            SELECT a.* FROM assets a
            JOIN google_media_items g ON g.asset_id = a.id
            WHERE g.google_media_item_id = ?
            """,
                (google_id,),
            )
            .fetchone()
        )
        return _asset_from_row(row) if row is not None else None

    async def async_asset_for_sha256(self, sha256: str) -> AssetRecord | None:
        """Find an asset by its content hash."""
        return await self._async_call(self._asset_for_sha256, sha256)

    def _asset_for_sha256(self, sha256: str) -> AssetRecord | None:
        row = (
            self._require_connection()
            .execute("SELECT * FROM assets WHERE sha256 = ?", (sha256,))
            .fetchone()
        )
        return _asset_from_row(row) if row is not None else None

    async def async_mark_google_item_seen(self, google_id: str) -> None:
        """Update the local dedup index when a selected item is already stored."""
        await self._async_call(self._mark_google_item_seen, google_id)

    def _mark_google_item_seen(self, google_id: str) -> None:
        self._require_connection().execute(
            "UPDATE google_media_items SET last_seen_at = ? "
            "WHERE google_media_item_id = ?",
            (_utcnow(), google_id),
        )

    async def async_register_asset(
        self,
        picked: PickedMediaItem,
        staged: StagedAsset,
        final_path: Path,
    ) -> tuple[AssetRecord, bool]:
        """Insert or deduplicate a local media item."""
        return await self._async_call(self._register_asset, picked, staged, final_path)

    def _register_asset(
        self,
        picked: PickedMediaItem,
        staged: StagedAsset,
        final_path: Path,
    ) -> tuple[AssetRecord, bool]:
        connection = self._require_connection()
        now = _utcnow()
        inserted = False
        connection.execute("BEGIN IMMEDIATE")
        try:
            existing = connection.execute(
                "SELECT * FROM assets WHERE sha256 = ?", (staged.sha256,)
            ).fetchone()
            if existing is None:
                cursor = connection.execute(
                    """
                    INSERT INTO assets(
                        sha256, filename, local_path, mime_type, media_kind,
                        renderable, capture_datetime, capture_date, capture_year,
                        capture_month, capture_day, day_of_year, month_day_key,
                        iso_week, capture_source, width, height, byte_size, imported_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        staged.sha256,
                        picked.filename,
                        str(final_path),
                        staged.mime_type,
                        staged.kind,
                        int(staged.renderable),
                        staged.capture.capture_datetime.isoformat(),
                        staged.capture.capture_date.isoformat(),
                        staged.capture.capture_date.year,
                        staged.capture.capture_date.month,
                        staged.capture.capture_date.day,
                        staged.capture.day_of_year,
                        staged.capture.month_day_key,
                        staged.capture.iso_week,
                        staged.capture.source,
                        picked.width,
                        picked.height,
                        staged.byte_size,
                        now,
                    ),
                )
                if cursor.lastrowid is None:
                    raise RuntimeError("SQLite did not return an asset ID")
                asset_id = cursor.lastrowid
                inserted = True
            else:
                asset_id = int(existing["id"])
            connection.execute(
                """
                INSERT INTO google_media_items(
                    google_media_item_id, asset_id, first_seen_at, last_seen_at
                ) VALUES (?, ?, ?, ?)
                ON CONFLICT(google_media_item_id) DO UPDATE SET
                    asset_id = excluded.asset_id,
                    last_seen_at = excluded.last_seen_at
                """,
                (picked.google_id, asset_id, now, now),
            )
            row = connection.execute(
                "SELECT * FROM assets WHERE id = ?", (asset_id,)
            ).fetchone()
            connection.execute("COMMIT")
        except Exception:
            connection.execute("ROLLBACK")
            raise
        assert row is not None
        return _asset_from_row(row), inserted

    async def async_all_assets(self) -> list[AssetRecord]:
        """Return all indexed local media."""
        return await self._async_call(self._all_assets)

    async def async_delete_asset(self, asset_id: int) -> Path | None:
        """Remove one indexed asset and its Google media associations."""
        return await self._async_call(self._delete_asset, asset_id)

    def _delete_asset(self, asset_id: int) -> Path | None:
        connection = self._require_connection()
        row = connection.execute(
            "SELECT local_path FROM assets WHERE id = ?", (asset_id,)
        ).fetchone()
        if row is None:
            return None
        connection.execute("BEGIN IMMEDIATE")
        try:
            connection.execute("DELETE FROM assets WHERE id = ?", (asset_id,))
            connection.execute("COMMIT")
        except Exception:
            connection.execute("ROLLBACK")
            raise
        return Path(row["local_path"])

    def _all_assets(self) -> list[AssetRecord]:
        rows = self._require_connection().execute("SELECT * FROM assets ORDER BY id")
        return [_asset_from_row(row) for row in rows]

    async def async_library_stats(self) -> dict[str, int]:
        """Return counts and byte totals without scanning the filesystem."""
        return await self._async_call(self._library_stats)

    def _library_stats(self) -> dict[str, int]:
        row = (
            self._require_connection()
            .execute(
                """
            SELECT
                COUNT(*) AS assets,
                COALESCE(SUM(byte_size), 0) AS bytes,
                SUM(CASE WHEN media_kind = 'photo' THEN 1 ELSE 0 END) AS photos,
                SUM(CASE WHEN media_kind = 'video' THEN 1 ELSE 0 END) AS videos,
                SUM(CASE WHEN media_kind = 'photo' AND renderable = 0 THEN 1 ELSE 0 END)
                    AS unsupported_photos
            FROM assets
            """
            )
            .fetchone()
        )
        assert row is not None
        return {key: int(row[key] or 0) for key in row.keys()}  # noqa: SIM118

    async def async_save_import(
        self,
        session_id: str,
        state: ImportState,
        picker_uri: str | None,
        expire_time: datetime,
    ) -> None:
        """Create or update a durable import session."""
        await self._async_call(
            self._save_import,
            session_id,
            state,
            picker_uri,
            expire_time,
        )

    def _save_import(
        self,
        session_id: str,
        state: ImportState,
        picker_uri: str | None,
        expire_time: datetime,
    ) -> None:
        now = _utcnow()
        self._require_connection().execute(
            """
            INSERT INTO imports(
                session_id, state, destination, picker_uri, expire_time,
                created_at, updated_at
            ) VALUES (?, ?, '', ?, ?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET
                state = excluded.state,
                picker_uri = excluded.picker_uri,
                expire_time = excluded.expire_time,
                updated_at = excluded.updated_at
            """,
            (
                session_id,
                state,
                picker_uri,
                expire_time.isoformat(),
                now,
                now,
            ),
        )

    async def async_update_import(
        self,
        session_id: str,
        *,
        state: ImportState,
        selected: int | None = None,
        imported: int | None = None,
        deduplicated: int | None = None,
        skipped: int | None = None,
        failed: int | None = None,
        error: str | None = None,
        clear_picker_uri: bool = False,
    ) -> None:
        """Update import progress and outcome."""
        await self._async_call(
            self._update_import,
            session_id,
            state,
            selected,
            imported,
            deduplicated,
            skipped,
            failed,
            error,
            clear_picker_uri,
        )

    def _update_import(
        self,
        session_id: str,
        state: ImportState,
        selected: int | None,
        imported: int | None,
        deduplicated: int | None,
        skipped: int | None,
        failed: int | None,
        error: str | None,
        clear_picker_uri: bool,
    ) -> None:
        values: dict[str, Any] = {
            "state": state,
            "updated_at": _utcnow(),
            "last_error": error,
        }
        optional = {
            "selected_count": selected,
            "imported_count": imported,
            "deduplicated_count": deduplicated,
            "skipped_count": skipped,
            "failed_count": failed,
        }
        values.update(
            {key: value for key, value in optional.items() if value is not None}
        )
        if clear_picker_uri:
            values["picker_uri"] = None
        assignments = ", ".join(f"{key} = ?" for key in values)
        self._require_connection().execute(
            f"UPDATE imports SET {assignments} WHERE session_id = ?",
            (*values.values(), session_id),
        )

    async def async_update_import_item(
        self, session_id: str, google_id: str, state: str, error: str | None = None
    ) -> None:
        """Persist one selected item's import state."""
        await self._async_call(
            self._update_import_item, session_id, google_id, state, error
        )

    def _update_import_item(
        self, session_id: str, google_id: str, state: str, error: str | None
    ) -> None:
        self._require_connection().execute(
            """
            INSERT INTO import_items(
                session_id, google_media_item_id, state, error, updated_at
            ) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(session_id, google_media_item_id) DO UPDATE SET
                state = excluded.state,
                error = excluded.error,
                updated_at = excluded.updated_at
            """,
            (session_id, google_id, state, error, _utcnow()),
        )

    async def async_resumable_import(self) -> dict[str, Any] | None:
        """Return the newest unfinished import, if any."""
        return await self._async_call(self._resumable_import)

    def _resumable_import(self) -> dict[str, Any] | None:
        placeholders = ",".join("?" for _ in _ACTIVE_IMPORT_STATES)
        row = (
            self._require_connection()
            .execute(
                f"""
            SELECT * FROM imports
            WHERE state IN ({placeholders})
            ORDER BY created_at DESC LIMIT 1
            """,
                tuple(_ACTIVE_IMPORT_STATES),
            )
            .fetchone()
        )
        return dict(row) if row is not None else None

    async def async_delete_import(self, session_id: str) -> None:
        """Delete a finished session instead of retaining import history."""
        await self._async_call(self._delete_import, session_id)

    def _delete_import(self, session_id: str) -> None:
        self._require_connection().execute(
            "DELETE FROM imports WHERE session_id = ?", (session_id,)
        )

    async def async_delete_all_data(self) -> list[Path]:
        """Remove all library rows and return asset paths for deletion."""
        return await self._async_call(self._delete_all_data)

    def _delete_all_data(self) -> list[Path]:
        connection = self._require_connection()
        paths = [
            Path(row[0]) for row in connection.execute("SELECT local_path FROM assets")
        ]
        connection.execute("BEGIN IMMEDIATE")
        try:
            connection.execute("DELETE FROM import_items")
            connection.execute("DELETE FROM imports")
            connection.execute("DELETE FROM google_media_items")
            connection.execute("DELETE FROM assets")
            connection.execute("COMMIT")
        except Exception:
            connection.execute("ROLLBACK")
            raise
        return paths


_ACTIVE_IMPORT_STATES = {
    ImportState.CREATING_SESSION,
    ImportState.WAITING_FOR_SELECTION,
    ImportState.LISTING,
    ImportState.DOWNLOADING,
    ImportState.FINALIZING,
}


def _utcnow() -> str:
    return datetime.now(UTC).isoformat()


def _asset_from_row(row: sqlite3.Row) -> AssetRecord:
    return AssetRecord(
        asset_id=int(row["id"]),
        sha256=str(row["sha256"]),
        filename=str(row["filename"]),
        local_path=Path(row["local_path"]),
        mime_type=str(row["mime_type"]),
        kind=MediaKind(row["media_kind"]),
        renderable=bool(row["renderable"]),
        capture_datetime=datetime.fromisoformat(row["capture_datetime"]),
        capture_date=datetime.fromisoformat(row["capture_date"]).date(),
        capture_year=int(row["capture_year"]),
        capture_month=int(row["capture_month"]),
        capture_day=int(row["capture_day"]),
        day_of_year=int(row["day_of_year"]),
        month_day_key=int(row["month_day_key"]),
        iso_week=int(row["iso_week"]),
        capture_source=str(row["capture_source"]),
        width=int(row["width"]) if row["width"] is not None else None,
        height=int(row["height"]) if row["height"] is not None else None,
        byte_size=int(row["byte_size"]),
    )
