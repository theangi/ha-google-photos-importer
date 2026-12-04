"""Google Photos Local Importer integration."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast

import voluptuous as vol
from aiohttp import ClientSession
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfInformation
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import ConfigEntryNotReady, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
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
    CONF_STORAGE_PATH,
    CONFIG_ENTRY_VERSION,
    DEFAULT_OPTIONS,
    DOMAIN,
    LEGACY_CONF_INCLUDE_CURRENT_YEAR,
    PLATFORMS,
)
from .models import ImportAlreadyRunningError, StorageError
from .runtime import ImporterRuntime
from .storage import MediaStorage, resolve_library_path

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
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _repair_entity_registry(hass, entry)
    runtime._notify()
    return True


async def async_migrate_entry(hass: HomeAssistant, entry: ImporterConfigEntry) -> bool:
    """Remove the retired current-year option and entity during upgrades."""
    if entry.version > CONFIG_ENTRY_VERSION:
        return False

    options = dict(entry.options)
    options.pop(LEGACY_CONF_INCLUDE_CURRENT_YEAR, None)

    _repair_entity_registry(hass, entry)

    if entry.version != CONFIG_ENTRY_VERSION or options != entry.options:
        hass.config_entries.async_update_entry(
            entry,
            options=options,
            version=CONFIG_ENTRY_VERSION,
        )
    return True


def _repair_entity_registry(hass: HomeAssistant, entry: ImporterConfigEntry) -> None:
    """Apply one-time UI repairs safely on every entry setup."""
    registry = er.async_get(hass)

    legacy_unique_id = f"{entry.entry_id}_history_include_current_year"
    if entity_id := registry.async_get_entity_id("switch", DOMAIN, legacy_unique_id):
        registry.async_remove(entity_id)

    destination_unique_id = f"{entry.entry_id}_import_destination"
    destination_entity_id = registry.async_get_entity_id(
        "select", DOMAIN, destination_unique_id
    )
    destination = (
        registry.async_get(destination_entity_id) if destination_entity_id else None
    )
    if destination is not None and destination.entity_category is not None:
        registry.async_update_entity(destination.entity_id, entity_category=None)

    storage_unique_id = f"{entry.entry_id}_local_storage_size"
    storage_entity_id = registry.async_get_entity_id(
        "sensor", DOMAIN, storage_unique_id
    )
    storage = registry.async_get(storage_entity_id) if storage_entity_id else None
    if storage is not None and storage.unit_of_measurement == UnitOfInformation.BYTES:
        storage = registry.async_update_entity(
            storage.entity_id, unit_of_measurement=None
        )
    private_sensor_options = (
        cast(Mapping[str, Any], storage.options).get("sensor.private")
        if storage is not None
        else None
    )
    if (
        storage is not None
        and isinstance(private_sensor_options, Mapping)
        and private_sensor_options.get("suggested_unit_of_measurement")
        == UnitOfInformation.BYTES
    ):
        registry.async_update_entity_options(storage.entity_id, "sensor.private", None)


async def async_unload_entry(hass: HomeAssistant, entry: ImporterConfigEntry) -> bool:
    """Unload entities, tasks, and database handles but keep local media."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if not unloaded:
        return False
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
