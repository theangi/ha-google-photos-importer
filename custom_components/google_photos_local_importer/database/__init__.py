"""SQLite persistence for Google Photos Local Importer."""

from __future__ import annotations

from pathlib import Path

from homeassistant.core import HomeAssistant

from .assets import AssetDatabaseOperations
from .imports import ImportDatabaseOperations


class LibraryDatabase(AssetDatabaseOperations, ImportDatabaseOperations):
    """Public database facade for assets and resumable import sessions."""

    def __init__(self, hass: HomeAssistant, path: Path) -> None:
        """Initialize the SQLite database wrapper."""
        super().__init__(hass, path)


__all__ = ["LibraryDatabase"]
