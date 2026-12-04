"""Constants for Google Photos Local Importer."""

from __future__ import annotations

from enum import StrEnum
from typing import Final

DOMAIN: Final = "google_photos_local_importer"
NAME: Final = "Google Photos Local Importer"
CONFIG_ENTRY_VERSION: Final = 2

PLATFORMS: Final = ("button", "number", "select", "sensor", "switch", "text", "update")

PICKER_API_BASE: Final = "https://photospicker.googleapis.com/v1"
GOOGLE_AUTH_URL: Final = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL: Final = "https://oauth2.googleapis.com/token"
PICKER_SCOPE: Final = "https://www.googleapis.com/auth/photospicker.mediaitems.readonly"
PRIVACY_URL: Final = (
    "https://github.com/theangi/ha-google-photos-importer/blob/main/PRIVACY.md"
)
MAX_PICKER_ITEMS: Final = 2_000
PICKER_PAGE_SIZE: Final = 100
DEFAULT_DOWNLOAD_CONCURRENCY: Final = 4

CONF_MEDIA_DIR: Final = "media_dir"
CONF_ROOT_FOLDER: Final = "root_folder"
CONF_STORAGE_PATH: Final = "storage_path"
CONF_GITHUB_RELEASE_TOKEN: Final = "github_release_token"
CONF_HISTORY_MODE: Final = "history_mode"
CONF_CUSTOM_WINDOW_DAYS: Final = "custom_window_days"
CONF_MINIMUM_PHOTOS: Final = "minimum_photos"
CONF_MAX_WINDOW_DAYS: Final = "max_window_days"
CONF_AUTO_EXPAND: Final = "auto_expand_window"
CONF_YEAR_FILTER: Final = "year_filter"
CONF_EXACT_YEARS_AGO: Final = "exact_years_ago"
CONF_FALLBACK_MODE: Final = "fallback_mode"
CONF_IMPORT_DESTINATION: Final = "import_destination"
CONF_SCREENSAVER_COLLECTION: Final = "screensaver_collection"
CONF_DOWNLOAD_CONCURRENCY: Final = "download_concurrency"
CONF_ALBUM_SLIDESHOW_ENTRY_IDS: Final = "album_slideshow_entry_ids"
LEGACY_CONF_INCLUDE_CURRENT_YEAR: Final = "include_current_year"

DEFAULT_MEDIA_DIR: Final = "local"
DEFAULT_ROOT_FOLDER: Final = "photo-frame"
DEFAULT_COLLECTION: Final = "normale"
DEFAULT_COLLECTIONS: Final = (
    "normale",
    "natale",
    "vacanze",
    "compleanni",
    "preferite",
)

DEFAULT_CUSTOM_WINDOW_DAYS: Final = 7
DEFAULT_MINIMUM_PHOTOS: Final = 20
DEFAULT_MAX_WINDOW_DAYS: Final = 21
MAX_CONFIGURABLE_WINDOW_DAYS: Final = 60
WINDOW_EXPANSION_STEP_DAYS: Final = 7
DAILY_REFRESH_HOUR: Final = 0
DAILY_REFRESH_MINUTE: Final = 5

ATTR_PICKER_URI: Final = "picker_uri"
ATTR_EXPIRES_AT: Final = "expires_at"
ATTR_DESTINATION: Final = "destination"
ATTR_PROGRESS: Final = "progress"
ATTR_IMPORTED: Final = "imported"
ATTR_SKIPPED: Final = "skipped"
ATTR_FAILED: Final = "failed"

DATA_RUNTIME: Final = "runtime"
PERSISTENT_NOTIFICATION_ID: Final = f"{DOMAIN}_picker"

RENDERABLE_IMAGE_MIME_TYPES: Final = frozenset(
    {
        "image/bmp",
        "image/gif",
        "image/jpeg",
        "image/png",
        "image/webp",
    }
)

IMAGE_EXTENSION_BY_MIME: Final = {
    "image/avif": ".avif",
    "image/bmp": ".bmp",
    "image/gif": ".gif",
    "image/heic": ".heic",
    "image/heif": ".heif",
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/tiff": ".tiff",
    "image/webp": ".webp",
}

VIDEO_EXTENSION_BY_MIME: Final = {
    "video/3gpp": ".3gp",
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/webm": ".webm",
    "video/x-m4v": ".m4v",
    "video/x-matroska": ".mkv",
}


class HistoryMode(StrEnum):
    """Supported history matching modes."""

    SAME_DAY = "same_day"
    DAYS_3 = "3_days"
    DAYS_7 = "7_days"
    DAYS_14 = "14_days"
    CUSTOM_DAYS = "custom_days"
    SAME_CALENDAR_WEEK = "same_calendar_week"


class YearFilter(StrEnum):
    """Supported historical year filters."""

    ALL_PREVIOUS_YEARS = "all_previous_years"
    LAST_3_YEARS = "last_3_years"
    LAST_5_YEARS = "last_5_years"
    LAST_10_YEARS = "last_10_years"
    EXACT_YEARS_AGO = "exact_years_ago"


class FallbackMode(StrEnum):
    """Fallback behavior for sparse history views."""

    NORMAL_COLLECTION = "normal_collection"
    NO_FALLBACK = "no_fallback"


class ImportState(StrEnum):
    """Durable importer states."""

    IDLE = "idle"
    CREATING_SESSION = "creating_session"
    WAITING_FOR_SELECTION = "waiting_for_selection"
    LOGIN_REQUIRED = "login_required"
    LISTING = "listing"
    DOWNLOADING = "downloading"
    COMPLETED = "completed"
    PARTIAL = "partial"
    CANCELLED = "cancelled"
    EXPIRED = "expired"
    ERROR = "error"


class MediaKind(StrEnum):
    """Local media kinds."""

    PHOTO = "photo"
    VIDEO = "video"


class FallbackKind(StrEnum):
    """On This Week result source."""

    HISTORICAL = "historical"
    FALLBACK = "fallback"


DEFAULT_OPTIONS: Final = {
    CONF_HISTORY_MODE: HistoryMode.DAYS_7,
    CONF_CUSTOM_WINDOW_DAYS: DEFAULT_CUSTOM_WINDOW_DAYS,
    CONF_MINIMUM_PHOTOS: DEFAULT_MINIMUM_PHOTOS,
    CONF_MAX_WINDOW_DAYS: DEFAULT_MAX_WINDOW_DAYS,
    CONF_AUTO_EXPAND: True,
    CONF_YEAR_FILTER: YearFilter.ALL_PREVIOUS_YEARS,
    CONF_EXACT_YEARS_AGO: "1",
    CONF_FALLBACK_MODE: FallbackMode.NORMAL_COLLECTION,
    CONF_IMPORT_DESTINATION: DEFAULT_COLLECTION,
    CONF_SCREENSAVER_COLLECTION: DEFAULT_COLLECTION,
    CONF_DOWNLOAD_CONCURRENCY: DEFAULT_DOWNLOAD_CONCURRENCY,
    CONF_MEDIA_DIR: DEFAULT_MEDIA_DIR,
    CONF_ROOT_FOLDER: DEFAULT_ROOT_FOLDER,
    CONF_ALBUM_SLIDESHOW_ENTRY_IDS: "",
}
