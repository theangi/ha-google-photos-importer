# Google Photos Local Importer for Home Assistant

![Landscape photo prints downloading from a cloud to a home server](docs/importer-cover.webp)

A privacy-first custom integration that uses only the
[official Google Photos Picker API](https://developers.google.com/photos/picker/guides/get-started-picker)
for occasional, manual imports. Home Assistant immediately downloads the media
explicitly selected by the user, indexes it in SQLite, and then generates
collections and the **On This Week** view exclusively from the local copies.

This integration does not synchronize Google Photos and cannot freely query a
personal library. It does not use scraping, public album links, telemetry,
analytics, or cloud services other than Google Picker and optional GitHub release checks.

The complete disclosure about data handling, retention, and deletion is in
[PRIVACY.md](PRIVACY.md).

> [!WARNING]
> This version stores photos and videos unencrypted under `/media`. The
> [Photos API User Data and Developer Policy](https://developers.google.com/photos/support/api-policy)
> requires user data to be encrypted at rest. The current design is suitable
> only for an informed personal installation on protected storage; **it must
> not be distributed publicly or represented as a compliant integration** until at-rest
> encryption, secure key management, and a complete review of Google's
> requirements have been added. Releases in this private repository are for
> the owner's installation. Tokens stored by Home Assistant's standard storage
> also require encryption of the underlying volume to meet the same requirement.

## Features

- OAuth through Home Assistant Application Credentials, using only the
  `photospicker.mediaitems.readonly` scope.
- A manual Picker supporting the official limit of 2,000 items per session,
  complete pagination, and polling according to the `pollInterval` and
  `timeoutIn` values returned by Google.
- Immediate authenticated downloads: photos with `=d` and videos with `=dv`.
- Atomic `.part` downloads, signature-based MIME verification, sanitized file
  names, path traversal protection, and a SHA-256 digest for every asset.
- Deduplication by Google media item ID and mandatory SHA-256 digest. The weaker
  filename-and-size comparison is unnecessary as a fallback because every
  completed download is hashed. An asset can belong to several collections,
  while its bytes exist only once.
- SQLite metadata and indexes designed for 10,000–50,000 items, with no daily
  scan of JPEG files.
- Default collections named `normale`, `natale`, `vacanze`, `compleanni`, and
  `preferite`, plus custom collections.
- Photo and video imports. Slideshows use compatible photos only; videos and
  non-renderable photo formats have dedicated views.
- On This Week modes for `same_day`, ±3, ±7, ±14, a custom window, and the same
  ISO week, with current-year exclusion, year filters, automatic window
  expansion, and configurable fallback behavior.
- Automatic refresh at 00:05 in the Home Assistant time zone, plus manual
  refresh from an entity or action.
- Imports can resume after a restart while the Picker session remains valid.

## Requirements

- Home Assistant 2026.8.0 or later.
- A configured, writable Media directory. On Home Assistant OS, the `local`
  directory normally maps to `/media`.
- A personal Google Cloud project with the **Google Photos Picker API** enabled.
  Note that the Google Drive “Google Picker API” is a different product.
- An OAuth client of type **Web application**.

## Manual installation

1. Copy `custom_components/google_photos_local_importer` to
   `/config/custom_components/google_photos_local_importer`.
2. Restart Home Assistant.
3. In Google Cloud Console, enable the Google Photos Picker API and configure
   the OAuth consent screen. If the app is in Testing mode, add your Google
   account as a test user.
4. Create an OAuth 2.0 Client ID of type Web application. Use **exactly the
   redirect URI shown by Home Assistant** on the Application Credentials page
   (often `https://my.home-assistant.io/redirect/oauth`).
5. In Home Assistant, open **Settings → Devices & services → ⋮ menu →
   Application credentials**, add credentials for Google Photos Local Importer,
   and enter the client ID and client secret.
6. Add the integration from **Devices & services → Add integration**, choose
   the media directory, and complete OAuth.

## Private GitHub updates

After installing a version with the updater, open the integration in **Settings →
Devices & services → Configure → Private GitHub updates**. Enter a fine-grained
GitHub token restricted to this repository with **Contents: read-only**. The
token is stored in the Home Assistant config entry and omitted from diagnostics.

To create the token on GitHub:

1. Open [Fine-grained personal access tokens](https://github.com/settings/personal-access-tokens/new).
2. Give the token a descriptive name, such as **Home Assistant Google Photos updates**.
3. Set **Resource owner** to the account that owns this repository.
4. Under **Repository access**, choose **Only select repositories** and select
   `ha-google-photos-importer`.
5. Under **Repository permissions**, set **Contents** to **Read-only**. No other
   repository permission is needed.
6. Create the token, copy it once, and paste it into the integration's
   **Private GitHub updates** settings in Home Assistant. Save the settings.
   The token is not recoverable from Home Assistant after saving.

Keep the token private. To replace or revoke it, create another token with the
same restricted access, enter it in these settings, and then revoke the old one.

Home Assistant checks GitHub hourly and offers newer tested versions in
**Settings → Updates**. Install from there and restart Home Assistant to load the
new code. Release downloads are verified against the SHA-256 digest published by
GitHub. The update replaces the integration code directory only.

To view or change the library location, use **Configure → History and importer
settings → Photo storage path**. The field starts with the current path
(`/media/photo-frame` for the default installation). Choose a writable path under
a configured Home Assistant media directory. Selecting a different path switches
libraries and leaves existing files and indexes in their original location.
Update any slideshow paths that should follow the new library.

## Importing media

1. On the integration device page, choose the collection with
   `select.google_photos_import_destination`. It appears in **Controls** beside
   the import button.
2. Press `button.google_photos_import`, or run the
   `google_photos_local_importer.start_import` action.
3. Open the link in the persistent notification or in the `picker_uri`
   attribute of `sensor.google_photos_import_status`.
4. Select photos and videos in the official Picker and press **Done**.
5. Follow progress and any errors through the status sensor.

Imports append to the destination collection; they never clear it. Existing
assets are deduplicated and simply gain collection membership when necessary.

The action can return the link directly:

```yaml
action: google_photos_local_importer.start_import
data:
  import_destination: vacanze
response_variable: google_picker
```

The `pickerUri` is temporary and is never written to logs. The integration
proactively deletes the session after the import finishes.

### Relevant Google limits

- A maximum of 2,000 items per session.
- A `baseUrl` remains valid for approximately 60 minutes and may expire sooner
  after access is revoked.
- Photo downloads with `=d` retain EXIF metadata except GPS location.
- Video downloads with `=dv` are high-quality Google transcodes; byte-for-byte
  identity with the original file is not guaranteed.
- The Picker does not let an app pre-filter photos and videos.
- The Picker API does not expose albums as selectable objects. The supported
  workaround is to search for an album title inside the Picker and select the
  individual results. Repeated imports are safe because they are deduplicated.
- There is no completion callback, so the integration must poll according to
  the session configuration.

## On This Week

The default is ±7 days around today's local date and includes only previous
years. For example, on August 24 it searches August 17 through August 31 in
every eligible year.

The query uses an indexed `MMDD` key rather than text comparison or a filesystem
scan. It builds the window against both leap-year and non-leap-year reference
calendars. This correctly handles the December/January boundary and keeps a
February 29 photo close to February 28 and March 1 in non-leap years.

Available modes:

- `same_day`
- `3_days`
- `7_days`
- `14_days`
- `custom_days`
- `same_calendar_week`

`number.photo_frame_history_window_days` controls the half-window used in
`custom_days` mode. In the ±3/7/14 modes, the value is fixed by the mode name.

`same_calendar_week` compares ISO week numbers. An ISO week may start in
December and end in January. The `capture_year < current_year` filter still
refers to the calendar year in which the photo was taken. The current year is
always excluded. A relative date window is recommended for photos and seasons
because its behavior is usually more intuitive.

With automatic expansion enabled, a sparse window grows in seven-day steps up
to the configured maximum. If the result count still falls below the minimum,
the default fallback fills the view with a deterministic daily selection from
the `normale` collection. The fallback can be disabled.

## Local directory layout

With the default settings:

```text
/media/photo-frame/
├── assets/
│   ├── photos/<sha-prefix>/<sha256>.<ext>
│   └── videos/<sha-prefix>/<sha256>.<ext>
├── views/
│   ├── normale/
│   ├── screensaver/
│   ├── natale/
│   ├── vacanze/
│   ├── compleanni/
│   ├── preferite/
│   ├── on-this-week/
│   ├── videos/<collection>/
│   └── unsupported/<collection>/
├── metadata/library.sqlite3
└── .staging/
```

At startup, the integration tests hard links first and relative symbolic links
second. If neither is reliable, setup fails explicitly; it never creates a
silent second copy of the photos.

Capture dates use the following priority:

1. EXIF `DateTimeOriginal`, with `OffsetTimeOriginal` when available.
2. Google's `PickedMediaItem.createTime`, which represents media creation time
   rather than upload time.
3. Download time is never used as the capture date.

## WallPanel collection

The integration also materializes a stable `views/screensaver` folder. The
`select.photo_frame_screensaver_collection` entity chooses which local
collection is copied into that view; only renderable photos are included.
Configure WallPanel once with:

```yaml
image_url: media-source://media_source/local/photo-frame/views/screensaver
```

Changing the select in Home Assistant atomically replaces the view, so the
tablet keeps the same WallPanel configuration while the displayed collection
changes. Videos and unsupported image formats remain available in their
collection-specific views but are excluded from the screensaver view.

## Album Slideshow Camera

Install [`eyalgal/album_slideshow`](https://github.com/eyalgal/album_slideshow)
through HACS and create a **Local Folder or NAS** instance for each desired
view. With the default media directory, use paths such as:

```text
media/local/photo-frame/views/normale
media/local/photo-frame/views/natale
media/local/photo-frame/views/on-this-week
```

The equivalent absolute path is `/media/photo-frame/views/...`. Disable
**Reverse-geocode EXIF GPS coordinates** in each album's options. This avoids
requests to Nominatim and keeps the workflow free from additional cloud
services. Photos downloaded from the Picker with `=d` do not contain GPS EXIF
data in any case.

Album Slideshow creates a “Refresh album” button. Copy the corresponding entity
IDs, separated by commas, into the **Album Slideshow refresh button entity IDs**
option. The integration will press them after refreshing On This Week. It does
not implement a duplicate slideshow engine.

## Controls and actions

The integration device page places the destination selector and the interactive
buttons in **Controls**. `button.google_photos_refresh_on_this_week` is a manual
“refresh now” control. The same local SQLite query and view rebuild already run
automatically every day at 00:05 in the Home Assistant time zone, so no user
automation and no Google Picker session are required.

The main entities are:

- `select.google_photos_import_destination`
- `select.photo_frame_screensaver_collection`
- `select.photo_frame_history_mode`
- `number.photo_frame_history_window_days`
- `number.photo_frame_history_minimum_photos`
- `number.photo_frame_history_max_window_days`
- `switch.photo_frame_history_auto_expand`
- `sensor.google_photos_import_status`
- `sensor.google_photos_last_import`
- `sensor.google_photos_last_import_count`
- `sensor.google_photos_local_photo_count`
- `sensor.google_photos_local_storage_size`
- `sensor.photo_frame_on_this_week_count`
- `sensor.photo_frame_on_this_week_years`
- `sensor.photo_frame_on_this_week_window`
- `button.google_photos_import`
- `button.google_photos_refresh_on_this_week`

Home Assistant may append a suffix if an entity ID already exists. The On This
Week sensor exposes only counts, years, and window bounds; it does not place
thousands of paths in its attributes. The local storage sensor reports decimal
megabytes (MB); the SQLite metadata retains the exact byte total.

Available actions:

- `google_photos_local_importer.start_import`
- `google_photos_local_importer.cancel_import`
- `google_photos_local_importer.create_collection`
- `google_photos_local_importer.delete_collection`
- `google_photos_local_importer.clear_collection`
- `google_photos_local_importer.rebuild_views`
- `google_photos_local_importer.refresh_on_this_week`
- `google_photos_local_importer.delete_all_local_data`

The final action requires `confirm: DELETE`. Removing the integration from Home
Assistant does not automatically delete the library, which prevents accidental
data loss.

## Privacy and security

- Local copies are never uploaded.
- No unofficial Google API or general Library scope is used.
- Tokens are managed by Home Assistant's standard OAuth and Application
  Credentials flow and are never written to logs.
- No telemetry or analytics.
- This integration does not perform reverse geocoding.
- Every path derived from input remains confined to the media root.
- Downloads appear under `assets/` only after verification and an atomic rename.
- Diagnostics omit tokens, Picker URLs, and individual asset paths.

The installation operator remains responsible for encrypting storage and
backups, restricting access to `/media`, protecting `/config/.storage`,
publishing any required disclosures, and periodically reviewing Google's
policies.

Use of information received from Google Photos APIs adheres to the
[Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy),
including the Limited Use requirements, within the technical and compliance
limitations explicitly disclosed in this README and in
[PRIVACY.md](PRIVACY.md).

## Development and testing

```bash
uv sync --extra dev
uv run ruff check custom_components tests
uv run mypy custom_components/google_photos_local_importer
uv run pytest
```

The test suite covers ±3/7/14 windows, year-end wraparound, leap years and
February 29, current-year exclusion, exact-years-ago filtering, automatic
expansion, minimum/maximum/fallback behavior, time zones, deduplication,
pagination, expired sessions, failed downloads, MIME and atomicity checks, and
EXIF metadata.

The complete technical design is in
[docs/technical-design.md](docs/technical-design.md).

## License

MIT — see [LICENSE](LICENSE).
