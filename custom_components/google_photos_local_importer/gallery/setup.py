"""Registration and lifecycle for the Google Photos sidebar panel."""

from __future__ import annotations

from pathlib import Path

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_loaded_integration

from ..const import (
    DOMAIN,
    GALLERY_PANEL_PATH,
    GALLERY_STATIC_PATH,
)
from ..runtime import ImporterRuntime
from .views import GalleryVersionView, GalleryView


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


def async_remove_gallery(hass: HomeAssistant) -> None:
    """Remove the sidebar route when the importer config entry unloads."""
    frontend.async_remove_panel(hass, GALLERY_PANEL_PATH, warn_if_unknown=False)


async def async_setup_gallery_resources(hass: HomeAssistant) -> None:
    """Register the authenticated listing endpoint and panel JavaScript asset."""
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(
                f"{GALLERY_STATIC_PATH}/{DOMAIN}-panel.js",
                str(Path(__file__).parents[1] / "www" / "gallery-panel.js"),
                cache_headers=True,
            )
        ]
    )
    hass.http.register_view(GalleryView(hass))
    hass.http.register_view(GalleryVersionView(_integration_version(hass)))
