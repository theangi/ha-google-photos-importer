# v0.9.0: pre-1.0 test release

Goal: publish an intentionally unstable `0.9.0` so it can be tried in the live Home Assistant instance. The user will install and exercise it, then report problems. Keep `1.0.0` for after the gallery and importer have had real-world testing.

## Scope for v0.9.0

- [x] Add a Google Photos sidebar page with a responsive photo grid, paged loading, full-size preview, and an Import button.
- [x] Read only images from the configured `photos/` output folder. Do not offer delete, move, or other file changes.
- [x] Use Home Assistant authenticated media URLs, and exclude symlinks that resolve outside the configured library.
- [x] Keep the existing indexed storage design; the separate direct-storage experiment is not part of this release.
- [x] Align `manifest.json` and `pyproject.toml` to `0.9.0`; document the release as pre-1.0 and make the frontend asset URL versioned.

## Local release gates

1. [ ] Run `uv sync --extra dev --locked`.
2. [ ] Run Ruff, formatting, mypy, and the full pytest suite.
3. [ ] Check the gallery JavaScript parses, run hassfest and HACS checks, and inspect the ZIP to confirm it contains the panel and no experiments or local data.
4. [ ] Review the final diff for credentials, machine paths, or private instance data.
5. [ ] Commit and push, open a PR, wait for required CI, merge it, and verify GitHub published `v0.9.0` with `google_photos_local_importer.zip`.
6. [ ] Confirm the installed `0.3.0` Home Assistant instance offers `0.9.0` through the integration update entity. Leave installation to the user so they can perform the test when ready.

## User test after installing v0.9.0

1. [ ] Open **Google Photos** in the sidebar. Confirm the configured folder is shown as a grid on desktop and phone.
2. [ ] Open a photo preview, close it, and move between photos. Confirm navigation works with touch and keyboard.
3. [ ] Load more than 48 photos if available. Confirm paging does not repeat or skip items.
4. [ ] Use **Import photos**, complete a small Picker selection, and confirm the new image appears after refresh.
5. [ ] Reimport an existing selection and confirm no duplicate tile appears.
6. [ ] Report rendering issues, load failures, unexpected access errors, and any difference between the configured path and displayed photos.

## 1.0.0 stability review

Before 1.0.0, fix reported issues and verify setup from a clean HA install, repeat import, expired/revoked Picker sessions, interrupted finalization, desktop/mobile gallery behavior, larger libraries, and an upgrade from 0.9.0. Keep the 0.9 series installable while those checks are underway.
