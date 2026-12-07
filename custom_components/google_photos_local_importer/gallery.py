"""Gallery for photos in the configured importer folder."""

from __future__ import annotations

import re
from contextlib import suppress
from datetime import datetime
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from aiohttp import web
from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import HomeAssistantView, StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_loaded_integration
from PIL import Image, UnidentifiedImageError

from .const import (
    DOMAIN,
    GALLERY_API_PATH,
    GALLERY_PAGE_SIZE,
    GALLERY_PANEL_PATH,
    GALLERY_STATIC_PATH,
    GALLERY_VERSION_API_PATH,
)
from .models import ImportAlreadyRunningError
from .runtime import ImporterRuntime

_IMAGE_EXTENSIONS = frozenset(
    {".avif", ".bmp", ".gif", ".jpeg", ".jpg", ".png", ".webp"}
)
_CAPTURE_FILENAME = re.compile(r"^(\d{8}T\d{6})_")
_EXIF_CAPTURE_TAGS = (36867, 36868, 306)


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
        return self.json(
            {
                "items": [
                    {
                        "name": path.name,
                        "path": path.relative_to(root).as_posix(),
                        "url": _media_url(self._hass, root, path),
                    }
                    for path in page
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
    paths.sort(key=_photo_sort_key, reverse=True)
    return paths, len(paths)


def _photo_sort_key(path: Path) -> tuple[float, str, str]:
    """Sort by capture time, newest first, with stable filename tie breaks."""
    timestamp = _capture_timestamp(path)
    return timestamp, path.name.casefold(), path.as_posix().casefold()


def _capture_timestamp(path: Path) -> float:
    """Use the generated capture-time filename, then EXIF, then mtime."""
    if match := _CAPTURE_FILENAME.match(path.name):
        try:
            return datetime.strptime(match.group(1), "%Y%m%dT%H%M%S").timestamp()
        except ValueError:
            pass
    try:
        with Image.open(path) as image:
            exif = image.getexif()
            exif_ifd = exif.get_ifd(34665)
            raw = next(
                (
                    exif[tag] if tag in exif else exif_ifd[tag]
                    for tag in _EXIF_CAPTURE_TAGS
                    if tag in exif or tag in exif_ifd
                ),
                None,
            )
            if isinstance(raw, bytes):
                raw = raw.decode(errors="replace")
            if isinstance(raw, str):
                captured = datetime.strptime(raw.strip(), "%Y:%m:%d %H:%M:%S")
                subsecond = exif.get(37521) or exif_ifd.get(37521)
                if isinstance(subsecond, bytes):
                    subsecond = subsecond.decode(errors="replace")
                if isinstance(subsecond, str) and subsecond.isdigit():
                    captured = captured.replace(
                        microsecond=int(subsecond[:6].ljust(6, "0"))
                    )
                offset = (
                    exif.get(36881)
                    or exif.get(36880)
                    or exif_ifd.get(36881)
                    or exif_ifd.get(36880)
                )
                if isinstance(offset, bytes):
                    offset = offset.decode(errors="replace")
                if isinstance(offset, str):
                    with suppress(ValueError):
                        captured = datetime.fromisoformat(
                            f"{captured.isoformat()}{offset.strip()}"
                        )
                return captured.timestamp()
    except OSError, TypeError, ValueError, UnidentifiedImageError:
        pass
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def _validate_photo_relative_path(value: str) -> PurePosixPath:
    """Accept only a visible image path within the configured library."""
    path = PurePosixPath(value)
    if (
        path.is_absolute()
        or path.as_posix() != value
        or len(path.parts) < 2
        or any(part in {"", ".", ".."} or part.startswith(".") for part in path.parts)
        or Path(path.name).suffix.lower() not in _IMAGE_EXTENSIONS
    ):
        raise ValueError("Invalid photo path")
    return path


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
        module_url=_gallery_module_url(_integration_version(hass)),
        config={},
        require_admin=False,
    )


def _gallery_module_url(version: str) -> str:
    """Use the integration version to invalidate cached panel JavaScript."""
    return f"{GALLERY_STATIC_PATH}/{DOMAIN}-panel.js?v={version}"


def _integration_version(hass: HomeAssistant) -> str:
    """Read the already loaded manifest version without filesystem access."""
    version = async_get_loaded_integration(hass, DOMAIN).version
    if version is None:
        raise RuntimeError("Google Photos importer manifest has no version")
    return str(version)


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
    hass.http.register_view(GalleryVersionView(_integration_version(hass)))
