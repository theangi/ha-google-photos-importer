"""Official Picker client protocol and failure tests."""

from __future__ import annotations

from collections import deque
from pathlib import Path
from typing import Any
from unittest.mock import Mock
from uuid import UUID

import pytest
from homeassistant.exceptions import OAuth2TokenRequestReauthError

from custom_components.google_photos_local_importer.api import (
    GooglePhotosPickerClient,
    _validate_google_media_url,
)
from custom_components.google_photos_local_importer.models import (
    ApiError,
    AuthenticationError,
    SessionExpiredError,
)


class FakeOAuth:
    """OAuth session exposing only the public API used by the client."""

    def __init__(self) -> None:
        """Initialize a disposable access token."""
        self.token = {"access_token": "secret-access-token"}

    async def async_ensure_token_valid(self) -> None:
        """Pretend the access token is valid."""


class ReauthOAuth(FakeOAuth):
    """OAuth session whose refresh token has been revoked."""

    async def async_ensure_token_valid(self) -> None:
        """Raise the current HA signal for a non-recoverable refresh."""
        raise OAuth2TokenRequestReauthError(
            request_info=Mock(),
            domain="google_photos_local_importer",
        )


class FakeContent:
    """Async response body chunks."""

    def __init__(self, chunks: tuple[bytes, ...] = ()) -> None:
        self._chunks = chunks

    async def iter_chunked(self, _size: int):
        """Yield fixed body chunks."""
        for chunk in self._chunks:
            yield chunk


class FakeResponse:
    """Small aiohttp ClientResponse stand-in."""

    def __init__(
        self,
        status: int,
        payload: dict[str, Any] | None = None,
        *,
        chunks: tuple[bytes, ...] = (),
        content_type: str = "application/json",
        headers: dict[str, str] | None = None,
    ) -> None:
        self.status = status
        self._payload = payload or {}
        self.content = FakeContent(chunks)
        self.headers = {"Content-Type": content_type, **(headers or {})}
        self.released = False

    async def json(self, *, content_type: Any = None) -> dict[str, Any]:
        """Return the prepared JSON object."""
        return self._payload

    def release(self) -> None:
        """Record response release."""
        self.released = True


class FakeWebSession:
    """Queue responses and record request data."""

    def __init__(self, *responses: FakeResponse) -> None:
        self.responses = deque(responses)
        self.requests: list[dict[str, Any]] = []

    async def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        """Return the next queued response."""
        self.requests.append({"method": method, "url": url, **kwargs})
        return self.responses.popleft()


def raw_item(item_id: str, *, kind: str = "PHOTO") -> dict[str, Any]:
    """Return one current Picker media-item payload."""
    mime = "image/jpeg" if kind == "PHOTO" else "video/mp4"
    metadata: dict[str, Any] = {"width": "400", "height": "300"}
    if kind == "VIDEO":
        metadata["videoMetadata"] = {"processingStatus": "READY"}
    return {
        "id": item_id,
        "createTime": "2021-08-24T10:00:00Z",
        "type": kind,
        "mediaFile": {
            "baseUrl": f"https://lh3.googleusercontent.com/{item_id}",
            "mimeType": mime,
            "filename": f"{item_id}.jpg",
            "mediaFileMetadata": metadata,
        },
    }


@pytest.mark.asyncio
async def test_create_session_uses_picker_limit_and_parses_polling() -> None:
    """Session creation sends the official limit and uses server timing."""
    web = FakeWebSession(
        FakeResponse(
            200,
            {
                "id": "session_1",
                "pickerUri": "https://photos.google.com/picker/session_1",
                "expireTime": "2026-08-25T10:00:00Z",
                "mediaItemsSet": False,
                "pollingConfig": {"pollInterval": "3.5s", "timeoutIn": "60s"},
            },
        )
    )
    session = await GooglePhotosPickerClient(FakeOAuth(), web).async_create_session()
    assert session.session_id == "session_1"
    assert session.polling.interval_seconds == 3.5
    assert session.polling.timeout_seconds == 60
    assert web.requests[0]["json"] == {"pickingConfig": {"maxItemCount": "2000"}}
    assert UUID(web.requests[0]["params"]["requestId"]).version == 4
    assert web.requests[0]["headers"]["Authorization"] == "Bearer secret-access-token"


