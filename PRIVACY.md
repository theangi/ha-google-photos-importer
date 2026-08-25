# Privacy notice

Last updated: August 25, 2026.

Google Photos Local Importer is a custom integration that runs entirely on the
user's Home Assistant instance. The instance operator controls the data and
storage; this project does not operate a remote service.

## Data accessed and stored

- OAuth credentials and tokens managed by Home Assistant's Application
  Credentials subsystem.
- Only photos and videos explicitly selected by the user in a Google Photos
  Picker session.
- Metadata for selected media, including the Google identifier, filename, MIME
  type, capture date, dimensions, and SHA-256 digest.
- Local media copies and a SQLite index in the configured media directory.

The integration never queries the general Google Photos library. It does not
collect data for telemetry, analytics, advertising, or model training.

## Use and sharing

Data is used exclusively to create the local library, collections, and photo
views requested by the user. The integration does not upload local copies or
transfer them to third parties. Google receives only the OAuth, Picker, and
download requests required during an explicit import.

External integrations configured separately in Home Assistant, including Album
Slideshow, have their own policies and settings. To preserve a workflow without
additional cloud services, disable EXIF reverse geocoding in Album Slideshow.

Use of information received from Google Photos APIs adheres to the
[Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy),
including the Limited Use requirements.

## Retention, revocation, and deletion

Data remains in local storage until the instance operator deletes it. Removing
the config entry does not automatically delete the library, which prevents
accidental data loss.

To delete indexed data and managed copies, run the
`google_photos_local_importer.delete_all_local_data` action with
`confirm: DELETE`. Alternatively, after stopping Home Assistant, the operator
can delete the configured root directory, which defaults to
`/media/photo-frame/`. Google access can also be revoked from the connections
page of the user's Google Account.

## Security and compliance limitation

Traffic to Google uses HTTPS and the read-only Picker scope. Downloads,
filenames, and paths are validated before assets are atomically published to
the asset store.

The current version stores media, the database, and Home Assistant's standard
token storage without its own application-level encryption. The operator must
use volume encryption and encrypted backups. Without this protection, the
installation does not satisfy Google's at-rest encryption requirement and must
not be distributed as a compliant integration.

Privacy or security concerns can be reported through the repository's issue
tracker. Do not attach tokens, Picker URIs, photos, or other personal data.
