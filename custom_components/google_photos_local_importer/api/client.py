"""Authenticated HTTP client for the Google Photos Picker API."""

from __future__ import annotations

import asyncio
import random
from pathlib import Path
from typing import Any
from urllib.parse import urljoin
from uuid import uuid4

from aiohttp import ClientError, ClientResponse, ClientSession
from homeassistant.exceptions import (
    OAuth2TokenRequestError,
    OAuth2TokenRequestReauthError,
    OAuth2TokenRequestTransientError,
)
from homeassistant.helpers.config_entry_oauth2_flow import OAuth2Session

from ..const import MAX_PICKER_ITEMS, PICKER_API_BASE, PICKER_PAGE_SIZE
from ..models import (
    ApiError,
    AuthenticationError,
    MediaKind,
    PickedMediaItem,
    PickingSession,
    SessionExpiredError,
)
from .parsing import _parse_media_item, _parse_session
from .security import (
    _MAX_MEDIA_REDIRECTS,
    _MEDIA_REDIRECT_STATUSES,
    _origin,
    _safe_identifier,
    _validate_google_media_url,
)


def _retry_delay(attempt: int) -> float:
    """Return exponential backoff with a small amount of random jitter."""
    jitter: float = random.uniform(0, 0.25)
    return float(2**attempt) + jitter


