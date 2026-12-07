"""URL and identifier validation for external Picker requests."""

from __future__ import annotations

import re
from urllib.parse import urlparse

from ..models import ApiError

_GOOGLE_MEDIA_HOST_SUFFIXES = (
    ".googleusercontent.com",
    ".googleapis.com",
)
_MEDIA_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_MAX_MEDIA_REDIRECTS = 5


def _safe_identifier(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9._~-]+", value):
        raise ApiError("Picker returned an unsafe session identifier")
    return value


def _validate_google_media_url(value: str, *, allow_query: bool = False) -> None:
    parsed = urlparse(value)
    host = (parsed.hostname or "").lower()
    try:
        port = parsed.port
    except ValueError as err:
        raise ApiError("Picker returned an unsafe media download URL") from err
    if (
        parsed.scheme != "https"
        or parsed.username is not None
        or parsed.password is not None
        or port not in {None, 443}
        or (bool(parsed.query) and not allow_query)
        or bool(parsed.fragment)
        or not any(
            host == suffix[1:] or host.endswith(suffix)
            for suffix in _GOOGLE_MEDIA_HOST_SUFFIXES
        )
    ):
        raise ApiError("Picker returned an unsafe media download URL")


def _origin(value: str) -> tuple[str, str, int]:
    """Return the normalized origin used for redirect credential isolation."""
    parsed = urlparse(value)
    return (
        parsed.scheme.lower(),
        (parsed.hostname or "").lower(),
        parsed.port or 443,
    )


def _validate_picker_uri(value: str) -> None:
    parsed = urlparse(value)
    try:
        port = parsed.port
    except ValueError as err:
        raise ApiError("Picker returned an unsafe picker URI") from err
    if (
        parsed.scheme != "https"
        or (parsed.hostname or "").lower() != "photos.google.com"
        or parsed.username is not None
        or parsed.password is not None
        or port not in {None, 443}
    ):
        raise ApiError("Picker returned an unsafe picker URI")
