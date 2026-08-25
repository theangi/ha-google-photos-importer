"""Application Credentials support for Google's OAuth endpoints."""

from __future__ import annotations

from homeassistant.components.application_credentials import (
    AuthorizationServer,
    ClientCredential,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.config_entry_oauth2_flow import LocalOAuth2Implementation

from .const import GOOGLE_AUTH_URL, GOOGLE_TOKEN_URL


async def async_get_authorization_server(_hass: HomeAssistant) -> AuthorizationServer:
    """Return Google's authorization and token endpoints."""
    return AuthorizationServer(
        authorize_url=GOOGLE_AUTH_URL,
        token_url=GOOGLE_TOKEN_URL,
    )


async def async_get_auth_implementation(
    hass: HomeAssistant,
    auth_domain: str,
    credential: ClientCredential,
) -> LocalOAuth2Implementation:
    """Build the local OAuth implementation selected by the user."""
    server = await async_get_authorization_server(hass)
    return LocalOAuth2Implementation(
        hass,
        auth_domain,
        credential.client_id,
        credential.client_secret,
        server.authorize_url,
        server.token_url,
    )


async def async_get_description_placeholders(
    _hass: HomeAssistant,
) -> dict[str, str]:
    """Return the official Google credential setup link."""
    return {
        "console_url": "https://console.cloud.google.com/apis/credentials",
    }