@pytest.mark.asyncio
async def test_completed_session_may_omit_picker_uri() -> None:
    """Google removes the one-time Picker URI after the user selects media."""
    web = FakeWebSession(
        FakeResponse(
            200,
            {
                "id": "session_complete",
                "expireTime": "2026-09-01T10:00:00Z",
                "mediaItemsSet": True,
                "pickingConfig": {"maxItemCount": "2000"},
            },
        )
    )

    session = await GooglePhotosPickerClient(FakeOAuth(), web).async_get_session(
        "session_complete"
    )

    assert session.media_items_set is True
    assert session.picker_uri is None
    assert session.polling is None


@pytest.mark.asyncio
async def test_unfinished_session_still_requires_picker_uri() -> None:
    """An unfinished session without a Picker destination is malformed."""
    web = FakeWebSession(
        FakeResponse(
            200,
            {
                "id": "session_unfinished",
                "expireTime": "2026-09-01T10:00:00Z",
                "mediaItemsSet": False,
            },
        )
    )

    with pytest.raises(ApiError, match="invalid session"):
        await GooglePhotosPickerClient(FakeOAuth(), web).async_get_session(
            "session_unfinished"
        )


@pytest.mark.asyncio
async def test_zero_poll_timeout_is_not_clamped() -> None:
    """Google's timeoutIn=0 instruction means polling must stop now."""
    web = FakeWebSession(
        FakeResponse(
            200,
            {
                "id": "session_0",
                "pickerUri": "https://photos.google.com/picker/session_0",
                "expireTime": "2026-08-25T10:00:00Z",
                "pollingConfig": {"pollInterval": "0s", "timeoutIn": "0s"},
            },
        )
    )
    session = await GooglePhotosPickerClient(FakeOAuth(), web).async_create_session()
    assert session.polling.interval_seconds == 0.5
    assert session.polling.timeout_seconds == 0


@pytest.mark.asyncio
async def test_media_item_pagination() -> None:
    """Every selected page is retrieved at Google's maximum page size."""
    web = FakeWebSession(
        FakeResponse(200, {"mediaItems": [raw_item("one")], "nextPageToken": "next"}),
        FakeResponse(200, {"mediaItems": [raw_item("two", kind="VIDEO")]}),
    )
    items = await GooglePhotosPickerClient(FakeOAuth(), web).async_list_media_items(
        "session_1"
    )
    assert [item.google_id for item in items] == ["one", "two"]
    assert web.requests[0]["params"]["pageSize"] == "100"
    assert web.requests[1]["params"]["pageToken"] == "next"


@pytest.mark.asyncio
async def test_repeated_pagination_token_is_rejected() -> None:
    """A malformed response cannot make the client loop forever."""
    web = FakeWebSession(
        FakeResponse(200, {"mediaItems": [], "nextPageToken": "same"}),
        FakeResponse(200, {"mediaItems": [], "nextPageToken": "same"}),
    )
    with pytest.raises(ApiError, match="repeated a pagination token"):
        await GooglePhotosPickerClient(FakeOAuth(), web).async_list_media_items(
            "session_1"
        )


@pytest.mark.asyncio
async def test_item_type_and_mime_must_agree() -> None:
    """Picker enum and MIME metadata cannot contradict each other."""
    malformed = raw_item("mismatch")
    malformed["type"] = "VIDEO"
    web = FakeWebSession(FakeResponse(200, {"mediaItems": [malformed]}))
    with pytest.raises(ApiError, match="malformed media metadata"):
        await GooglePhotosPickerClient(FakeOAuth(), web).async_list_media_items(
            "session_1"
        )


@pytest.mark.asyncio
async def test_expired_session_and_download_failure(tmp_path: Path) -> None:
    """Expired sessions are distinct and failed bytes never create a file."""
    expired_client = GooglePhotosPickerClient(
        FakeOAuth(), FakeWebSession(FakeResponse(410))
    )
    with pytest.raises(SessionExpiredError):
        await expired_client.async_get_session("expired")

    failed_client = GooglePhotosPickerClient(
        FakeOAuth(), FakeWebSession(FakeResponse(400))
    )
    target = tmp_path / "failed.part"
    with pytest.raises(ApiError):
        await failed_client.async_download(raw_to_item(raw_item("broken")), target)
    assert not target.exists()


@pytest.mark.asyncio
async def test_video_must_be_ready_before_download(tmp_path: Path) -> None:
    """The official =dv endpoint is used only for READY videos."""
    raw = raw_item("processing-video", kind="VIDEO")
    raw["mediaFile"]["mediaFileMetadata"]["videoMetadata"]["processingStatus"] = (
        "PROCESSING"
    )
    web = FakeWebSession()
    with pytest.raises(ApiError, match=r"not downloadable \(processing\)"):
        await GooglePhotosPickerClient(FakeOAuth(), web).async_download(
            raw_to_item(raw), tmp_path / "video.part"
        )
    assert web.requests == []


