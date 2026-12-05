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
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)

from .const import (
    CONF_MEDIA_DIR,
    CONF_MEDIA_TYPES,
    CONF_ROOT_FOLDER,
    CONF_STORAGE_PATH,
    CONFIG_ENTRY_VERSION,
    DEFAULT_MEDIA_DIR,
    DEFAULT_OPTIONS,
    DEFAULT_ROOT_FOLDER,
    DOMAIN,
    NAME,
    PICKER_SCOPE,
    PRIVACY_URL,
)
from .models import ImportAlreadyRunningError, StorageError
from .runtime import ImporterRuntime
from .storage import resolve_library_path, sanitize_folder_name

_LOGGER = logging.getLogger(__name__)
CONF_CONFIRM_ENCRYPTED_STORAGE = "confirm_encrypted_storage"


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
            root = sanitize_folder_name(str(user_input[CONF_ROOT_FOLDER]))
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

    async def async_step_auth(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the encrypted-storage requirement immediately before OAuth."""
        if user_input is not None:
            return await super().async_step_auth(user_input)
        return self.async_show_form(
            step_id="security_confirm",
            data_schema=vol.Schema(
                {vol.Required(CONF_CONFIRM_ENCRYPTED_STORAGE, default=False): bool}
            ),
            description_placeholders={"privacy_url": PRIVACY_URL},
        )

    async def async_step_security_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Require affirmative confirmation before redirecting to Google."""
        schema = vol.Schema(
            {vol.Required(CONF_CONFIRM_ENCRYPTED_STORAGE, default=False): bool}
        )
        if user_input is None:
            return self.async_show_form(
                step_id="security_confirm",
                data_schema=schema,
                description_placeholders={"privacy_url": PRIVACY_URL},
            )
        if not user_input.get(CONF_CONFIRM_ENCRYPTED_STORAGE):
            return self.async_show_form(
                step_id="security_confirm",
                data_schema=schema,
                errors={CONF_CONFIRM_ENCRYPTED_STORAGE: "encrypted_storage_required"},
                description_placeholders={"privacy_url": PRIVACY_URL},
            )
        return await super().async_step_auth()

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
    """Configure importer behavior or start an interactive import."""

    def __init__(self) -> None:
        self._pending_options: dict[str, Any] | None = None

    async def async_step_init(
        self, _user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the two intentional options workflows."""
        return self.async_show_menu(
            step_id="init",
            menu_options=["settings", "import_media"],
        )

    async def async_step_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Edit the destination path and media types."""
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
            path_input = str(options.pop(CONF_STORAGE_PATH)).strip()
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
            if not errors:
                options[CONF_STORAGE_PATH] = str(root)
                previous = str(entry.options.get(CONF_STORAGE_PATH) or current_path)
                if str(root) != previous:
                    self._pending_options = options
                    return self.async_show_form(
                        step_id="path_change_confirm",
                        data_schema=vol.Schema({}),
                        description_placeholders={
                            "previous_path": previous,
                            "new_path": str(root),
                        },
                    )
                return self.async_create_entry(title="", data=options)
        schema = vol.Schema(
            {
                vol.Required(CONF_STORAGE_PATH, default=path_input): TextSelector(),
                vol.Required(
                    CONF_MEDIA_TYPES, default=current[CONF_MEDIA_TYPES]
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=["photos", "photos_and_videos"],
                        mode=SelectSelectorMode.DROPDOWN,
                        translation_key="media_types",
                    )
                ),
            }
        )
        return self.async_show_form(
            step_id="settings",
            data_schema=schema,
            errors=errors,
        )

    async def async_step_path_change_confirm(
        self, _user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm the new location after explaining duplicate-file risk."""
        return self.async_create_entry(
            title="", data=self._pending_options or dict(self.config_entry.options)
        )

    async def async_step_import_media(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Start Picker and expose the official external URL."""
        runtime: ImporterRuntime = self.config_entry.runtime_data
        if user_input is None:
            return self.async_show_form(
                step_id="import_media",
                data_schema=vol.Schema({}),
            )
        try:
            session = await runtime.importer.async_start()
        except ImportAlreadyRunningError:
            return self.async_show_form(
                step_id="import_media",
                data_schema=vol.Schema({}),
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
