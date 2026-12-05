# Google Photos Local Importer — implementation plan

Start from v0.2.0. Complete the steps in order. The first release improves import safety, setup, and maintenance. Evaluate direct storage separately with a copy of an existing library.

## 1. Protect local files and report completion accurately

- [x] In storage.py, verify ownership of existing photos/ and videos/ before replacing either directory. Recognize existing managed links from the index. Stop with an actionable error if a directory is a symlink or contains an unrecognized entry. Preserve files and verify ownership before any cleanup that would delete them.
- [x] In importer.py, add a finalizing state. Publish output before persisting a successful or partial result. Keep the error visible if publication fails and make retry recover already indexed files without downloading them again.
- [x] Add regression tests for existing managed output, unrelated files, publication failure and successful retry.

## 2. Make subsequent imports easy to follow

- [ ] Use **Import from Google Photos** as the documented entry point. Keep the service available for automation and share session and error handling across entry points.
- [ ] While waiting for selection, show a link to reopen the same Picker and tell the user to press **Done** there. Closing the tab after Done should leave the import running in HA.
- [ ] After selection, expose progress (items processed out of total), indicate that it may take a few minutes, and show **Finalizing** while publishing files. Clear progress on success and summarize newly imported, already present and skipped items. Keep partial results or errors visible with specific recovery instructions for expired sessions, revoked access and storage problems.
- [ ] Verify the standard HA button and notification on desktop and mobile. Document the sensor as a dashboard building block. If shipping a custom card, package it with the integration and verify the same states there.

## 3. Guide the first setup

- [ ] Show the resolved destination, defaulting to /media/photo-frame where available. Share path validation across setup, options and entry loading. Check writability before Google consent. Preserve the path-change duplicate warning and keep videos off by default.
- [ ] Guide users without Application Credentials through enabling the Picker API, creating a Web OAuth client, copying the exact redirect URI and resuming setup. Verify the instructions from a clean HA instance with no credentials. Keep the encrypted-storage confirmation before consent.
- [ ] After authorization, point directly to the first import. Check the README and both EN/IT translations against the actual screens.

## 4. Automate maintenance and verify the release

- [ ] Configure weekly dependency PRs for Python tooling and GitHub Actions. Ensure Python updates include uv.lock. Pin action revisions and require green CI before merging dependency PRs.
- [ ] Keep the locked minimum supported HA environment in CI. Add a scheduled compatibility run against stable HA with a matching test plugin, without changing the baseline lockfile.
- [ ] Run the local checks below. Exercise a real account from setup through first import, repeat selection, and a partial or failed import. Confirm files appear before success and existing media survive the upgrade.

```bash
uv sync --extra dev --locked
uv run ruff check custom_components tests
uv run ruff format --check custom_components tests
uv run mypy custom_components/google_photos_local_importer
uv run pytest
git diff --check
```

- [ ] Pick the next version (proposed v0.3.0), align manifest.json and pyproject.toml, refresh the lockfile if needed, and add docs/releases/v0.3.0.md. Review the outgoing diff and confirm it contains no credentials or local instance details.
- [ ] Commit and push with the repo helper. Watch GitHub Actions through quality, hassfest, HACS and release. Verify the public release contains google_photos_local_importer.zip with the intended manifest version, then check that Home Assistant advertises it through the update entity.

## 5. Evaluate direct storage for a later release

- [ ] Prototype saving directly to photos/ and videos/ with a small index for deduplication and recovery. Decide how missing or renamed files affect deduplication.
- [ ] On a copy of a real library, check that existing links and originals remain usable, retries do not duplicate data, and an interrupted upgrade can be resumed or rolled back. Ship this separately only when those checks pass.
