# Google Photos Local Importer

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
  Assistant restart when that session is still valid.
- Offers public GitHub releases through the Home Assistant update entity; no
  GitHub token is needed.
- Does not synchronize the library, browse albums, create collections, build
  date-based views, or provide media history.

The configured folder defaults to `/media/photo-frame` on Home Assistant OS
with the standard `local` media directory. The private importer index and
content-addressed source copies are stored in the hidden
`.google_photos_local_importer/` folder inside it. The visible output folders
are `photos/` and `videos/`.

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

1. Install through HACS using this repository as a custom integration, or copy
   `custom_components/google_photos_local_importer` into
   `/config/custom_components/`.
2. Restart Home Assistant.
3. Configure Google Photos Picker API and an OAuth Web client in Google Cloud.
   Use the exact redirect URI shown by Home Assistant.
4. Add Google Photos Local Importer under **Settings → Devices & services**,
   select the `local` media directory and complete Google's consent flow.
5. To change the destination or enable videos, open the integration's
   **Configure** screen.
6. Press **Import from Google Photos**, select items in Picker, and press
   **Done**. Import progress is available in the import status sensor.

The OAuth scope is limited to
`https://www.googleapis.com/auth/photospicker.mediaitems.readonly`. The Picker
does not support whole-album selection or pre-filtering by media type. When
videos are disabled, selected videos are skipped without being downloaded.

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
