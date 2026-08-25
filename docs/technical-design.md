# Technical design

## System boundary

The component implements a curated, user-initiated export. Google is involved
at runtime only during OAuth, Picker session creation and polling, item listing,
and immediate download. After an import finishes, there are no synchronization
jobs, library queries, or album polling.

```text
HA action/button
    → PickingSession + pickerUri
    → user selection in Google Photos
    → sessions.get with server polling configuration
    → paginated mediaItems.list
    → authenticated =d / =dv downloads
    → staged validation + SHA-256 + metadata
    → content-addressed assets + SQLite transaction
    → zero-copy collection/history views
```

## Components

- `api.py`: official Picker protocol, bearer authentication, pagination,
  bounded retries, and host validation for `baseUrl` values.
- `importer.py`: durable state machine, concurrent downloads, per-item error
  isolation, and restart recovery.
- `storage.py`: staging, magic-byte MIME validation, content addressing, and
  hard-link or symbolic-link materialization.
- `metadata.py`: `DateTimeOriginal` → Google `createTime`, normalized in the
  Home Assistant time zone.
- `database.py`: SQLite WAL, schema and migrations, transactions, and indexed
  queries.
- `history.py`: seasonal matching, year filters, window expansion, and fallback.
- `runtime.py`: config-entry lifecycle, 00:05 refresh, collections, and entity
  cache.

Every potentially blocking SQLite, Pillow, or filesystem operation runs outside
Home Assistant's event loop. The database uses a single connection serialized
by an asyncio lock and write-ahead logging.

## Import state machine

```text
creating_session
    → waiting_for_selection
    → listing
    → downloading
    → completed | partial

waiting/listing/downloading
    → expired | cancelled | error
```

The `imports` row is written before the task starts. A normal unload interrupts
the task without deleting the server-side session or changing its state to
`cancelled`. During the next setup, the row is loaded, fresh `baseUrl` values
are requested, and already registered items are deduplicated. An explicit
cancellation deletes the Picker session instead.

## SQLite schema

```text
assets 1 ─── n google_media_items
assets n ─── n collections  (asset_collections)
imports 1 ─── n import_items
view_generations
```

`assets.sha256`, `assets.local_path`, and `google_media_item_id` are unique.
The main indexes cover capture year, day of year,
`(month_day_key, capture_year)`, ISO week, media kind and renderability, and
collection membership.

## Seasonal matching

The normal query uses `month_day_key = month * 100 + day`. For a date and a
half-window of N days, at most 121 keys (±60) are generated as the union of the
same window in the reference years 2000 and 2001. This provides three
properties:

1. Natural wraparound across December and January.
2. No dependency on the photo's actual year.
3. February 29 remains close to both February 28 and March 1 in non-leap-year
   calendars.

SQLite then performs an indexed lookup and applies `capture_year`, year filters,
`media_kind = photo`, and `renderable = 1`. Complexity depends on the number of
results, not the total number of files on disk.

ISO mode uses `iso_week` and documents its year-boundary semantics separately.
Automatic expansion repeats the query in seven-day steps until either the
minimum count or the maximum window is reached. The fallback excludes already
selected historical assets and orders the `normale` collection by the SHA-256
of `current date:asset_id`, producing a stable selection for the entire day.

## Storage and database consistency

A new asset passes through these stages:

1. Authenticated streaming to `.staging/<uuid>.part`.
2. SHA-256, size, and declared, response, and signature MIME validation.
3. EXIF extraction with Google metadata fallback.
4. Atomic rename to `assets/<kind>/<prefix>/<sha>.<ext>`.
5. A database transaction for the asset, Google ID, and membership.
6. Rebuilding the affected view.

If the SHA-256 digest already exists, the new Google ID points to the existing
asset. A SHA-256 fingerprint is mandatory for every completed download and
replaces the weaker filename-and-size fallback. If an error occurs before the
transaction, the new file is removed; leftover `.part` files are cleaned during
setup. Views are built in a temporary directory and swapped with a rename. Hard
links are preferred, relative symbolic links are the fallback, and physical
copies are never created. Temporary or backup directories left by an
interrupted swap use reserved prefixes and are removed during the next setup.

## Formats

All photo and video MIME types supported by the internal maps are stored. For
`=dv` videos, the local MIME type and extension follow the transcoded response
validated by its signature, which may differ from the source file's MIME type.
The direct slideshow view contains only BMP, GIF, JPEG, PNG, and WebP, which are
the formats supported by Album Slideshow's local provider. HEIC/HEIF, TIFF, and
AVIF remain in `assets/` and appear under
`views/unsupported/<collection>`. Videos are separated under
`views/videos/<collection>` and do not participate in On This Week.

## Failure model

- 401/403: starts Home Assistant reauthentication; tokens never appear in logs.
- 404/410 session response: state becomes `expired`.
- Google-defined polling timeout: state becomes `expired` and the link is
  removed.
- Isolated item, download, MIME, or EXIF error: state becomes `partial`, with an
  `import_items.failed` record.
- Crash or restart: import resumes idempotently while `expireTime` remains
  valid.
- View failure: the asset and database remain recoverable through
  `rebuild_views`.

## Packaging

The repository root contains `hacs.json`. The component contains a versioned
manifest, config flow, Application Credentials support, `services.yaml`,
strings, and translations. CI runs unit tests, Ruff, mypy, hassfest, and HACS
validation. Packaging alone does not authorize HACS publication: the policy
requirements still apply, and the repository must be publicly accessible.
