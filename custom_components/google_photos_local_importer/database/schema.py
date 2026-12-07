"""SQLite schema creation and migrations."""

from __future__ import annotations

import sqlite3

SCHEMA_VERSION = 1


def migrate(connection: sqlite3.Connection) -> None:
    """Apply forward-only schema migrations to an open connection."""
    current = int(connection.execute("PRAGMA user_version").fetchone()[0])
    if current > SCHEMA_VERSION:
        msg = (
            f"Database schema {current} is newer than supported schema {SCHEMA_VERSION}"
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
