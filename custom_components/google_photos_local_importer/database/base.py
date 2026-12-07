"""SQLite connection lifecycle and serialized executor access."""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeVar

from homeassistant.core import HomeAssistant

from .schema import migrate

_T = TypeVar("_T")


class DatabaseBase:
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
        migrate(self._require_connection())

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


def utcnow() -> str:
    """Return the current UTC time as an ISO timestamp."""
    return datetime.now(UTC).isoformat()
