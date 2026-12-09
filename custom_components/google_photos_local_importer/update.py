"""Offer verified GitHub releases for the integration."""

import asyncio
import ctypes
import hashlib
import io
import json
import os
import re
import shutil
import tempfile
import zipfile
from datetime import timedelta
from pathlib import Path
from typing import Any

import aiohttp
from homeassistant.components.update import UpdateEntity, UpdateEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from packaging.version import Version

from . import ImporterConfigEntry
from .const import DOMAIN, NAME

SCAN_INTERVAL = timedelta(hours=1)
REPO = "theangi/ha-google-photos-importer"
API = f"https://api.github.com/repos/{REPO}"
LIMIT = 8 * 1024 * 1024
TARGET = Path(__file__).parent
ASSET_NAME = f"{DOMAIN}.zip"
RESTART_REQUIRED_ISSUE = "restart_required"


async def async_setup_entry(
    _hass: HomeAssistant,
    entry: ImporterConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Expose the GitHub release update entity."""
    async_add_entities([ImporterUpdate(entry)], True)


def disk_version(target: Path) -> str:
    return str(json.loads((target / "manifest.json").read_text())["version"])


def install_archive(data: bytes, digest: str, version: str, target: Path) -> None:
    """Verify the release and atomically replace the integration on Linux."""
    if "sha256:" + hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("Invalid release digest")
    if Version(version) <= Version(disk_version(target)):
        raise ValueError("Version is already installed or older")
    with tempfile.TemporaryDirectory(dir=target.parent.parent) as work:
        staged = Path(work) / DOMAIN
        staged.mkdir()
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            files = archive.infolist()
            if len(files) > 512 or sum(f.file_size for f in files) > LIMIT:
                raise ValueError("Release exceeds archive limits")
            for item in files:
                parts = item.filename.removesuffix("/").split("/")
                if any(p in {"", ".", ".."} or "\\" in p for p in parts):
                    raise ValueError("Unexpected archive path")
                if item.is_dir():
                    continue
                destination = staged.joinpath(*parts)
                destination.parent.mkdir(parents=True, exist_ok=True)
                with destination.open("xb") as output, archive.open(item) as source:
                    shutil.copyfileobj(source, output)
        manifest = json.loads((staged / "manifest.json").read_text())
        if manifest["domain"] != DOMAIN or manifest["version"] != version:
            raise ValueError("Release manifest mismatch")
        for required in (
            "__init__.py",
            "update.py",
            "repairs.py",
            "config_flow.py",
            "strings.json",
            "translations/en.json",
        ):
            if not (staged / required).is_file():
                raise ValueError("Incomplete integration release")
        rename = ctypes.CDLL(None, use_errno=True).renameat2
        if rename(-100, os.fsencode(target), -100, os.fsencode(staged), 2):
            raise OSError(ctypes.get_errno(), "Atomic installation failed")


class ImporterUpdate(UpdateEntity):
    _attr_name = NAME
    _attr_supported_features = UpdateEntityFeature.INSTALL
    _attr_title = NAME

    def __init__(self, entry: ImporterConfigEntry) -> None:
        self._attr_unique_id = f"{entry.entry_id}_integration_update"
        self._asset: tuple[str, int, str] | None = None
        self._release_notes: str | None = None

    async def async_release_notes(self) -> str | None:
        """Return the complete changelog for the offered release."""
        return self._release_notes

    async def _get(self, url: str, accept: str) -> bytes:
        session = async_get_clientsession(self.hass)
        headers = {
            "Accept": accept,
            "User-Agent": "Home-Assistant-Google-Photos-Local-Importer",
        }
        async with session.get(
            url, headers=headers, timeout=aiohttp.ClientTimeout(total=60)
        ) as r:
            r.raise_for_status()
            data = bytearray()
            async for chunk in r.content.iter_chunked(65536):
                data.extend(chunk)
                if len(data) > LIMIT:
                    raise ValueError("Release response too large")
            return bytes(data)

    async def async_update(self) -> None:
        self._asset = None
        self._attr_latest_version = None
        self._attr_release_url = None
        self._attr_release_summary = None
        self._release_notes = None
        self._attr_available = False
        self._attr_installed_version = await self.hass.async_add_executor_job(
            disk_version, TARGET
        )
        try:
            release = json.loads(
                await self._get(f"{API}/releases/latest", "application/vnd.github+json")
            )
            tag = release["tag_name"]
            if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag):
                raise ValueError("Unsupported tag")
            asset = next(
                (a for a in release["assets"] if a["name"] == ASSET_NAME), None
            )
            if asset is None:
                raise ValueError("Release archive is missing")
            if not isinstance(asset["id"], int) or not re.fullmatch(
                r"sha256:[a-f0-9]{64}", asset["digest"]
            ):
                raise ValueError("Invalid release asset")
            latest = tag[1:]
            self._asset = (latest, asset["id"], asset["digest"])
            self._attr_latest_version = latest
            self._release_notes = release.get("body") or None
            self._attr_release_summary = self._release_notes
            self._attr_release_url = f"https://github.com/{REPO}/releases/tag/{tag}"
            self._attr_available = True
        except (
            aiohttp.ClientError,
            TimeoutError,
            ValueError,
            TypeError,
            KeyError,
        ):
            return

    async def async_install(
        self, version: str | None, backup: bool, **kwargs: Any
    ) -> None:
        lock = self.hass.data.setdefault(f"{DOMAIN}_release_lock", asyncio.Lock())
        async with lock:
            await self.async_update()
            if not self._asset or version not in (None, self._asset[0]):
                raise HomeAssistantError(
                    "The requested Google Photos Local Importer release is unavailable"
                )
            latest, asset_id, digest = self._asset
            try:
                data = await self._get(
                    f"{API}/releases/assets/{asset_id}", "application/octet-stream"
                )
                await self.hass.async_add_executor_job(
                    install_archive, data, digest, latest, TARGET
                )
            except (
                aiohttp.ClientError,
                TimeoutError,
                OSError,
                ValueError,
                KeyError,
                zipfile.BadZipFile,
            ) as err:
                raise HomeAssistantError(
                    "Google Photos Local Importer release installation failed"
                ) from err
            self._attr_installed_version = latest
            self.async_write_ha_state()
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                RESTART_REQUIRED_ISSUE,
                is_fixable=True,
                is_persistent=True,
                severity=ir.IssueSeverity.WARNING,
                translation_key=RESTART_REQUIRED_ISSUE,
                translation_placeholders={"version": latest},
            )
