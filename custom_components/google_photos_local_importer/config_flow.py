"""OAuth, initial storage, and options flows."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    SOURCE_REAUTH,
    ConfigEntry,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers import config_entry_oauth2_flow
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    CONF_ALBUM_SLIDESHOW_ENTRY_IDS,
    CONF_AUTO_EXPAND,
    CONF_CUSTOM_WINDOW_DAYS,
    CONF_DOWNLOAD_CONCURRENCY,
    CONF_EXACT_YEARS_AGO,
    CONF_FALLBACK_MODE,
    CONF_GITHUB_RELEASE_TOKEN,
    CONF_HISTORY_MODE,
    CONF_IMPORT_DESTINATION,
    CONF_MAX_WINDOW_DAYS,
    CONF_MEDIA_DIR,
    CONF_MINIMUM_PHOTOS,
    CONF_ROOT_FOLDER,
    CONF_STORAGE_PATH,
    CONF_YEAR_FILTER,
    CONFIG_ENTRY_VERSION,
    DEFAULT_COLLECTION,
    DEFAULT_MEDIA_DIR,
    DEFAULT_OPTIONS,
    DEFAULT_ROOT_FOLDER,
    DOMAIN,
    MAX_CONFIGURABLE_WINDOW_DAYS,
    NAME,
    PICKER_SCOPE,
    PRIVACY_URL,
    FallbackMode,
    HistoryMode,
    YearFilter,
)
from .history import parse_exact_years
from .models import ImportAlreadyRunningError, StorageError
from .runtime import ImporterRuntime
from .storage import resolve_library_path, sanitize_slug

_LOGGER = logging.getLogger(__name__)


class GooglePhotosLocalImporterConfigFlow(
    config_entry_oauth2_flow.AbstractOAuth2FlowHandler,
    domain=DOMAIN,
):
    """Configure Google Picker access through Application Credentials."""

    VERSION = CONFIG_ENTRY_VERSION
    DOMAIN = DOMAIN

    def __init__(self) -> None:
        """Initialize transient initial storage selection."""
        super().__init__()
        self._storage_data: dict[str, str] = {}

    @property
    def logger(self) -> logging.Logger:
        """Return the module logger expected by the OAuth base class."""
        return _LOGGER

    @property
    def extra_authorize_data(self) -> dict[str, str]:
        """Request only Picker read access and a durable refresh token."""
        return {
            "scope": PICKER_SCOPE,
            "access_type": "offline",
            "prompt": "consent",
        }

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose an HA media directory before starting OAuth."""
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        media_dirs = sorted(self.hass.config.media_dirs)
        if not media_dirs:
            return self.async_abort(reason="media_source_unavailable")
        if user_input is None:
            default_media = (
                DEFAULT_MEDIA_DIR if DEFAULT_MEDIA_DIR in media_dirs else media_dirs[0]
            )
            return self.async_show_form(
                step_id="user",
                data_schema=vol.Schema(
                    {
                        vol.Required(CONF_MEDIA_DIR, default=default_media): vol.In(
                            media_dirs
                        ),
                        vol.Required(
                            CONF_ROOT_FOLDER, default=DEFAULT_ROOT_FOLDER
                        ): str,
                    }
                ),
                description_placeholders={"privacy_url": PRIVACY_URL},
            )
        try:
            root = sanitize_slug(str(user_input[CONF_ROOT_FOLDER]))
        except ValueError, StorageError:
            return self.async_show_form(
                step_id="user",
                data_schema=vol.Schema(
                    {
                        vol.Required(CONF_MEDIA_DIR): vol.In(media_dirs),
                        vol.Required(CONF_ROOT_FOLDER): str,
                    }
                ),
                errors={CONF_ROOT_FOLDER: "invalid_folder"},
                description_placeholders={"privacy_url": PRIVACY_URL},
            )
        self._storage_data = {
            CONF_MEDIA_DIR: str(user_input[CONF_MEDIA_DIR]),
            CONF_ROOT_FOLDER: root,
        }
        return await self.async_step_pick_implementation()

    async def async_oauth_create_entry(self, data: dict[str, Any]) -> ConfigFlowResult:
        """Create or update the single OAuth-backed entry."""
        data = {**data, **self._storage_data}
        if self.source == SOURCE_REAUTH:
            entry = self._get_reauth_entry()
            return self.async_update_reload_and_abort(
                entry,
                data=data,
                reason="reauth_successful",
            )
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title=NAME, data=data, options=DEFAULT_OPTIONS)

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Begin an explicit OAuth renewal for the existing library."""
        self._storage_data = {
            CONF_MEDIA_DIR: str(entry_data[CONF_MEDIA_DIR]),
            CONF_ROOT_FOLDER: str(entry_data[CONF_ROOT_FOLDER]),
        }
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm before redirecting to Google's authorization endpoint."""
        if user_input is None:
            return self.async_show_form(step_id="reauth_confirm")
        return await self.async_step_pick_implementation()

    @staticmethod
    @callback
    def async_get_options_flow(_config_entry: ConfigEntry[Any]) -> ImporterOptionsFlow:
        """Return the integration options flow."""
        return ImporterOptionsFlow()


