"""Repair flows for Google Photos Local Importer."""

import probatio
from homeassistant.components.repairs import RepairsFlow, RepairsFlowResult
from homeassistant.core import HomeAssistant


class RestartHomeAssistantFlow(RepairsFlow):
    """Restart Home Assistant after the user confirms the installed update."""

    async def async_step_init(
        self, user_input: dict[str, str] | None = None
    ) -> RepairsFlowResult:
        """Show a confirmation before restarting Home Assistant."""
        return await self.async_step_confirm()

    async def async_step_confirm(
        self, user_input: dict[str, str] | None = None
    ) -> RepairsFlowResult:
        """Restart Home Assistant after confirmation."""
        if user_input is not None:
            await self.hass.services.async_call(
                "homeassistant", "restart", blocking=True
            )
            return self.async_abort(reason="restart_initiated")

        return self.async_show_form(
            step_id="confirm",
            data_schema=probatio.Schema({}),
        )


async def async_create_fix_flow(
    _hass: HomeAssistant,
    _issue_id: str,
    _data: dict[str, str | int | float | None] | None,
) -> RepairsFlow:
    """Create the restart confirmation flow."""
    return RestartHomeAssistantFlow()
