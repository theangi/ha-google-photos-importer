"""Google Photos Local Importer integration."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import voluptuous as vol
from aiohttp import ClientSession
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import ConfigEntryNotReady, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.config_entry_oauth2_flow import (
    OAuth2Session,
    async_get_config_entry_implementation,
)

from .api import GooglePhotosPickerClient
from .const import (
    CONF_DOWNLOAD_CONCURRENCY,
    CONF_IMPORT_DESTINATION,
    CONF_MEDIA_DIR,
    CONF_ROOT_FOLDER,
    DEFAULT_OPTIONS,
    DOMAIN,
    PLATFORMS,
)
from .models import ImportAlreadyRunningError, StorageError
from .runtime import ImporterRuntime
from .storage import MediaStorage

type ImporterConfigEntry = ConfigEntry[ImporterRuntime]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

SERVICE_START_IMPORT = "start_import"
SERVICE_CANCEL_IMPORT = "cancel_import"
SERVICE_CREATE_COLLECTION = "create_collection"
SERVICE_DELETE_COLLECTION = "delete_collection"
SERVICE_CLEAR_COLLECTION = "clear_collection"
SERVICE_REBUILD_VIEWS = "rebuild_views"
SERVICE_REFRESH_HISTORY = "refresh_on_this_week"
SERVICE_DELETE_ALL = "delete_all_local_data"


async def async_setup(hass: HomeAssistant, _config: dict[str, Any]) -> bool:
    """Register integration actions once."""
    hass.data.setdefault(DOMAIN, {})
    if hass.services.has_service(DOMAIN, SERVICE_START_IMPORT):
        return True

    async def handle_start_import(call: ServiceCall) -> dict[str, Any]:
        runtime = _runtime_for_call(hass)
        destination = str(
            call.data.get(
                CONF_IMPORT_DESTINATION,
                runtime.entry.options.get(
                    CONF_IMPORT_DESTINATION,
                    DEFAULT_OPTIONS[CONF_IMPORT_DESTINATION],
                ),
            )
        )
        if destination not in runtime.collections:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unknown_collection",
                translation_placeholders={"collection": destination},
            )
        try:
            session = await runtime.importer.async_start(destination)
        except ImportAlreadyRunningError as err:
            raise ServiceValidationError(str(err)) from err
        return {
            "picker_uri": session.picker_uri,
            "session_id": session.session_id,
            "expires_at": session.expire_time.isoformat(),
            "destination": destination,
        }

    async def handle_cancel_import(_call: ServiceCall) -> None:
        await _runtime_for_call(hass).importer.async_cancel()

    async def handle_create_collection(call: ServiceCall) -> None:
        try:
            await _runtime_for_call(hass).async_create_collection(call.data["name"])
        except (ValueError, StorageError) as err:
            raise ServiceValidationError(str(err)) from err

    async def handle_delete_collection(call: ServiceCall) -> None:
        try:
            await _runtime_for_call(hass).async_delete_collection(call.data["name"])
        except (KeyError, ValueError) as err:
            raise ServiceValidationError(str(err)) from err

    async def handle_clear_collection(call: ServiceCall) -> None:
        try:
            await _runtime_for_call(hass).async_clear_collection(call.data["name"])
        except KeyError as err:
            raise ServiceValidationError(str(err)) from err

    async def handle_rebuild_views(_call: ServiceCall) -> None:
        await _runtime_for_call(hass).async_rebuild_all_views()

    async def handle_refresh_history(_call: ServiceCall) -> None:
        await _runtime_for_call(hass).async_refresh_history()

    async def handle_delete_all(_call: ServiceCall) -> None:
        await _runtime_for_call(hass).async_delete_all_local_data()

    hass.services.async_register(
        DOMAIN,
        SERVICE_START_IMPORT,
        handle_start_import,
        schema=vol.Schema({vol.Optional(CONF_IMPORT_DESTINATION): cv.string}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN, SERVICE_CANCEL_IMPORT, handle_cancel_import, schema=vol.Schema({})
    )
    name_schema = vol.Schema({vol.Required("name"): cv.string})
    hass.services.async_register(
        DOMAIN,
        SERVICE_CREATE_COLLECTION,
        handle_create_collection,
        schema=name_schema,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_DELETE_COLLECTION,
        handle_delete_collection,
        schema=name_schema,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_CLEAR_COLLECTION,
        handle_clear_collection,
        schema=name_schema,
    )
    hass.services.async_register(
        DOMAIN, SERVICE_REBUILD_VIEWS, handle_rebuild_views, schema=vol.Schema({})
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_REFRESH_HISTORY,
        handle_refresh_history,
        schema=vol.Schema({}),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_DELETE_ALL,
        handle_delete_all,
        schema=vol.Schema({vol.Required("confirm"): vol.Equal("DELETE")}),
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ImporterConfigEntry) -> bool:
    """Set up one OAuth-backed local library."""
    try:
        implementation = await async_get_config_entry_implementation(hass, entry)
    except ValueError as err:
        raise ConfigEntryNotReady("Google Application Credentials unavailable") from err
    oauth_session = OAuth2Session(hass, entry, implementation)
    websession: ClientSession = async_get_clientsession(hass)
    storage = MediaStorage(hass, _resolve_root(hass, entry))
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
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ImporterConfigEntry) -> bool:
    """Unload entities, tasks, and database handles but keep local media."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if not unloaded:
        return False
    await entry.runtime_data.async_unload()
    hass.data[DOMAIN].pop(entry.entry_id, None)
    return True


async def _async_options_updated(
    _hass: HomeAssistant, entry: ImporterConfigEntry
) -> None:
    await entry.runtime_data.async_options_updated()


def _resolve_root(hass: HomeAssistant, entry: ImporterConfigEntry) -> Path:
    media_key = str(entry.data[CONF_MEDIA_DIR])
    media_root = hass.config.media_dirs.get(media_key)
    if media_root is None:
        raise ConfigEntryNotReady(f"Media directory '{media_key}' is unavailable")
    root_folder = str(entry.data[CONF_ROOT_FOLDER])
    base = Path(media_root).resolve(strict=False)
    root = (base / root_folder).resolve(strict=False)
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
