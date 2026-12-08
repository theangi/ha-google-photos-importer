"""Options flow for local library and media-type settings."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlowResult, OptionsFlow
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
    DEFAULT_OPTIONS,
)
from .models import StorageError
from .schema_compat import ConfigSchema
from .storage import resolve_library_path


class ImporterOptionsFlow(OptionsFlow):
    """Configure destination and media types."""

    def __init__(self) -> None:
        self._pending_options: dict[str, Any] | None = None

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Open settings directly from the integration's Configure button."""
        return await self.async_step_settings(user_input)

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
                        data_schema=ConfigSchema({}),
                        description_placeholders={
                            "previous_path": previous,
                            "new_path": str(root),
                        },
                    )
                return self.async_create_entry(title="", data=options)
        schema = ConfigSchema(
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
