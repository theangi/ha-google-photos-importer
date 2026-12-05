# Technical overview

1. Home Assistant creates a Google OAuth session with the Picker-only scope.
2. The user starts an import and selects individual media in the official
   Google Photos Picker.
3. The integration polls the Picker session, lists selected items and applies
   the configured media-type filter before downloading.
4. Downloads are staged below the configured folder, checked against MIME and
   file signatures, hashed, and atomically moved to a content-addressed store.
5. A single local index prevents duplicate downloads. Hard links or relative
   symbolic links expose the files under `photos/` and `videos/`.
6. Import status is kept only to resume an interrupted Picker workflow and
   report its current progress. There are no collection, timeline, or daily
   history features.

Internal files live in `.google_photos_local_importer/` under the configured
folder. The index is not a user-facing media history and can be removed with
the whole configured directory.

## Security and release constraints

- Downloads use HTTPS, validate redirect hosts and never forward the OAuth
  bearer token to a redirected media host.
- Paths and archive members are checked against traversal.
- Release archives are size-limited, path-checked and verified against
  GitHub's published SHA-256 digest before installation.
- The current Home Assistant OAuth storage and local media are not encrypted by
  this integration. Google requires at-rest encryption and appropriate key
  management, so public Google OAuth verification is blocked until that gap is
  resolved.
