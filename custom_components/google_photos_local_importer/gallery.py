"""Read-only gallery for photos in the configured importer folder."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import quote

from aiohttp import web
from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import HomeAssistantView, StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import (
    DOMAIN,
    GALLERY_API_PATH,
    GALLERY_PAGE_SIZE,
    GALLERY_PANEL_PATH,
    GALLERY_STATIC_PATH,
)
from .runtime import ImporterRuntime

_IMAGE_EXTENSIONS = frozenset(
    {".avif", ".bmp", ".gif", ".jpeg", ".jpg", ".png", ".webp"}
)


class GalleryView(HomeAssistantView):
    """List visible photo files without exposing filesystem paths."""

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
        return self.json(
            {
                "items": [
                    {
                        "name": path.name,
                        "url": _media_url(self._hass, root, path),
                    }
                    for path in page
                ],
                "total": total,
                "offset": offset,
                "next_offset": (
                    offset + len(page) if offset + len(page) < total else None
                ),
            }
        )


def _list_photos(root: Path) -> tuple[list[Path], int]:
    """Collect unique image files throughout the configured library."""
    if not root.is_dir() or root.is_symlink():
        return [], 0
    paths: list[Path] = []
    seen: set[tuple[int, int]] = set()
    # Legacy releases kept originals in assets/ and linked them into views/;
    # prefer the friendly view name, then the current photos/ output path.
    priority = {"views": 0, "photos": 1, "assets": 2}
    candidates = sorted(
        root.rglob("*"),
        key=lambda path: (
            priority.get(path.relative_to(root).parts[0], 3),
            path.name.casefold(),
        ),
        reverse=False,
    )
    for path in candidates:
        relative = path.relative_to(root)
        if any(part.startswith(".") for part in relative.parts):
            continue
        if path.suffix.lower() not in _IMAGE_EXTENSIONS or not path.is_file():
            continue
        if not _safe_photo_target(path, root):
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        identity = (stat.st_dev, stat.st_ino)
        if identity in seen:
            continue
        seen.add(identity)
        paths.append(path)
    paths.sort(key=lambda path: path.name.casefold(), reverse=True)
    return paths, len(paths)


def _media_url(hass: HomeAssistant, root: Path, image: Path) -> str:
    """Map an image below a configured HA media directory to its private URL."""
    resolved_root = root.resolve()
    resolved_target = image.resolve(strict=True)
    if not resolved_target.is_relative_to(resolved_root):
        raise ValueError("Gallery image escaped the configured photo folder")
    for media_name, media_dir in hass.config.media_dirs.items():
        base = Path(media_dir).resolve()
        lexical_image = image
        if lexical_image.is_relative_to(base):
            relative = lexical_image.relative_to(base).as_posix()
            encoded = "/".join(quote(part, safe="") for part in relative.split("/"))
            return f"/media/{quote(media_name, safe='')}/{encoded}"
    raise ValueError("Configured photo folder is outside HA media directories")


async def async_setup_gallery(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Register the sidebar panel for one loaded importer entry."""
    runtime = entry.runtime_data
    if not isinstance(runtime, ImporterRuntime):
        raise RuntimeError("Google Photos importer runtime is not ready")
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=GALLERY_PANEL_PATH,
        webcomponent_name="google-photos-gallery-panel",
        sidebar_title="Google Photos",
        sidebar_icon="mdi:image-multiple",
        module_url=_gallery_module_url(),
        config={},
        require_admin=False,
    )


def _gallery_module_url() -> str:
    """Use the integration version to invalidate cached panel JavaScript."""
    manifest = json.loads((Path(__file__).parent / "manifest.json").read_text())
    version = manifest["version"]
    return f"{GALLERY_STATIC_PATH}/{DOMAIN}-panel.js?v={version}"


def _safe_photo_target(path: Path, folder: Path) -> bool:
    """Accept regular images and managed links that stay inside the library."""
    try:
        return path.resolve(strict=True).is_relative_to(folder.resolve())
    except OSError, RuntimeError, ValueError:
        return False


def async_remove_gallery(hass: HomeAssistant) -> None:
    """Remove the sidebar route when the importer config entry unloads."""
    frontend.async_remove_panel(hass, GALLERY_PANEL_PATH, warn_if_unknown=False)


async def async_setup_gallery_resources(hass: HomeAssistant) -> None:
    """Register the authenticated listing endpoint and panel JavaScript asset."""
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(
                f"{GALLERY_STATIC_PATH}/{DOMAIN}-panel.js",
                str(Path(__file__).parent / "www" / "gallery-panel.js"),
                cache_headers=True,
            )
        ]
    )
    hass.http.register_view(GalleryView(hass))