@pytest.mark.asyncio
async def test_video_with_unspecified_status_attempts_download(tmp_path: Path) -> None:
    """Picker may omit the optional status; the media endpoint is authoritative."""
    raw = raw_item("unspecified-video", kind="VIDEO")
    del raw["mediaFile"]["mediaFileMetadata"]["videoMetadata"]["processingStatus"]
    web = FakeWebSession(
        FakeResponse(200, chunks=(b"video-bytes",), content_type="video/mp4")
    )
    target = tmp_path / "video.part"

    mime = await GooglePhotosPickerClient(FakeOAuth(), web).async_download(
        raw_to_item(raw), target
    )

    assert mime == "video/mp4"
    assert target.read_bytes() == b"video-bytes"
    assert web.requests[0]["url"].endswith("=dv")


@pytest.mark.asyncio
async def test_video_download_follows_safe_redirect_without_forwarding_token(
    tmp_path: Path,
) -> None:
    """The =dv endpoint redirects, but a cross-origin target gets no bearer token."""
    web = FakeWebSession(
        FakeResponse(
            302,
            headers={
                "Location": (
                    "https://video-downloads.googleusercontent.com/file.mp4?signature=ok"
                )
            },
        ),
        FakeResponse(200, chunks=(b"video-bytes",), content_type="video/mp4"),
    )
    target = tmp_path / "video.part"

    mime = await GooglePhotosPickerClient(FakeOAuth(), web).async_download(
        raw_to_item(raw_item("redirected", kind="VIDEO")), target
    )

    assert mime == "video/mp4"
    assert target.read_bytes() == b"video-bytes"
    assert web.requests[0]["headers"]["Authorization"] == "Bearer secret-access-token"
    assert "Authorization" not in web.requests[1]["headers"]
    assert web.requests[1]["allow_redirects"] is False


@pytest.mark.asyncio
async def test_media_redirect_to_untrusted_host_is_rejected(tmp_path: Path) -> None:
    """Google media redirects cannot turn the importer into an SSRF client."""
    web = FakeWebSession(
        FakeResponse(302, headers={"Location": "http://192.0.2.1/private"})
    )
    target = tmp_path / "video.part"

    with pytest.raises(ApiError, match="unsafe media download URL"):
        await GooglePhotosPickerClient(FakeOAuth(), web).async_download(
            raw_to_item(raw_item("unsafe-redirect", kind="VIDEO")), target
        )

    assert not target.exists()


def raw_to_item(raw: dict[str, Any]):
    """Parse through the public list method's parser contract for download tests."""
    from custom_components.google_photos_local_importer.api import _parse_media_item

    return _parse_media_item(raw)


@pytest.mark.asyncio
async def test_successful_download_is_authenticated(tmp_path: Path) -> None:
    """Base URLs use =d and retain the OAuth bearer header."""
    jpeg = b"\xff\xd8\xffbody"
    web = FakeWebSession(
        FakeResponse(200, chunks=(jpeg[:3], jpeg[3:]), content_type="image/jpeg")
    )
    target = tmp_path / "download.part"
    mime = await GooglePhotosPickerClient(FakeOAuth(), web).async_download(
        raw_to_item(raw_item("photo")), target
    )
    assert target.read_bytes() == jpeg
    assert mime == "image/jpeg"
    assert web.requests[0]["url"].endswith("=d")
    assert web.requests[0]["allow_redirects"] is False
    assert "secret-access-token" not in web.requests[0]["url"]


def test_download_host_allowlist_rejects_unrelated_google_subdomain() -> None:
    """Bearer tokens are sent only to Picker media-serving host families."""
    with pytest.raises(ApiError, match="unsafe media download URL"):
        _validate_google_media_url("https://attacker.google.com/media=d")
    with pytest.raises(ApiError, match="unsafe media download URL"):
        _validate_google_media_url("https://lh3.googleusercontent.com:8443/media=d")


@pytest.mark.asyncio
async def test_revoked_refresh_token_becomes_authentication_error() -> None:
    """Home Assistant's OAuth refresh failure triggers importer reauth handling."""
    web = FakeWebSession()
    client = GooglePhotosPickerClient(ReauthOAuth(), web)
    with pytest.raises(AuthenticationError, match="must be renewed"):
        await client.async_create_session()
    assert web.requests == []
