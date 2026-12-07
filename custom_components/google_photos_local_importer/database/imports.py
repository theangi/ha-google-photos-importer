"""Durable Picker import-session persistence operations."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from ..const import ImportState
from .base import DatabaseBase, utcnow

_ACTIVE_IMPORT_STATES = {
    ImportState.CREATING_SESSION,
    ImportState.WAITING_FOR_SELECTION,
    ImportState.LISTING,
    ImportState.DOWNLOADING,
    ImportState.FINALIZING,
}


class ImportDatabaseOperations(DatabaseBase):
    """Persist resumable Picker session and selected-item state."""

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
        now = utcnow()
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
            "updated_at": utcnow(),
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
            (session_id, google_id, state, error, utcnow()),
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
