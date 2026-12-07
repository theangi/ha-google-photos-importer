# Google Photos Local Importer

[![Open your Home Assistant instance and open this repository in the Marketplace](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=theangi&repository=ha-google-photos-importer&category=integration)

![Landscape photo prints downloading from a cloud to a home server](docs/importer-cover.webp)

A small Home Assistant integration for manually copying selected Google Photos
media into a local media directory. It uses Google's official
[Photos Picker API](https://developers.google.com/photos/picker/guides/get-started-picker).

## What it does

- Imports only the items you explicitly select in Google Photos Picker.
- Imports photos by default. You can enable videos in the integration options.
- Writes local files below the configured folder: photos go in `photos/` and,
  when enabled, videos go in `videos/`.
- Deduplicates repeated selections and resumes a Picker session after a Home
  Assistant restart when that session is still valid. An interrupted finalization
  resumes from the local index even if the Picker has expired.
- Offers public GitHub releases through the Home Assistant update entity; no
  GitHub token is needed.
- Adds a **Google Photos** page in the Home Assistant sidebar with a responsive
  grid of locally stored photos, full-size preview, and controls to import or
  delete local copies.
- Does not synchronize the library, browse albums, create collections, build
  date-based views, or provide media history.

The configured folder defaults to `/media/photo-frame` on Home Assistant OS
with the standard `local` media directory. The private importer index and
content-addressed source copies are stored in the hidden
`.google_photos_local_importer/` folder inside it. The visible output folders
are `photos/` and `videos/`.

Open **Google Photos** in the Home Assistant sidebar to browse photos already
stored on Home Assistant. The page shows the configured library path, loads
photos in pages, and opens a full-size preview. Viewing the local gallery does
not require Google access. Select **Import new photos** to open Google Photos
Picker. Hover over a photo and select its delete icon to remove that imported
copy from Home Assistant storage after confirming. This does not delete the
original in Google Photos. The existing Home Assistant **Media** browser remains
available for browsing the rest of the media directory.

Changing the configured path leaves the old files in place. The options flow
shows both paths and warns that importing the same items again may create
duplicates. Review and clean the old folder manually if needed.

## Requirements

- Home Assistant 2026.8 or later.
- A writable Home Assistant media directory.
- A Google Cloud project with the Google Photos Picker API enabled.
- An OAuth client of type **Web application**, configured with the callback
URL shown by Home Assistant.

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
5. Confirm the encrypted-storage requirement, then complete Google's consent
   flow. To change the destination or enable videos, open the integration's
   **Configure** screen.
6. Open the **Google Photos** sidebar page and press **Import new photos**. Open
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
the prompt. To erase the entire importer library, call the
`google_photos_local_importer.delete_all_local_data` action with `confirm: DELETE`.
Both operations remove Home Assistant copies only; they do not delete media
from Google Photos. Removing the integration alone leaves its configured
storage folder in place.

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
not Google approval or OAuth verification. Google requires OAuth verification
for Photos API applications; confirm the production project scope class and any
security assessment requirements with Google.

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