class ImporterOptionsFlow(OptionsFlow):
    """Configure history behavior or start an interactive import."""

    async def async_step_init(
        self, _user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the two intentional options workflows."""
        return self.async_show_menu(
            step_id="init",
            menu_options=["settings", "import_media", "github_updates"],
        )

    async def async_step_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Edit storage, history, fallback, and importer tuning."""
        entry = self.config_entry
        current = {**DEFAULT_OPTIONS, **entry.options}
        media_base = self.hass.config.media_dirs.get(entry.data[CONF_MEDIA_DIR], "")
        current_path = str(
            current.get(CONF_STORAGE_PATH)
            or Path(media_base) / entry.data[CONF_ROOT_FOLDER]
        )
        path_input = current_path
        errors: dict[str, str] = {}
        if user_input is not None:
            options = {**entry.options, **user_input}
            path_input = options.pop(CONF_STORAGE_PATH)
            try:
                root = await self.hass.async_add_executor_job(
                    resolve_library_path,
                    path_input,
                    self.hass.config.media_dirs.values(),
                )
            except StorageError:
                errors[CONF_STORAGE_PATH] = "invalid_storage_path"
            else:
                runtime = getattr(entry, "runtime_data", None)
                if (
                    runtime is not None
                    and runtime.importer.active
                    and root != runtime.storage.root
                ):
                    errors[CONF_STORAGE_PATH] = "import_already_running"
                if path_input != current_path or CONF_STORAGE_PATH in entry.options:
                    options[CONF_STORAGE_PATH] = str(root)
            try:
                parse_exact_years(str(user_input[CONF_EXACT_YEARS_AGO]))
                if int(user_input[CONF_MAX_WINDOW_DAYS]) < int(
                    user_input[CONF_CUSTOM_WINDOW_DAYS]
                ):
                    raise ValueError
            except TypeError, ValueError:
                errors["base"] = "invalid_history_options"
            if not errors:
                return self.async_create_entry(title="", data=options)
        schema = vol.Schema(
            {
                vol.Required(CONF_STORAGE_PATH, default=path_input): TextSelector(),
                vol.Required(
                    CONF_HISTORY_MODE, default=current[CONF_HISTORY_MODE]
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=[mode.value for mode in HistoryMode],
                        mode=SelectSelectorMode.DROPDOWN,
                        translation_key="history_mode",
                    )
                ),
                vol.Required(
                    CONF_CUSTOM_WINDOW_DAYS,
                    default=current[CONF_CUSTOM_WINDOW_DAYS],
                ): _number_selector(0, MAX_CONFIGURABLE_WINDOW_DAYS),
                vol.Required(
                    CONF_MINIMUM_PHOTOS,
                    default=current[CONF_MINIMUM_PHOTOS],
                ): _number_selector(0, 500),
                vol.Required(
                    CONF_MAX_WINDOW_DAYS,
                    default=current[CONF_MAX_WINDOW_DAYS],
                ): _number_selector(0, MAX_CONFIGURABLE_WINDOW_DAYS),
                vol.Required(
                    CONF_AUTO_EXPAND, default=current[CONF_AUTO_EXPAND]
                ): BooleanSelector(),
                vol.Required(
                    CONF_YEAR_FILTER, default=current[CONF_YEAR_FILTER]
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=[item.value for item in YearFilter],
                        mode=SelectSelectorMode.DROPDOWN,
                        translation_key="year_filter",
                    )
                ),
                vol.Required(
                    CONF_EXACT_YEARS_AGO,
                    default=current[CONF_EXACT_YEARS_AGO],
                ): TextSelector(),
                vol.Required(
                    CONF_FALLBACK_MODE, default=current[CONF_FALLBACK_MODE]
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=[item.value for item in FallbackMode],
                        mode=SelectSelectorMode.DROPDOWN,
                        translation_key="fallback_mode",
                    )
                ),
                vol.Required(
                    CONF_DOWNLOAD_CONCURRENCY,
                    default=current[CONF_DOWNLOAD_CONCURRENCY],
                ): _number_selector(1, 8),
                vol.Optional(
                    CONF_ALBUM_SLIDESHOW_ENTRY_IDS,
                    default=current[CONF_ALBUM_SLIDESHOW_ENTRY_IDS],
                ): TextSelector(),
            }
        )
        return self.async_show_form(
            step_id="settings",
            data_schema=schema,
            errors=errors,
        )

    async def async_step_github_updates(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Store or clear the private GitHub release credential."""
        if user_input is not None:
            options = dict(self.config_entry.options)
            token = user_input.get(CONF_GITHUB_RELEASE_TOKEN, "").strip()
            if token:
                options[CONF_GITHUB_RELEASE_TOKEN] = token
            else:
                options.pop(CONF_GITHUB_RELEASE_TOKEN, None)
            return self.async_create_entry(title="", data=options)
        return self.async_show_form(
            step_id="github_updates",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_GITHUB_RELEASE_TOKEN): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                }
            ),
        )

    async def async_step_import_media(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Start Picker and expose the official external URL."""
        runtime: ImporterRuntime = self.config_entry.runtime_data
        destinations = list(runtime.collections)
        if user_input is None:
            selected = str(
                self.config_entry.options.get(
                    CONF_IMPORT_DESTINATION,
                    DEFAULT_OPTIONS[CONF_IMPORT_DESTINATION],
                )
            )
            default_destination = (
                selected
                if selected in destinations
                else (
                    DEFAULT_COLLECTION
                    if DEFAULT_COLLECTION in destinations
                    else destinations[0]
                )
            )
            return self.async_show_form(
                step_id="import_media",
                data_schema=vol.Schema(
                    {
                        vol.Required(
                            CONF_IMPORT_DESTINATION,
                            default=default_destination,
                        ): vol.In(destinations)
                    }
                ),
            )
        try:
            session = await runtime.importer.async_start(
                str(user_input[CONF_IMPORT_DESTINATION])
            )
        except ImportAlreadyRunningError:
            return self.async_show_form(
                step_id="import_media",
                data_schema=vol.Schema(
                    {vol.Required(CONF_IMPORT_DESTINATION): vol.In(destinations)}
                ),
                errors={"base": "import_already_running"},
            )
        picker_uri = session.picker_uri
        assert picker_uri is not None  # Enforced by async_create_session.
        return self.async_show_form(
            step_id="picker_ready",
            data_schema=vol.Schema({}),
            description_placeholders={"picker_uri": picker_uri},
        )

    async def async_step_picker_ready(
        self, _user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Close options; the durable import continues in the background."""
        return self.async_create_entry(title="", data=dict(self.config_entry.options))


def _number_selector(minimum: int, maximum: int) -> NumberSelector:
    return NumberSelector(
        NumberSelectorConfig(
            min=minimum,
            max=maximum,
            step=1,
            mode=NumberSelectorMode.BOX,
        )
    )
