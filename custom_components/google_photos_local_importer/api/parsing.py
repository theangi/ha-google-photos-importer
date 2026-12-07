"""Validation and parsing for Picker API response payloads."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from ..models import (
    ApiError,
    MediaKind,
    PickedMediaItem,
    PickingSession,
    PollingConfig,
)
from ..storage import sanitize_filename
from .security import _safe_identifier, _validate_picker_uri

_DURATION = re.compile(r"^(?P<seconds>\d+(?:\.\d+)?)s$")


def _parse_session(
    payload: dict[str, Any], *, require_picker_uri: bool = False
) -> PickingSession:
    media_items_set = bool(payload.get("mediaItemsSet", False))
    try:
        session_id = str(payload["id"])
        expire_time = _parse_datetime(str(payload["expireTime"]))
        _safe_identifier(session_id)
        raw_picker_uri = payload.get("pickerUri")
        if raw_picker_uri is None:
            if require_picker_uri or not media_items_set:
                raise KeyError("pickerUri")
            picker_uri = None
        else:
            picker_uri = str(raw_picker_uri)
            _validate_picker_uri(picker_uri)
    except (KeyError, TypeError, ValueError) as err:
        raise ApiError("Picker returned an invalid session") from err
    polling_raw = payload.get("pollingConfig")
    polling: PollingConfig | None = None
    if isinstance(polling_raw, dict):
        interval = _parse_duration(
            polling_raw.get("pollInterval"), default=5.0, minimum=0.5
        )
        timeout = _parse_duration(
            polling_raw.get("timeoutIn"), default=300.0, minimum=0.0
        )
        polling = PollingConfig(interval_seconds=interval, timeout_seconds=timeout)
    return PickingSession(
        session_id=session_id,
        picker_uri=picker_uri,
        expire_time=expire_time,
        media_items_set=media_items_set,
        polling=polling,
    )


def _parse_media_item(raw: dict[str, Any]) -> PickedMediaItem:
    try:
        media_file = raw["mediaFile"]
        if not isinstance(media_file, dict):
            raise TypeError
        mime_type = str(media_file["mimeType"]).lower()
        item_type = str(raw["type"]).upper()
        if item_type == "PHOTO":
            kind = MediaKind.PHOTO
            expected_prefix = "image/"
        elif item_type == "VIDEO":
            kind = MediaKind.VIDEO
            expected_prefix = "video/"
        else:
            raise ValueError
        if not mime_type.startswith(expected_prefix):
            raise ValueError
        metadata = media_file.get("mediaFileMetadata") or {}
        width = _optional_int(metadata.get("width"))
        height = _optional_int(metadata.get("height"))
        return PickedMediaItem(
            google_id=str(raw["id"]),
            create_time=_parse_datetime(str(raw["createTime"])),
            kind=kind,
            base_url=str(media_file["baseUrl"]),
            mime_type=mime_type,
            filename=sanitize_filename(str(media_file.get("filename") or "media")),
            width=width,
            height=height,
            raw=raw,
        )
    except (KeyError, TypeError, ValueError) as err:
        raise ApiError("Picker returned malformed media metadata") from err


def _optional_int(value: Any) -> int | None:
    if value is None:
        return None
    result = int(value)
    return result if result >= 0 else None


def _parse_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed


def _parse_duration(value: Any, *, default: float, minimum: float) -> float:
    if not isinstance(value, str):
        return default
    match = _DURATION.fullmatch(value)
    if match is None:
        return default
    return max(minimum, float(match.group("seconds")))
