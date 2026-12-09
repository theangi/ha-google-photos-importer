"""Authenticated Home Assistant gallery API views."""

from __future__ import annotations

from aiohttp import web
from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant

from ..const import (
    DOMAIN,
    GALLERY_API_PATH,
    GALLERY_PAGE_SIZE,
    GALLERY_VERSION_API_PATH,
)
from ..models import ImportAlreadyRunningError
from ..runtime import ImporterRuntime
from .library import _list_photos, _media_url, _validate_photo_relative_path


class GalleryView(HomeAssistantView):
    """List and delete managed photos without exposing absolute paths."""

    requires_auth = True
    url = GALLERY_API_PATH
    name = f"api:{DOMAIN}:gallery"

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass

    async def get(self, request: web.Request) -> web.Response:
        """Return one bounded page of photos and their authenticated media URLs."""
        try:
            offset = int(request.query.get("offset", "0"))
        except ValueError:
            raise web.HTTPBadRequest(text="offset must be an integer") from None
        if offset < 0:
            raise web.HTTPBadRequest(text="offset must not be negative")
        runtimes: dict[str, ImporterRuntime] = self._hass.data.get(DOMAIN, {})
        if not runtimes:
            raise web.HTTPServiceUnavailable(text="Photo importer is not loaded")
        runtime = next(iter(runtimes.values()))
        root = runtime.storage.root
        items, total = await self._hass.async_add_executor_job(_list_photos, root)
        page = items[offset : offset + GALLERY_PAGE_SIZE]
        new_paths = runtime.importer.status.new_photo_paths
        return self.json(
            {
                "items": [
                    {
                        "name": path.name,
                        "path": path.relative_to(root).as_posix(),
                        "url": _media_url(self._hass, root, path),
                        "position": offset + index,
                    }
                    for index, path in enumerate(page)
                ],
                "new_items": [
                    {
                        "name": path.name,
                        "path": path.relative_to(root).as_posix(),
                        "url": _media_url(self._hass, root, path),
                        "position": index,
                    }
                    for index, path in enumerate(items)
                    if path.relative_to(root).as_posix() in new_paths
                ],
                "library_path": str(root),
                "total": total,
                "offset": offset,
                "next_offset": (
                    offset + len(page) if offset + len(page) < total else None
                ),
            }
        )

    async def delete(self, request: web.Request) -> web.Response:
        """Delete one indexed photo after checking the caller and target."""
        user = request.get("hass_user")
        if user is None or not user.is_admin:
            raise web.HTTPForbidden()
        try:
            payload = await request.json()
        except ValueError, web.HTTPBadRequest:
            raise web.HTTPBadRequest(text="A photo path is required") from None
        relative_path = payload.get("path") if isinstance(payload, dict) else None
        if not isinstance(relative_path, str):
            raise web.HTTPBadRequest(text="A photo path is required")
        try:
            safe_path = _validate_photo_relative_path(relative_path)
        except ValueError as err:
            raise web.HTTPBadRequest(text=str(err)) from err
        runtimes: dict[str, ImporterRuntime] = self._hass.data.get(DOMAIN, {})
        if not runtimes:
            raise web.HTTPServiceUnavailable(text="Photo importer is not loaded")
        runtime = next(iter(runtimes.values()))
        try:
            deleted = await runtime.async_delete_photo(safe_path)
        except ImportAlreadyRunningError as err:
            raise web.HTTPConflict(text=str(err)) from err
        except ValueError as err:
            raise web.HTTPBadRequest(text=str(err)) from err
        if not deleted:
            raise web.HTTPNotFound(text="Photo not found")
        return self.json({"deleted": True})


class GalleryVersionView(HomeAssistantView):
    """Return the version loaded by the current Home Assistant process."""

    requires_auth = True
    url = GALLERY_VERSION_API_PATH
    name = f"api:{DOMAIN}:gallery_version"

    def __init__(self, version: str) -> None:
        self._version = version

    async def get(self, _request: web.Request) -> web.Response:
        """Return the imported version so open panels can detect new releases."""
        return self.json({"version": self._version})
