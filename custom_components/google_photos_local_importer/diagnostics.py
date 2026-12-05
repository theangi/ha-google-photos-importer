"""Privacy-preserving config-entry diagnostics."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from . import ImporterConfigEntry
from .const import CONF_STORAGE_PATH


async def async_get_config_entry_diagnostics(
    _hass: HomeAssistant,
    entry: ImporterConfigEntry,
) -> dict[str, Any]:
    """Return counts and modes while omitting OAuth tokens, URLs, and paths."""
    runtime = entry.runtime_data
    status = runtime.importer.status
    return {
        "entry": {
            "title": entry.title,
            "options": {
                key: value
                for key, value in entry.options.items()
                if key != CONF_STORAGE_PATH
            },
        },
        "storage": {
            "link_mode": runtime.storage.link_mode,
            "stats": dict(runtime.library_stats),
        },
        "import": {
            "state": status.state,
            "current": status.current,
            "total": status.total,
            "last_error": status.last_error,
        },
    }
