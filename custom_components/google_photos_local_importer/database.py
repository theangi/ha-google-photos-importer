"""SQLite persistence for Google Photos Local Importer."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeVar

from homeassistant.core import HomeAssistant

from .const import DEFAULT_COLLECTIONS, ImportState, MediaKind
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

                CREATE TABLE collections (
                    id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    slug TEXT NOT NULL UNIQUE,
                    system INTEGER NOT NULL DEFAULT 0 CHECK(system IN (0, 1)),
                    created_at TEXT NOT NULL
                );

                CREATE TABLE asset_collections (
                    asset_id INTEGER NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
                    collection_id INTEGER NOT NULL
                        REFERENCES collections(id) ON DELETE CASCADE,
                    added_at TEXT NOT NULL,
                    PRIMARY KEY(asset_id, collection_id)
                );

                CREATE TABLE imports (
                    session_id TEXT PRIMARY KEY,
                    state TEXT NOT NULL,
                    destination TEXT NOT NULL,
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

                CREATE TABLE view_generations (
                    view_name TEXT PRIMARY KEY,
                    generated_for TEXT NOT NULL,
                    asset_ids TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX idx_assets_capture_year ON assets(capture_year);
                CREATE INDEX idx_assets_day_of_year
                    ON assets(day_of_year, capture_year);
                CREATE INDEX idx_assets_month_day_year
                    ON assets(month_day_key, capture_year, renderable, media_kind);
                CREATE INDEX idx_assets_iso_week_year
                    ON assets(iso_week, capture_year, renderable, media_kind);
                CREATE INDEX idx_assets_kind_renderable
                    ON assets(media_kind, renderable);
                CREATE INDEX idx_google_media_asset
                    ON google_media_items(asset_id);
                CREATE INDEX idx_asset_collections_collection
                    ON asset_collections(collection_id, asset_id);
                CREATE INDEX idx_imports_state ON imports(state);
                PRAGMA user_version = 1;
                COMMIT;
                """
            )
        now = _utcnow()
        connection.execute("BEGIN IMMEDIATE")
        try:
            for name in DEFAULT_COLLECTIONS:
                connection.execute(
                    """
                    INSERT INTO collections(name, slug, system, created_at)
                    VALUES (?, ?, 1, ?)
                    ON CONFLICT(name) DO NOTHING
                    """,
                    (name, name, now),
                )
            connection.execute("COMMIT")
        except Exception:
            connection.execute("ROLLBACK")
            raise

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

    async def async_list_collections(self) -> list[dict[str, Any]]:
        """Return all local collections."""
        return await self._async_call(self._list_collections)

    def _list_collections(self) -> list[dict[str, Any]]:
        rows = self._require_connection().execute(
            "SELECT id, name, slug, system FROM collections "
            "ORDER BY name COLLATE NOCASE"
        )
        return [dict(row) for row in rows]

    async def async_create_collection(self, name: str, slug: str) -> int:
        """Create a local collection."""
        return await self._async_call(self._create_collection, name, slug)

    def _create_collection(self, name: str, slug: str) -> int:
        cursor = self._require_connection().execute(
            "INSERT INTO collections(name, slug, system, created_at) "
            "VALUES (?, ?, 0, ?)",
            (name, slug, _utcnow()),
        )
        if cursor.lastrowid is None:
            raise RuntimeError("SQLite did not return a collection ID")
        return cursor.lastrowid

    async def async_delete_collection(self, name: str) -> str:
        """Delete a non-system collection and return its slug."""
        return await self._async_call(self._delete_collection, name)

    def _delete_collection(self, name: str) -> str:
        connection = self._require_connection()
        row = connection.execute(
            "SELECT id, slug, system FROM collections WHERE name = ? COLLATE NOCASE",
            (name,),
        ).fetchone()
        if row is None:
            raise KeyError(name)
        if row["system"]:
            raise ValueError("System collections cannot be deleted")
        connection.execute("DELETE FROM collections WHERE id = ?", (row["id"],))
        return str(row["slug"])

    async def async_clear_collection(self, name: str) -> str:
        """Remove all memberships from a collection and return its slug."""
        return await self._async_call(self._clear_collection, name)

    def _clear_collection(self, name: str) -> str:
        connection = self._require_connection()
        row = connection.execute(
            "SELECT id, slug FROM collections WHERE name = ? COLLATE NOCASE",
            (name,),
        ).fetchone()
        if row is None:
            raise KeyError(name)
        connection.execute(
            "DELETE FROM asset_collections WHERE collection_id = ?", (row["id"],)
        )
        return str(row["slug"])

    async def async_collection_slug(self, name: str) -> str:
        """Resolve a collection name to its filesystem slug."""
        return await self._async_call(self._collection_slug, name)

    def _collection_slug(self, name: str) -> str:
        row = (
            self._require_connection()
            .execute(
                "SELECT slug FROM collections WHERE name = ? COLLATE NOCASE", (name,)
            )
            .fetchone()
        )
        if row is None:
            raise KeyError(name)
        return str(row["slug"])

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

    async def async_add_existing_to_collection(
        self, google_id: str, collection: str
    ) -> AssetRecord:
        """Attach an existing Google item to another collection."""
        return await self._async_call(
            self._add_existing_to_collection, google_id, collection
        )

    def _add_existing_to_collection(
        self, google_id: str, collection: str
    ) -> AssetRecord:
        connection = self._require_connection()
        row = connection.execute(
            """
            SELECT a.*, c.id AS collection_id FROM assets a
            JOIN google_media_items g ON g.asset_id = a.id
            CROSS JOIN collections c
            WHERE g.google_media_item_id = ? AND c.name = ? COLLATE NOCASE
            """,
            (google_id, collection),
        ).fetchone()
        if row is None:
            raise KeyError(google_id)
        now = _utcnow()
        connection.execute("BEGIN IMMEDIATE")
        try:
            connection.execute(
                "UPDATE google_media_items SET last_seen_at = ? "
                "WHERE google_media_item_id = ?",
                (now, google_id),
            )
            connection.execute(
                """
                INSERT INTO asset_collections(asset_id, collection_id, added_at)
                VALUES (?, ?, ?)
                ON CONFLICT(asset_id, collection_id) DO NOTHING
                """,
                (row["id"], row["collection_id"], now),
            )
            connection.execute("COMMIT")
        except Exception:
            connection.execute("ROLLBACK")
            raise
        return _asset_from_row(row)

    async def async_register_asset(
        self,
        picked: PickedMediaItem,
        staged: StagedAsset,
        final_path: Path,
        collection: str,
    ) -> tuple[AssetRecord, bool]:
        """Insert or deduplicate an asset and attach it to a collection."""
        return await self._async_call(
            self._register_asset, picked, staged, final_path, collection
        )

    def _register_asset(
        self,
        picked: PickedMediaItem,
        staged: StagedAsset,
        final_path: Path,
        collection: str,
    ) -> tuple[AssetRecord, bool]:
        connection = self._require_connection()
        collection_row = connection.execute(
            "SELECT id FROM collections WHERE name = ? COLLATE NOCASE", (collection,)
        ).fetchone()
        if collection_row is None:
            raise KeyError(collection)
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
            connection.execute(
                """
                INSERT INTO asset_collections(asset_id, collection_id, added_at)
                VALUES (?, ?, ?)
                ON CONFLICT(asset_id, collection_id) DO NOTHING
                """,
                (asset_id, collection_row["id"], now),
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

    async def async_assets_for_collection(self, collection: str) -> list[AssetRecord]:
        """Return all assets in a collection."""
        return await self._async_call(self._assets_for_collection, collection)

    def _assets_for_collection(self, collection: str) -> list[AssetRecord]:
        rows = self._require_connection().execute(
            """
            SELECT a.* FROM assets a
            JOIN asset_collections ac ON ac.asset_id = a.id
            JOIN collections c ON c.id = ac.collection_id
            WHERE c.name = ? COLLATE NOCASE
            ORDER BY a.id
            """,
            (collection,),
        )
        return [_asset_from_row(row) for row in rows]

    async def async_assets_by_ids(self, asset_ids: Sequence[int]) -> list[AssetRecord]:
        """Return assets for IDs while preserving the requested order."""
        if not asset_ids:
            return []
        return await self._async_call(self._assets_by_ids, tuple(asset_ids))

    def _assets_by_ids(self, asset_ids: tuple[int, ...]) -> list[AssetRecord]:
        placeholders = ",".join("?" for _ in asset_ids)
        rows = self._require_connection().execute(
            f"SELECT * FROM assets WHERE id IN ({placeholders})",
            asset_ids,
        )
        by_id = {int(row["id"]): _asset_from_row(row) for row in rows}
        return [by_id[asset_id] for asset_id in asset_ids if asset_id in by_id]

    async def async_query_history(
        self,
        *,
        month_day_keys: Sequence[int] | None,
        iso_week: int | None,
        current_year: int,
        include_current_year: bool,
        minimum_year: int | None,
        exact_years: Sequence[int] | None,
    ) -> list[AssetRecord]:
        """Query renderable historical photographs using indexed metadata."""
        return await self._async_call(
            self._query_history,
            tuple(month_day_keys) if month_day_keys is not None else None,
            iso_week,
            current_year,
            include_current_year,
            minimum_year,
            tuple(exact_years) if exact_years is not None else None,
        )

    def _query_history(
        self,
        month_day_keys: tuple[int, ...] | None,
        iso_week: int | None,
        current_year: int,
        include_current_year: bool,
        minimum_year: int | None,
        exact_years: tuple[int, ...] | None,
    ) -> list[AssetRecord]:
        clauses = [
            "a.media_kind = 'photo'",
            "a.renderable = 1",
            "EXISTS (SELECT 1 FROM asset_collections ac WHERE ac.asset_id = a.id)",
        ]
        params: list[Any] = []
        if month_day_keys is not None:
            if not month_day_keys:
                return []
            placeholders = ",".join("?" for _ in month_day_keys)
            clauses.append(f"a.month_day_key IN ({placeholders})")
            params.extend(month_day_keys)
        elif iso_week is not None:
            clauses.append("a.iso_week = ?")
            params.append(iso_week)
        else:
            raise ValueError("month_day_keys or iso_week is required")
        clauses.append(
            "a.capture_year <= ?" if include_current_year else "a.capture_year < ?"
        )
        params.append(current_year)
        if minimum_year is not None:
            clauses.append("a.capture_year >= ?")
            params.append(minimum_year)
        if exact_years is not None:
            if not exact_years:
                return []
            placeholders = ",".join("?" for _ in exact_years)
            clauses.append(f"a.capture_year IN ({placeholders})")
            params.extend(exact_years)
        sql = "SELECT a.* FROM assets a WHERE " + " AND ".join(clauses)
        sql += " ORDER BY a.capture_date DESC, a.id"
        rows = self._require_connection().execute(sql, params)
        return [_asset_from_row(row) for row in rows]

    async def async_fallback_assets(
        self, excluded_ids: Iterable[int]
    ) -> list[AssetRecord]:
        """Return renderable photos from the normal collection."""
        return await self._async_call(self._fallback_assets, tuple(excluded_ids))

    def _fallback_assets(self, excluded_ids: tuple[int, ...]) -> list[AssetRecord]:
        sql = """
            SELECT a.* FROM assets a
            JOIN asset_collections ac ON ac.asset_id = a.id
            JOIN collections c ON c.id = ac.collection_id
            WHERE c.slug = 'normale'
              AND a.media_kind = 'photo'
              AND a.renderable = 1
        """
        params: list[Any] = []
        if excluded_ids:
            placeholders = ",".join("?" for _ in excluded_ids)
            sql += f" AND a.id NOT IN ({placeholders})"
            params.extend(excluded_ids)
        sql += " ORDER BY a.id"
        rows = self._require_connection().execute(sql, params)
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
        destination: str,
        picker_uri: str | None,
        expire_time: datetime,
    ) -> None:
        """Create or update a durable import session."""
        await self._async_call(
            self._save_import,
            session_id,
            state,
            destination,
            picker_uri,
            expire_time,
        )

    def _save_import(
        self,
        session_id: str,
        state: ImportState,
        destination: str,
        picker_uri: str | None,
        expire_time: datetime,
    ) -> None:
        now = _utcnow()
        self._require_connection().execute(
            """
            INSERT INTO imports(
                session_id, state, destination, picker_uri, expire_time,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET
                state = excluded.state,
                destination = excluded.destination,
                picker_uri = excluded.picker_uri,
                expire_time = excluded.expire_time,
                updated_at = excluded.updated_at
            """,
            (
                session_id,
                state,
                destination,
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

    async def async_latest_import(self) -> dict[str, Any] | None:
        """Return the latest durable import for sensor restoration."""
        return await self._async_call(self._latest_import)

    def _latest_import(self) -> dict[str, Any] | None:
        row = (
            self._require_connection()
            .execute("SELECT * FROM imports ORDER BY created_at DESC LIMIT 1")
            .fetchone()
        )
        return dict(row) if row is not None else None

    async def async_save_view_generation(
        self, view_name: str, generated_for: str, asset_ids: Sequence[int]
    ) -> None:
        """Persist the active materialized view metadata."""
        await self._async_call(
            self._save_view_generation, view_name, generated_for, tuple(asset_ids)
        )

    def _save_view_generation(
        self, view_name: str, generated_for: str, asset_ids: tuple[int, ...]
    ) -> None:
        self._require_connection().execute(
            """
            INSERT INTO view_generations(
                view_name, generated_for, asset_ids, updated_at
            )
            VALUES (?, ?, ?, ?)
            ON CONFLICT(view_name) DO UPDATE SET
                generated_for = excluded.generated_for,
                asset_ids = excluded.asset_ids,
                updated_at = excluded.updated_at
            """,
            (view_name, generated_for, json.dumps(asset_ids), _utcnow()),
        )

    async def async_view_generation(self, view_name: str) -> dict[str, Any] | None:
        """Return materialized view metadata."""
        return await self._async_call(self._view_generation, view_name)

    def _view_generation(self, view_name: str) -> dict[str, Any] | None:
        row = (
            self._require_connection()
            .execute("SELECT * FROM view_generations WHERE view_name = ?", (view_name,))
            .fetchone()
        )
        if row is None:
            return None
        result = dict(row)
        result["asset_ids"] = tuple(json.loads(result["asset_ids"]))
        return result

    async def async_purge_orphans(self) -> list[AssetRecord]:
        """Delete database records for assets with no collection membership."""
        return await self._async_call(self._purge_orphans)

    def _purge_orphans(self) -> list[AssetRecord]:
        connection = self._require_connection()
        rows = list(
            connection.execute(
                """
                SELECT a.* FROM assets a
                WHERE NOT EXISTS(
                    SELECT 1 FROM asset_collections ac WHERE ac.asset_id = a.id
                )
                """
            )
        )
        assets = [_asset_from_row(row) for row in rows]
        if assets:
            connection.executemany(
                "DELETE FROM assets WHERE id = ?",
                [(asset.asset_id,) for asset in assets],
            )
        return assets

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
            connection.execute("DELETE FROM view_generations")
            connection.execute("DELETE FROM asset_collections")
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
