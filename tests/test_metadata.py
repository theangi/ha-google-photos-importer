"""EXIF and Google capture-time priority tests."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image

from custom_components.google_photos_local_importer.const import MediaKind
from custom_components.google_photos_local_importer.metadata import (
    extract_capture_metadata,
)
from custom_components.google_photos_local_importer.models import PickedMediaItem


def picked(create_time: datetime) -> PickedMediaItem:
    """Return Picker metadata with a deliberately different Google date."""
    return PickedMediaItem(
        google_id="metadata",
        create_time=create_time,
        kind=MediaKind.PHOTO,
        base_url="https://lh3.googleusercontent.com/test",
        mime_type="image/jpeg",
        filename="photo.jpg",
        width=10,
        height=10,
        raw={},
    )


def test_exif_datetime_original_has_priority(tmp_path: Path) -> None:
    """EXIF DateTimeOriginal and OffsetTimeOriginal beat Google createTime."""
    path = tmp_path / "exif.jpg"
    image = Image.new("RGB", (10, 10), "red")
    exif = image.getexif()
    exif[36867] = "2021:04:05 06:07:08"
    exif[36881] = "+02:00"
    image.save(path, exif=exif)

    result = extract_capture_metadata(
        path,
        picked(datetime(2020, 1, 1, tzinfo=UTC)),
        ZoneInfo("Europe/Rome"),
    )
    assert result.source == "exif_datetime_original"
    assert result.capture_datetime.isoformat() == "2021-04-05T06:07:08+02:00"
    assert result.month_day_key == 405


def test_google_create_time_is_never_download_time(tmp_path: Path) -> None:
    """Unreadable EXIF falls back to Google's capture time in HA timezone."""
    path = tmp_path / "not-an-image.jpg"
    path.write_bytes(b"not an image")
    result = extract_capture_metadata(
        path,
        picked(datetime(2019, 12, 31, 23, 30, tzinfo=UTC)),
        ZoneInfo("Europe/Rome"),
    )
    assert result.source == "google_create_time"
    assert result.capture_date.isoformat() == "2020-01-01"
