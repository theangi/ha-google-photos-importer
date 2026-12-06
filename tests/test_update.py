"""Private release download and installation tests."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch
from zipfile import ZipFile

import pytest
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.google_photos_local_importer import update
from custom_components.google_photos_local_importer.const import (
    DOMAIN,
)


def release_archive(version: str, *, extra_name: str | None = None) -> bytes:
    """Build the same ZIP layout as the release workflow."""
    source = Path(update.__file__).parent
    output = io.BytesIO()
    with ZipFile(output, "w") as archive:
        for name in (
            "__init__.py",
            "update.py",
            "config_flow.py",
            "strings.json",
            "translations/en.json",
        ):
            archive.write(source / name, name)
        archive.writestr(
            "manifest.json", json.dumps({"domain": DOMAIN, "version": version})
        )
        if extra_name:
            archive.writestr(extra_name, "invalid")
    return output.getvalue()


def digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def installed_directory(tmp_path: Path) -> Path:
    target = tmp_path / "custom_components" / DOMAIN
    target.mkdir(parents=True)
    (target / "manifest.json").write_text(json.dumps({"version": "0.1.4"}))
    return target


@pytest.mark.asyncio
async def test_release_offered_and_installed(hass, tmp_path: Path) -> None:
    target = installed_directory(tmp_path)
    archive = release_archive("0.1.5")
    metadata = json.dumps(
        {
            "tag_name": "v0.1.5",
            "body": "- Add a feature.\n- Fix a bug.",
            "assets": [
                {"name": update.ASSET_NAME, "id": 17, "digest": digest(archive)}
            ],
        }
    ).encode()
    entry = MockConfigEntry(domain=DOMAIN)
    entity = update.ImporterUpdate(entry)
    entity.hass = hass
    with (
        patch.object(update, "TARGET", target),
        patch.object(
            entity, "_get", AsyncMock(side_effect=[metadata, metadata, archive])
        ),
        patch.object(entity, "async_write_ha_state"),
    ):
        await entity.async_update()
        assert entity.available
        assert entity.installed_version == "0.1.4"
        assert entity.latest_version == "0.1.5"
        assert entity.release_summary == "- Add a feature.\n- Fix a bug."
        assert await entity.async_release_notes() == "- Add a feature.\n- Fix a bug."
        assert entity.state == "on"
        await entity.async_install("0.1.5", False)
        assert entity.state == "off"
        assert update.disk_version(target) == "0.1.5"
        issue = ir.async_get(hass).async_get_issue(
            DOMAIN, update.RESTART_REQUIRED_ISSUE
        )
        assert issue is not None
        assert issue.translation_key == "restart_required"
        assert issue.translation_placeholders == {"version": "0.1.5"}
        assert issue.severity is ir.IssueSeverity.WARNING
        assert issue.is_persistent


def test_invalid_release_preserves_installed_version(tmp_path: Path) -> None:
    target = installed_directory(tmp_path)
    archive = release_archive("0.1.5", extra_name="../outside")
    with pytest.raises(ValueError, match="digest"):
        update.install_archive(archive, "sha256:wrong", "0.1.5", target)
    with pytest.raises(ValueError, match="archive path"):
        update.install_archive(archive, digest(archive), "0.1.5", target)
    assert update.disk_version(target) == "0.1.4"
