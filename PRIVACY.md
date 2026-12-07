# Privacy notice

Last updated: December 7, 2026.

Google Photos Local Importer runs on the user's Home Assistant instance. The
instance operator controls the integration, destination, credentials, and
retention. The project does not operate a remote service.

## Data accessed and stored

- OAuth credentials and access/refresh tokens used by Home Assistant's
  Application Credentials and OAuth systems.
- Photos and videos explicitly selected in a Google Photos Picker session.
- Picker metadata needed to validate, deduplicate, name, and locally index the
  selected files.
- Content-addressed media copies, a SQLite index, and temporary downloads in
  the configured Home Assistant media directory.

Photos are enabled by default; videos can be enabled in the integration
options. With the default path, visible outputs are in
`/media/photo-frame/photos/` and `/media/photo-frame/videos/`. Internal files
are kept in `/media/photo-frame/.google_photos_local_importer/`.

The integration uses the Picker read-only scope and does not query the general
Google Photos library. It does not collect telemetry or use the selected media
for advertising, analytics, or model training. Public GitHub release checks
request release metadata and archives; the integration sends no Google data to
GitHub.

## Use and sharing

Selected files and metadata are used only to create the requested local copy
and prevent repeated downloads. The integration does not upload those copies
or share them with third parties. Google receives OAuth, Picker, polling, and
media download requests required for the user-selected import. The integration
does not make the OAuth request until the user continues through the
Home Assistant setup flow.

Use of information received from Google Photos APIs is subject to Google's
[Photos API User Data and Developer Policy](https://developers.google.com/photos/support/api-policy),
including the Limited Use requirements.

## Retention and deletion

The local media and index remain until the Home Assistant operator deletes
them. The gallery can delete an individual imported photo from Home Assistant
storage after confirmation; this does not delete the original in Google Photos.
To erase the full importer library, call the
`google_photos_local_importer.delete_all_local_data` action with `confirm: DELETE`.
Removing the integration alone does not erase the configured folder. The
configured folder defaults to `/media/photo-frame/` on Home Assistant OS with
its standard `local` media directory. Google access can also be revoked from
the Google Account's third-party connections page.

Changing the configured path leaves existing files at the old location. The
integration warns that re-importing those items may create duplicate files;
the operator should review and clean up the old folder manually if needed.

## Security and policy requirements

This integration does not encrypt selected media or OAuth tokens itself. Google
requires user data and OAuth tokens to be encrypted at rest, with keys managed
appropriately. Use the integration only when encrypted persistent storage
covers both the Home Assistant configuration, including
`.storage/core.config_entries`, and the configured media path. Protect keys
with a TPM, HSM, or equivalent key-management system. Encrypt backups that
contain these data as well.

The setup flow requires the operator to confirm this condition immediately
before Google OAuth. The integration cannot inspect or enforce host encryption,
so this confirmation is not technical verification. The operator must ensure
the deployment meets Google requirements. The use of information received from
Google Photos APIs will adhere to the Google User Data Policy, including the
Limited Use requirements.

Publishing this repository does not mean Google has verified any OAuth
application. Each installer configures their own Google Cloud project and OAuth
client; the project maintainer does not provide shared OAuth credentials.
Verification and security-assessment requirements depend on the audience,
requested scopes, and use case. Google provides exceptions for some personal
and testing uses. External projects in Testing mode are restricted to listed
test users and can issue refresh tokens that expire after seven days. Before
offering a production OAuth app to other users, check Google's current
[publishing and verification guidance](https://developers.google.com/identity/protocols/oauth2/production-readiness/overview)
and the [Photos API policy](https://developers.google.com/photos/support/api-policy).

Restrict access to Home Assistant and its media storage. Do not attach OAuth
tokens, Picker session URLs, selected media, or personal diagnostics to public
issues.
