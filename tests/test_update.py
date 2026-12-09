"""GitHub release download and installation tests."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch
from zipfile import ZipFile

import pytest
from homeassistant.core import ServiceRegistry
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
            "repairs.py",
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
        assert issue.is_fixable


@pytest.mark.asyncio
async def test_restart_repair_confirms_and_starts_home_assistant_restart(hass) -> None:
    from homeassistant.data_entry_flow import FlowResultType

    from custom_components.google_photos_local_importer.repairs import (
        RestartHomeAssistantFlow,
        async_create_fix_flow,
    )

    ir.async_create_issue(
        hass,
        DOMAIN,
        update.RESTART_REQUIRED_ISSUE,
        is_fixable=True,
        is_persistent=True,
        severity=ir.IssueSeverity.WARNING,
        translation_key="restart_required",
        translation_placeholders={"version": "0.1.5"},
    )
    flow = await async_create_fix_flow(hass, update.RESTART_REQUIRED_ISSUE, None)
    assert isinstance(flow, RestartHomeAssistantFlow)
    strings = json.loads((Path(update.__file__).parent / "strings.json").read_text())
    assert (
        strings["issues"]["restart_required"]["fix_flow"]["step"]["confirm"]["submit"]
        == "Restart now"
    )
    flow.hass = hass
    flow.handler = DOMAIN
    flow.context = {"issue_id": update.RESTART_REQUIRED_ISSUE}
    flow.flow_id = "restart-flow"
    with patch.object(ServiceRegistry, "async_call", new=AsyncMock()) as async_call:
        result = await flow.async_step_init()
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "confirm"
        assert async_call.await_count == 0

        result = await flow.async_step_confirm(user_input={})

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "restart_initiated"
    async_call.assert_awaited_once_with("homeassistant", "restart", blocking=True)
    assert (
        ir.async_get(hass).async_get_issue(DOMAIN, update.RESTART_REQUIRED_ISSUE)
        is not None
    )


def test_invalid_release_preserves_installed_version(tmp_path: Path) -> None:
    target = installed_directory(tmp_path)
    archive = release_archive("0.1.5", extra_name="../outside")
    with pytest.raises(ValueError, match="digest"):
        update.install_archive(archive, "sha256:wrong", "0.1.5", target)
    with pytest.raises(ValueError, match="archive path"):
        update.install_archive(archive, digest(archive), "0.1.5", target)
    assert update.disk_version(target) == "0.1.4"
