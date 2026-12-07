"""Asset and media-index persistence operations."""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from ..const import MediaKind
from ..models import AssetRecord, PickedMediaItem, StagedAsset
from .base import DatabaseBase, utcnow


class AssetDatabaseOperations(DatabaseBase):
    """Persist local assets and Google media-item associations."""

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
        return asset_from_row(row) if row is not None else None

    async def async_asset_for_sha256(self, sha256: str) -> AssetRecord | None:
        """Find an asset by its content hash."""
        return await self._async_call(self._asset_for_sha256, sha256)

    def _asset_for_sha256(self, sha256: str) -> AssetRecord | None:
        row = (
            self._require_connection()
            .execute("SELECT * FROM assets WHERE sha256 = ?", (sha256,))
            .fetchone()
        )
        return asset_from_row(row) if row is not None else None

    async def async_mark_google_item_seen(self, google_id: str) -> None:
        """Update the local dedup index when a selected item is already stored."""
        await self._async_call(self._mark_google_item_seen, google_id)

    def _mark_google_item_seen(self, google_id: str) -> None:
        self._require_connection().execute(
            "UPDATE google_media_items SET last_seen_at = ? "
            "WHERE google_media_item_id = ?",
            (utcnow(), google_id),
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
        now = utcnow()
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
        return asset_from_row(row), inserted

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
        return [asset_from_row(row) for row in rows]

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


def asset_from_row(row: sqlite3.Row) -> AssetRecord:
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
