# Google Photos Local Importer

[![Open your Home Assistant instance and open this repository in the Marketplace](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=theangi&repository=ha-google-photos-importer&category=integration)

![Landscape photo prints downloading from a cloud to a home server](docs/importer-cover.webp)

A Home Assistant integration for copying selected photos from Google Photos to
a local media directory. It uses Google's official
[Photos Picker API](https://developers.google.com/photos/picker/guides/get-started-picker).

The code was generated with AI and tested by a human.

## What it does

- Imports only the items you select in Google Photos Picker.
- Stores photos in `photos/` and, optionally, videos in `videos/` below the
  configured media folder.
- Avoids duplicate imports and can resume interrupted ones. The Home Assistant
  sidebar includes a local gallery.
- Shows live import status and progress in the gallery, refreshes the photos
  automatically after selection, and briefly highlights newly imported photos.
- Lets you remove local copies without affecting the originals in Google Photos.

The integration handles selected imports only. Library sync, album browsing,
and date-based views are outside its scope. Changing the configured path leaves
the old files in place; clean that folder manually if needed.

## Requirements

- Home Assistant 2026.8 or later.
- A writable Home Assistant media directory.
- A Google Cloud project with the Google Photos Picker API enabled.
- An OAuth client of type **Web application**, configured with the callback
URL shown by Home Assistant.
- A Google OAuth client created and controlled by the person installing the
  integration. The project maintainer does not provide a shared OAuth client.

## Install and configure

1. In Home Assistant 2026.11 or later, open the repository from the Marketplace
   using the badge above and install it. On older versions, add this repository
   to HACS as a custom integration, or copy
   `custom_components/google_photos_local_importer` into
   `/config/custom_components/`.
2. For a Marketplace installation, continue directly to setup. For HACS or
   manual installation, restart Home Assistant first.
3. Add Google Photos Local Importer under **Settings → Devices & services**.
   Choose a Home Assistant media directory and folder. The form shows the
   default destination and checks that the selected location is writable.
4. When Home Assistant requests Application Credentials, open the linked Google
   Cloud Console, create or select a project, enable **Google Photos Picker API**,
   and create an OAuth client of type **Web application**. Use the exact redirect
   URI shown by Home Assistant. The similarly named **Google Picker API** is a
   different service. Enter the client ID and client secret in Home Assistant.
5. Configure the OAuth audience for your use. For personal use, Google may
   allow an applicable personal-use exception. For an external app in Testing,
   add your Google account to the test users. Testing mode has an audience cap
   and can issue refresh tokens that expire after seven days. Do not use
   Testing mode as a long-term public deployment. If you want other people to
   use a production OAuth app, follow Google's current verification and any
   security-assessment requirements for the scopes and use case. See Google's
   [OAuth publishing and verification guidance](https://developers.google.com/identity/protocols/oauth2/production-readiness/overview).
6. Confirm the encrypted-storage requirement, then complete Google's consent
   flow. To change the destination or enable videos, open the integration's
   **Configure** screen.
7. Open the **Google Photos** sidebar page and press **Import new photos**. Open
   the link in the Home Assistant notification, select items in Google Photos
   Picker, and press **Done**.
   You can close the Picker tab after Done. If selection is still open, the
   notification link returns to the same Picker session.

The **Import status** sensor reports `waiting_for_selection`, `downloading`,
`finalizing`, `completed`, `partial`, or an actionable error state. Its
`message` attribute provides a readable status, while `current`, `total`, and
`progress` show activity. After completion,
`last_imported`, `last_already_present`, `last_skipped`, and `last_failed`
summarize the selection. You can place this sensor and the import button on a
dashboard with Home Assistant's built-in entity cards.

If the Picker expires, start a new import. If Google access is revoked,
complete the Home Assistant reauthentication flow. A storage error remains in
the status sensor; check that the destination is writable and contains only
files managed by this integration before retrying. Existing files in the
configured output folders are preserved when an unrelated file is found.

The OAuth scope is limited to
`https://www.googleapis.com/auth/photospicker.mediaitems.readonly`. The Picker
does not support whole-album selection or pre-filtering by media type. When
videos are disabled, selected videos are skipped without being downloaded.

To remove one imported photo, use its delete control in the gallery and confirm
the photo name in the prompt. To erase the entire importer library, choose
**Delete all local copies** in the gallery and type `DELETE` to confirm. Both
operations remove Home Assistant copies only; they do not delete media from
Google Photos. The `google_photos_local_importer.delete_all_local_data` action
remains available for automations. Removing the integration alone leaves its
configured storage folder in place.

## Encrypted storage and Google policy

Google requires Photos user data and OAuth tokens to be encrypted at rest, with
appropriate key management. This integration does not encrypt either one. Use it
only when encrypted persistent storage covers both the Home Assistant
configuration (including `.storage/core.config_entries`) and the configured
media path. Protect encryption keys with a TPM, HSM, or equivalent key
management system, and encrypt backups containing this data.

At setup, the integration asks you to confirm this requirement immediately
before opening Google OAuth. It cannot detect or verify the host encryption;
the operator is responsible for meeting it. Publication of this source code is
not approval or verification of an OAuth project. Verification and security
assessment requirements depend on the OAuth audience, requested scopes, and
use case. Personal-use and testing exceptions may apply; a production app for
other users must follow Google's current requirements. A setup confirmation is
an acknowledgement only, not a technical compliance check.

See [PRIVACY.md](PRIVACY.md) for the full data-handling notice and [Google
Photos API policy](https://developers.google.com/photos/support/api-policy).

## Local checks

```bash
uv sync --extra dev
uv run ruff check custom_components tests
uv run mypy custom_components/google_photos_local_importer
uv run pytest
```

## License

MIT. See [LICENSE](LICENSE).
