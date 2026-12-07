"""Google OAuth Application Credentials integration tests."""

from __future__ import annotations

from homeassistant.components.application_credentials import ClientCredential

from custom_components.google_photos_local_importer.application_credentials import (
    async_get_auth_implementation,
    async_get_authorization_server,
    async_get_description_placeholders,
)
from custom_components.google_photos_local_importer.const import (
    GOOGLE_AUTH_URL,
    GOOGLE_TOKEN_URL,
)


async def test_google_application_credentials_use_official_oauth_endpoints(
    hass,
) -> None:
    server = await async_get_authorization_server(hass)

    assert server.authorize_url == GOOGLE_AUTH_URL
    assert server.token_url == GOOGLE_TOKEN_URL


async def test_auth_implementation_uses_saved_client_credentials(hass) -> None:
    credential = ClientCredential(
        client_id="google-client-id",
        client_secret="google-client-secret",
    )

    implementation = await async_get_auth_implementation(
        hass, "google_photos_local_importer", credential
    )

    assert implementation.client_id == credential.client_id
    assert implementation.client_secret == credential.client_secret
    assert implementation.authorize_url == GOOGLE_AUTH_URL
    assert implementation.token_url == GOOGLE_TOKEN_URL


async def test_application_credentials_link_opens_google_cloud_console(hass) -> None:
    placeholders = await async_get_description_placeholders(hass)

    assert placeholders == {
        "console_url": "https://console.cloud.google.com/apis/credentials",
    }