class GooglePhotosPickerClient:
    """Minimal authenticated client for the current Picker API."""

    def __init__(
        self,
        oauth_session: OAuth2Session,
        websession: ClientSession,
    ) -> None:
        """Initialize the client."""
        self._oauth_session = oauth_session
        self._websession = websession

    async def async_create_session(self) -> PickingSession:
        """Create one user-driven picking session."""
        payload = {
            "pickingConfig": {
                "maxItemCount": str(MAX_PICKER_ITEMS),
            }
        }
        response = await self._async_json_request(
            "POST",
            "/sessions",
            params={"requestId": str(uuid4())},
            json=payload,
        )
        return _parse_session(response, require_picker_uri=True)

    async def async_get_session(self, session_id: str) -> PickingSession:
        """Get the current state and server polling guidance."""
        response = await self._async_json_request(
            "GET", f"/sessions/{_safe_identifier(session_id)}"
        )
        return _parse_session(response)

    async def async_delete_session(self, session_id: str) -> None:
        """Delete a completed or cancelled picking session."""
        await self._async_json_request(
            "DELETE",
            f"/sessions/{_safe_identifier(session_id)}",
            expect_json=False,
        )

    async def async_list_media_items(self, session_id: str) -> list[PickedMediaItem]:
        """List every selected item, following all API pages."""
        items: list[PickedMediaItem] = []
        page_token: str | None = None
        seen_page_tokens: set[str] = set()
        safe_session_id = _safe_identifier(session_id)
        while True:
            params = {
                "sessionId": safe_session_id,
                "pageSize": str(PICKER_PAGE_SIZE),
            }
            if page_token:
                params["pageToken"] = page_token
            payload = await self._async_json_request(
                "GET", "/mediaItems", params=params
            )
            for raw_item in payload.get("mediaItems", []):
                if not isinstance(raw_item, dict):
                    raise ApiError("Picker returned an invalid media item")
                items.append(_parse_media_item(raw_item))
                if len(items) > MAX_PICKER_ITEMS:
                    raise ApiError("Picker returned more than 2,000 media items")
            next_page = payload.get("nextPageToken")
            if not next_page:
                break
            page_token = str(next_page)
            if page_token in seen_page_tokens:
                raise ApiError("Picker repeated a pagination token")
            seen_page_tokens.add(page_token)
        return items

    async def async_download(self, item: PickedMediaItem, target: Path) -> str | None:
        """Immediately download original photo bytes or Picker video output."""
        if item.kind is MediaKind.VIDEO:
            metadata = item.raw.get("mediaFile", {}).get("mediaFileMetadata", {})
            video_metadata = metadata.get("videoMetadata", {})
            processing_status = video_metadata.get("processingStatus")
            if processing_status in {"PROCESSING", "FAILED"}:
                status_label = str(processing_status).lower()
                raise ApiError(f"Selected video is not downloadable ({status_label})")
        suffix = "=d" if item.kind is MediaKind.PHOTO else "=dv"
        url = f"{item.base_url}{suffix}"
        _validate_google_media_url(url)
        response = await self._async_request("GET", url, absolute_url=True)
        stream = None
        try:
            stream = await asyncio.to_thread(target.open, "xb")
            async for chunk in response.content.iter_chunked(256 * 1024):
                await asyncio.to_thread(stream.write, chunk)
        except Exception:
            if stream is not None:
                await asyncio.to_thread(stream.close)
                stream = None
            await asyncio.to_thread(target.unlink, missing_ok=True)
            raise
        finally:
            if stream is not None:
                await asyncio.to_thread(stream.close)
            response.release()
        return response.headers.get("Content-Type")

    async def _async_json_request(
        self,
        method: str,
        path: str,
        *,
        expect_json: bool = True,
        **kwargs: Any,
    ) -> dict[str, Any]:
        response = await self._async_request(method, path, **kwargs)
        try:
            if not expect_json or response.status == 204:
                return {}
            payload = await response.json(content_type=None)
            if not isinstance(payload, dict):
                raise ApiError("Picker returned a non-object response")
            return payload
        except (ValueError, TypeError) as err:
            raise ApiError("Picker returned invalid JSON") from err
        finally:
            response.release()

    async def _async_request(
        self,
        method: str,
        path: str,
        *,
        absolute_url: bool = False,
        **kwargs: Any,
    ) -> ClientResponse:
        url = path if absolute_url else f"{PICKER_API_BASE}{path}"
        attempts = 3 if method in {"GET", "DELETE"} else 2
        base_headers = dict(kwargs.pop("headers", {}))
        kwargs.setdefault("allow_redirects", False)
        for attempt in range(attempts):
            try:
                await self._oauth_session.async_ensure_token_valid()
            except OAuth2TokenRequestReauthError as err:
                raise AuthenticationError(
                    "Google OAuth authorization must be renewed"
                ) from err
            except OAuth2TokenRequestTransientError as err:
                if attempt + 1 >= attempts:
                    raise ApiError(
                        "Google OAuth token refresh is temporarily unavailable"
                    ) from err
                await asyncio.sleep(_retry_delay(attempt))
                continue
            except OAuth2TokenRequestError as err:
                raise ApiError("Google OAuth token refresh failed") from err
            access_token = self._oauth_session.token.get("access_token")
            if not access_token:
                raise AuthenticationError("OAuth access token is unavailable")
            headers = dict(base_headers)
            headers["Authorization"] = f"Bearer {access_token}"
            try:
                response = await self._async_request_with_media_redirects(
                    method,
                    url,
                    headers,
                    kwargs,
                    follow_redirects=absolute_url,
                )
            except ClientError as err:
                if attempt + 1 >= attempts:
                    raise ApiError("Could not reach Google Photos Picker") from err
                await asyncio.sleep(_retry_delay(attempt))
                continue

            if 200 <= response.status < 300:
                return response
            status = response.status
            response.release()
            if status in {401, 403}:
                raise AuthenticationError(
                    "Google rejected the Picker API credentials or scope"
                )
            if status in {404, 410} and "/sessions/" in path:
                raise SessionExpiredError("The Google Photos Picker session expired")
            if status in {429, 500, 502, 503, 504} and attempt + 1 < attempts:
                await asyncio.sleep(_retry_delay(attempt))
                continue
            raise ApiError(
                f"Google Photos Picker request failed with HTTP {status}",
                status=status,
            )
        raise ApiError("Google Photos Picker request exhausted retries")

    async def _async_request_with_media_redirects(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        kwargs: dict[str, Any],
        *,
        follow_redirects: bool,
    ) -> ClientResponse:
        """Follow only validated media redirects and isolate OAuth credentials."""
        current_url = url
        request_headers = dict(headers)
        redirects = 0
        while True:
            response = await self._websession.request(
                method,
                current_url,
                headers=dict(request_headers),
                **kwargs,
            )
            if not (
                follow_redirects
                and method == "GET"
                and response.status in _MEDIA_REDIRECT_STATUSES
            ):
                return response

            location = response.headers.get("Location")
            response.release()
            redirects += 1
            if location is None or redirects > _MAX_MEDIA_REDIRECTS:
                raise ApiError("Google media download returned an invalid redirect")

            next_url = urljoin(current_url, location)
            _validate_google_media_url(next_url, allow_query=True)
            if _origin(next_url) != _origin(current_url):
                # Match aiohttp's credential isolation: a cross-origin redirect
                # never receives the Picker bearer token. Google's target is a
                # signed media URL and does not need that credential.
                request_headers.pop("Authorization", None)
            current_url = next_url
