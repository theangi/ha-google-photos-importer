"""Google Photos Picker integration for local Home Assistant imports."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import voluptuous as vol
from aiohttp import ClientSession
from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import ConfigEntryNotReady, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.config_entry_oauth2_flow import (
    OAuth2Session,
    async_get_config_entry_implementation,
)
from homeassistant.helpers.service import async_register_admin_service

from .api import GooglePhotosPickerClient
from .const import (
    CONF_DOWNLOAD_CONCURRENCY,
    CONF_MEDIA_DIR,
    CONF_ROOT_FOLDER,
    CONF_STORAGE_PATH,
    DEFAULT_OPTIONS,
    DOMAIN,
    PLATFORMS,
    RETIRED_ENTITY_KEYS,
)
from .gallery import (
    async_remove_gallery,
    async_setup_gallery,
    async_setup_gallery_resources,
)
from .models import AuthenticationError, ImportAlreadyRunningError, StorageError
from .runtime import ImporterRuntime
from .schema_compat import ConfigSchema
from .storage import MediaStorage, resolve_library_path

type ImporterConfigEntry = ConfigEntry[ImporterRuntime]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
SERVICE_START_IMPORT = "start_import"
SERVICE_CANCEL_IMPORT = "cancel_import"
SERVICE_DELETE_ALL = "delete_all_local_data"


async def async_setup(hass: HomeAssistant, _config: dict[str, Any]) -> bool:
    """Register the import controls."""
    hass.data.setdefault(DOMAIN, {})
    if not hass.data.get(f"{DOMAIN}_gallery_resources"):
        await async_setup_gallery_resources(hass)
        hass.data[f"{DOMAIN}_gallery_resources"] = True
    if hass.services.has_service(DOMAIN, SERVICE_START_IMPORT):
        return True

    async def handle_start_import(_call: ServiceCall) -> dict[str, Any]:
        runtime = _runtime_for_call(hass)
        try:
            session = await runtime.importer.async_start()
        except ImportAlreadyRunningError as err:
            raise ServiceValidationError(str(err)) from err
        except AuthenticationError as err:
            raise ServiceValidationError(
                "Reconnect Google in Home Assistant, then try again"
            ) from err
        return {
            "picker_uri": session.picker_uri,
            "expires_at": session.expire_time.isoformat(),
        }

    async def handle_cancel_import(_call: ServiceCall) -> None:
        await _runtime_for_call(hass).importer.async_cancel()

    async def handle_delete_all(_call: ServiceCall) -> None:
        try:
            await _runtime_for_call(hass).async_delete_all_local_data()
        except ImportAlreadyRunningError as err:
            raise ServiceValidationError(str(err)) from err

    hass.services.async_register(
        DOMAIN,
        SERVICE_START_IMPORT,
        handle_start_import,
        schema=ConfigSchema({}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN, SERVICE_CANCEL_IMPORT, handle_cancel_import, schema=ConfigSchema({})
    )
    async_register_admin_service(
        hass,
        DOMAIN,
        SERVICE_DELETE_ALL,
        handle_delete_all,
        schema=ConfigSchema({vol.Required("confirm"): vol.Equal("DELETE")}),
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ImporterConfigEntry) -> bool:
    """Set up one OAuth-backed local importer."""
    allowed_options = {*DEFAULT_OPTIONS, CONF_STORAGE_PATH}
    clean_options = {
        key: value for key, value in entry.options.items() if key in allowed_options
    }
    if clean_options != entry.options:
        hass.config_entries.async_update_entry(entry, options=clean_options)
    try:
        implementation = await async_get_config_entry_implementation(hass, entry)
    except ValueError as err:
        raise ConfigEntryNotReady("Google Application Credentials unavailable") from err
    oauth_session = OAuth2Session(hass, entry, implementation)
    websession: ClientSession = async_get_clientsession(hass)
    root = await hass.async_add_executor_job(_resolve_root, hass, entry)
    storage = MediaStorage(hass, root)
    options = {**DEFAULT_OPTIONS, **entry.options}
    runtime = ImporterRuntime(
        hass,
        entry,
        GooglePhotosPickerClient(oauth_session, websession),
        storage,
        download_concurrency=int(options[CONF_DOWNLOAD_CONCURRENCY]),
    )
    entry.runtime_data = runtime
    try:
        await runtime.async_setup()
    except (OSError, RuntimeError, StorageError) as err:
        await runtime.async_unload()
        raise ConfigEntryNotReady(str(err)) from err
    hass.data[DOMAIN][entry.entry_id] = runtime
    await async_setup_gallery(hass, entry)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _remove_retired_entities(hass, entry)
    ir.async_delete_issue(hass, DOMAIN, "restart_required")
    persistent_notification.async_dismiss(hass, f"{DOMAIN}_restart")
    runtime._notify()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ImporterConfigEntry) -> bool:
    """Unload entities and tasks while preserving the local media library."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if not unloaded:
        return False
    async_remove_gallery(hass)
    await entry.runtime_data.async_unload()
    hass.data[DOMAIN].pop(entry.entry_id, None)
    return True


async def _async_options_updated(
    hass: HomeAssistant, entry: ImporterConfigEntry
) -> None:
    root = await hass.async_add_executor_job(_resolve_root, hass, entry)
    if root != entry.runtime_data.storage.root:
        await hass.config_entries.async_reload(entry.entry_id)
        return
    await entry.runtime_data.async_options_updated()


def _resolve_root(hass: HomeAssistant, entry: ImporterConfigEntry) -> Path:
    if override := entry.options.get(CONF_STORAGE_PATH):
        try:
            return resolve_library_path(override, hass.config.media_dirs.values())
        except StorageError as err:
            raise ConfigEntryNotReady(str(err)) from err
    media_key = str(entry.data[CONF_MEDIA_DIR])
    media_root = hass.config.media_dirs.get(media_key)
    if media_root is None:
        raise ConfigEntryNotReady(f"Media directory '{media_key}' is unavailable")
    base = Path(media_root).resolve(strict=False)
    root = (base / str(entry.data[CONF_ROOT_FOLDER])).resolve(strict=False)
    if not root.is_relative_to(base):
        raise ConfigEntryNotReady(
            "Configured media path escapes the HA media directory"
        )
    return root


def _runtime_for_call(hass: HomeAssistant) -> ImporterRuntime:
    runtimes = hass.data.get(DOMAIN, {})
    if not runtimes:
        raise ServiceValidationError("Google Photos Local Importer is not loaded")
    runtime = next(iter(runtimes.values()))
    if not isinstance(runtime, ImporterRuntime):
        raise ServiceValidationError("Invalid importer runtime")
    return runtime


def _remove_retired_entities(hass: HomeAssistant, entry: ImporterConfigEntry) -> None:
    """Discard registry entries for features removed from older installations."""
    registry = er.async_get(hass)
    retired_ids = {f"{entry.entry_id}_{key}" for key in RETIRED_ENTITY_KEYS}
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if entity.platform == DOMAIN and entity.unique_id in retired_ids:
            registry.async_remove(entity.entity_id)
