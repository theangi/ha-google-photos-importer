"""Constants for Google Photos Local Importer."""

from __future__ import annotations

from enum import StrEnum
from typing import Final

DOMAIN: Final = "google_photos_local_importer"
NAME: Final = "Google Photos Local Importer"
CONFIG_ENTRY_VERSION: Final = 2
GALLERY_PANEL_PATH: Final = "google-photos"
GALLERY_STATIC_PATH: Final = "/google_photos_local_importer"
GALLERY_API_PATH: Final = "/api/google_photos_local_importer/gallery"
GALLERY_VERSION_API_PATH: Final = "/api/google_photos_local_importer/version"
GALLERY_PAGE_SIZE: Final = 48

PLATFORMS: Final = ("button", "sensor", "update")

# Entities removed from the importer when the old history/view features ended.
RETIRED_ENTITY_KEYS: Final = frozenset(
    {
        "refresh_on_this_week",
        "rebuild_views",
        "history_window_days",
        "history_minimum_photos",
        "history_max_window_days",
        "import_destination",
        "history_mode",
        "year_filter",
        "fallback_mode",
        "last_import",
        "last_import_count",
        "on_this_week_count",
        "on_this_week_years",
        "on_this_week_window",
        "history_auto_expand",
        "history_exact_years_ago",
        "screensaver_collection",
    }
)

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
CONF_MEDIA_TYPES: Final = "media_types"
CONF_DOWNLOAD_CONCURRENCY: Final = "download_concurrency"

DEFAULT_MEDIA_DIR: Final = "local"
DEFAULT_ROOT_FOLDER: Final = "photo-frame"
DEFAULT_MEDIA_TYPES: Final = "photos"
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


class ImportState(StrEnum):
    """Durable importer states."""

    IDLE = "idle"
    CREATING_SESSION = "creating_session"
    WAITING_FOR_SELECTION = "waiting_for_selection"
    LOGIN_REQUIRED = "login_required"
    LISTING = "listing"
    DOWNLOADING = "downloading"
    FINALIZING = "finalizing"
    COMPLETED = "completed"
    PARTIAL = "partial"
    CANCELLED = "cancelled"
    EXPIRED = "expired"
    ERROR = "error"


class MediaKind(StrEnum):
    """Local media kinds."""

    PHOTO = "photo"
    VIDEO = "video"


DEFAULT_OPTIONS: Final = {
    CONF_DOWNLOAD_CONCURRENCY: DEFAULT_DOWNLOAD_CONCURRENCY,
    CONF_MEDIA_TYPES: DEFAULT_MEDIA_TYPES,
}
