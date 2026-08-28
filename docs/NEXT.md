# Next

There are no pending items from the first live-installation review.

## Resolved decisions

- Imports append to the chosen collection and never overwrite it. The
  collection view is rebuilt atomically from all current memberships.
- The destination collection selector is shown in the Home Assistant device
  **Controls** section beside the import button.
- The official Google Photos Picker API cannot return an album as one selected
  object. The supported workaround is to search for the album title in the
  Picker and select the individual results.
- Local storage size is displayed in decimal megabytes (MB).
- On This Week always excludes the current calendar year; the former switch and
  option have been removed.
- On This Week refreshes automatically every day at 00:05 in the Home Assistant
  time zone. The manual button is only a “refresh now” control and does not use
  Google or create a Picker session.
