"""Capture date extraction and normalization."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from PIL import Image, UnidentifiedImageError

from .models import CaptureMetadata, PickedMediaItem

_LOGGER = logging.getLogger(__name__)

_EXIF_DATETIME_ORIGINAL = 36867
_EXIF_DATETIME_DIGITIZED = 36868
_EXIF_DATETIME = 306
_EXIF_OFFSET_TIME = 36880
_EXIF_OFFSET_TIME_ORIGINAL = 36881
_EXIF_SUBSEC_TIME_ORIGINAL = 37521


def extract_capture_metadata(
    path: Path,
    picked: PickedMediaItem,
    local_timezone: Any,
) -> CaptureMetadata:
    """Resolve capture time without ever using download time.

    EXIF DateTimeOriginal wins. Google Picker's mediaFile metadata createTime is
    the documented fallback and is also used for videos and unreadable EXIF.
    """
    capture_datetime: datetime | None = None
    source = "google_create_time"

    if picked.kind.value == "photo":
        capture_datetime = _extract_exif_datetime(path, local_timezone)
        if capture_datetime is not None:
            source = "exif_datetime_original"

    if capture_datetime is None:
        capture_datetime = picked.create_time
        if capture_datetime.tzinfo is None:
            capture_datetime = capture_datetime.replace(tzinfo=UTC)
        capture_datetime = capture_datetime.astimezone(local_timezone)

    capture_date = capture_datetime.date()
    return CaptureMetadata(
        capture_datetime=capture_datetime,
        capture_date=capture_date,
        source=source,
        day_of_year=capture_date.timetuple().tm_yday,
        month_day_key=capture_date.month * 100 + capture_date.day,
        iso_week=capture_date.isocalendar().week,
    )


def _extract_exif_datetime(path: Path, local_timezone: Any) -> datetime | None:
    try:
        with Image.open(path) as image:
            exif = image.getexif()
            if not exif:
                return None
            raw_datetime = _first_text(
                exif,
                _EXIF_DATETIME_ORIGINAL,
                _EXIF_DATETIME_DIGITIZED,
                _EXIF_DATETIME,
            )
            if raw_datetime is None:
                return None
            parsed = datetime.strptime(raw_datetime.strip(), "%Y:%m:%d %H:%M:%S")
            subsecond = _first_text(exif, _EXIF_SUBSEC_TIME_ORIGINAL)
            if subsecond and subsecond.isdigit():
                parsed = parsed.replace(microsecond=int((subsecond[:6]).ljust(6, "0")))
            offset = _first_text(
                exif,
                _EXIF_OFFSET_TIME_ORIGINAL,
                _EXIF_OFFSET_TIME,
            )
            if offset:
                try:
                    parsed = datetime.fromisoformat(
                        f"{parsed.isoformat()}{offset.strip()}"
                    )
                except ValueError:
                    _LOGGER.debug("Ignoring malformed EXIF UTC offset")
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=local_timezone)
            return parsed.astimezone(local_timezone)
    except OSError, TypeError, ValueError, UnidentifiedImageError:
        _LOGGER.debug("No usable EXIF capture timestamp in %s", path.name)
        return None


def _first_text(exif: Image.Exif, *tags: int) -> str | None:
    for tag in tags:
        value = exif.get(tag)
        if isinstance(value, bytes):
            value = value.decode(errors="replace")
        if isinstance(value, str) and value.strip():
            return value
    return None
