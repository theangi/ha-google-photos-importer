"""Privacy-preserving config-entry diagnostics."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from . import ImporterConfigEntry
from .const import CONF_GITHUB_RELEASE_TOKEN, CONF_STORAGE_PATH


async def async_get_config_entry_diagnostics(
    _hass: HomeAssistant,
    entry: ImporterConfigEntry,
) -> dict[str, Any]:
    """Return counts and modes while omitting OAuth tokens, URLs, and paths."""
    runtime = entry.runtime_data
    selection = runtime.history_selection
    status = runtime.importer.status
    return {
        "entry": {
            "title": entry.title,
            "options": {
                key: value
                for key, value in entry.options.items()
                if key not in {CONF_GITHUB_RELEASE_TOKEN, CONF_STORAGE_PATH}
            },
        },
        "storage": {
            "link_mode": runtime.storage.link_mode,
            "stats": dict(runtime.library_stats),
        },
        "import": {
            "state": status.state,
            "destination": status.destination,
            "current": status.current,
            "total": status.total,
            "last_error": status.last_error,
        },
        "on_this_week": (
            {
                "count": len(selection.asset_ids),
                "historical_count": selection.historical_count,
                "fallback_count": selection.fallback_count,
                "years": list(selection.years),
                "window_start": selection.window_start.isoformat(),
                "window_end": selection.window_end.isoformat(),
                "effective_window_days": selection.effective_window_days,
                "mode": selection.mode,
            }
            if selection
            else None
        ),
    }
