"""Data models for Google Photos Local Importer."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from .const import ImportState, MediaKind


class ImporterError(Exception):
    """Base importer error."""


class AuthenticationError(ImporterError):
    """Google rejected the current OAuth credentials."""


class ApiError(ImporterError):
    """Google Picker API returned an unexpected response."""

    def __init__(self, message: str, *, status: int | None = None) -> None:
        """Initialize an API error."""
        super().__init__(message)
        self.status = status


class SessionExpiredError(ApiError):
    """The Picker session expired."""


class ImportAlreadyRunningError(ImporterError):
    """An import is already active."""


class StorageError(ImporterError):
    """Local storage is unavailable or unsafe."""


class InvalidMediaError(ImporterError):
    """Downloaded content did not match the declared media type."""


@dataclass(frozen=True, slots=True)
class PollingConfig:
    """Polling guidance supplied by Google."""

    interval_seconds: float
    timeout_seconds: float


@dataclass(frozen=True, slots=True)
class PickingSession:
    """Google Photos Picker session."""

    session_id: str
    picker_uri: str | None
    expire_time: datetime
    media_items_set: bool
    polling: PollingConfig | None


@dataclass(frozen=True, slots=True)
class PickedMediaItem:
    """Media item selected by the user."""

    google_id: str
    create_time: datetime
    kind: MediaKind
    base_url: str
    mime_type: str
    filename: str
    width: int | None
    height: int | None
    raw: dict[str, Any] = field(repr=False, compare=False)


@dataclass(frozen=True, slots=True)
class CaptureMetadata:
    """Resolved capture metadata."""

    capture_datetime: datetime
    capture_date: date
    source: str
    day_of_year: int
    month_day_key: int
    iso_week: int


@dataclass(frozen=True, slots=True)
class StagedAsset:
    """Validated asset staged for database insertion."""

    path: Path
    sha256: str
    byte_size: int
    mime_type: str
    extension: str
    kind: MediaKind
    renderable: bool
    capture: CaptureMetadata


@dataclass(slots=True)
class ImportSummary:
    """Counts for a completed or partial import."""

    selected: int = 0
    imported: int = 0
    deduplicated: int = 0
    skipped: int = 0
    failed: int = 0
    photos: int = 0
    videos: int = 0
    errors: list[str] = field(default_factory=list)


@dataclass(slots=True)
class RuntimeStatus:
    """Status exposed through Home Assistant entities."""

    state: ImportState = ImportState.IDLE
    picker_uri: str | None = None
    expires_at: datetime | None = None
    destination: str | None = None
    progress: float = 0.0
    current: int = 0
    total: int = 0
    last_error: str | None = None
    last_import_at: datetime | None = None
    last_summary: ImportSummary = field(default_factory=ImportSummary)


@dataclass(frozen=True, slots=True)
class HistorySelection:
    """Materialized On This Week selection."""

    asset_ids: tuple[int, ...]
    historical_count: int
    fallback_count: int
    years: tuple[int, ...]
    base_window_days: int
    effective_window_days: int
    window_start: date
    window_end: date
    mode: str


@dataclass(frozen=True, slots=True)
class AssetRecord:
    """Database representation of a local asset."""

    asset_id: int
    sha256: str
    filename: str
    local_path: Path
    mime_type: str
    kind: MediaKind
    renderable: bool
    capture_datetime: datetime
    capture_date: date
    capture_year: int
    capture_month: int
    capture_day: int
    day_of_year: int
    month_day_key: int
    iso_week: int
    capture_source: str
    width: int | None
    height: int | None
    byte_size: int


@dataclass(frozen=True, slots=True)
class HistoryOptions:
    """Validated options used to build On This Week."""

    mode: str
    custom_window_days: int
    minimum_photos: int
    max_window_days: int
    auto_expand: bool
    include_current_year: bool
    year_filter: str
    exact_years_ago: tuple[int, ...]
    fallback_mode: str
