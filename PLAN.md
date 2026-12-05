# v0.3.0: checklist to test and release

This file is the handoff for finishing v0.3.0. Follow the steps in order. A checked box means it was verified; an unchecked box is still required. Record the date and result beside each manual test. Do not mark the release complete solely because CI passes.

## Current state (2026-12-05)

- [x] Import safety, finalization recovery, setup validation, status summary, documentation, translations, and regression tests are implemented on `feature/importer-ux-v0.3.0`.
- [x] `manifest.json` and `pyproject.toml` both say `0.3.0`; release notes are in `docs/releases/v0.3.0.md`.
- [x] Local Ruff, mypy, and pytest checks passed (43 tests). The PR's `quality`, `hassfest`, and `hacs` checks passed. `main` requires those checks.
- [x] Weekly Dependabot PRs for uv and GitHub Actions, pinned actions, and a scheduled Home Assistant compatibility job are configured.
- [ ] PR [#1](https://github.com/theangi/ha-google-photos-importer/pull/1) is still a draft. It has not been merged, and there is no verified `v0.3.0` release or HA update notification yet.

## 1. Prepare the real Home Assistant test

1. [ ] Make a current backup of Home Assistant configuration and the configured media folder. Check that the backup can be read. The existing library must remain available throughout the upgrade.
2. [ ] Confirm encrypted persistent storage covers both HA configuration (including OAuth tokens) and the configured media path, and that backups containing them are encrypted. The integration does not provide encryption at rest itself; see `README.md`.
3. [ ] The user authorizes installation of the test version on the live instance and a **Home Assistant Core restart**. This explicit approval is required by the local HA runbook. Do not infer it from approval to edit the repository.
4. [ ] Install the branch's integration files as the test version and restart Core. Verify that HA loads the integration without errors and reports version `0.3.0`. Preserve the prior version for rollback.

## 2. Exercise the user journey

The Google Picker selection requires the user to act in their own Google account. The agent can inspect HA state and files before and after each action. Avoid storing Google credentials or personal media in this repository.

1. [ ] **Setup:** On a clean HA test instance without saved Application Credentials, verify that the form shows the resolved destination, validates a writable path before Google consent, explains the Photos Picker API and exact OAuth redirect URI, and keeps videos disabled by default. If a clean instance is unavailable, record this as unverified rather than claiming the test passed.
2. [ ] **First import:** Press the standard **Import from Google Photos** button, open the HA notification link, select a small photo set, and press **Done** in Picker. Verify that closing the Picker tab after Done leaves the import running in HA.
3. [ ] **Progress:** Check `waiting_for_selection`, processed/total progress, the message asking the user to wait a few minutes, and `finalizing`. On completion, confirm the destination files exist **before** the status reports success. Record imported, already present, skipped, and failed counts.
4. [ ] **Repeat import:** Select one of the same photos again. Confirm it is counted as already present and that the visible files are not duplicated.
5. [ ] **Recovery:** In an isolated test instance, simulate an interrupted finalization or a controlled publication failure, then retry. Confirm indexed files are reused and unrelated files in `photos/` or `videos/` are preserved. Record any error text and recovery instructions shown to the user. Do not inject a failure into the live library.
6. [ ] **Screens:** Check the standard HA button, notification, and status sensor on desktop and mobile. Verify the English and Italian text against the actual screens. The sensor can be added to a dashboard using built-in HA entity cards.
7. [ ] **Upgrade safety:** Compare a sample of the pre-upgrade library with the post-upgrade library. Confirm existing media is still readable and retired history/weekly entities have disappeared from the registry. Record any remaining untested path or media format.

## 3. Finish the pull request and release

1. [ ] Run the local checks again after the final code or documentation edit:

   ```bash
   uv sync --extra dev --locked
   uv run ruff check custom_components tests
   uv run ruff format --check custom_components tests
   uv run mypy custom_components/google_photos_local_importer
   uv run pytest
   git diff --check
   ```

2. [ ] Review the outgoing diff and release archive for credentials, hostnames, local paths, private files, and personal media. Confirm `experiments/` is not packaged into the integration ZIP.
3. [ ] Commit and push any remaining changes with `./scripts/commit-and-push.sh "<emoji> <imperative phrase>"`. Update PR #1 with the real-test results and mark it ready for review.
4. [ ] Confirm the PR's `quality`, `hassfest`, and `hacs` checks are green. Merge PR #1 into `main`.
5. [ ] Watch the `main` workflow's `release` job. It creates tag `v0.3.0` and `google_photos_local_importer.zip` from the tested commit. Open the public release and inspect the ZIP's `manifest.json` version and contents.
6. [ ] Check the Home Assistant update entity or HACS for the new version. If no update appears, inspect repository metadata, HACS refresh timing, and HA logs before claiming the release is available to HA. Install the update only after HA offers the expected `0.3.0` version and verify the installed version afterward.

## 4. Direct storage: separate later release

The current release retains the indexed storage design. `experiments/direct_storage.py` is an isolated prototype; it is not loaded by HA or included in the release ZIP. Continue this experiment in a separate later change.

1. [x] Test the prototype with synthetic media, including retry, an interrupted index write, a missing indexed file, and a renamed output. Hash media in chunks so video import does not require holding the file in memory. The renamed file remains in place and the selected item is recopied to its deterministic path.
2. [x] Test on a **copy** of the existing media within the HA media volume. On 2026-12-05, the trial copied 364 photo/video files, then checked one photo and one video, repeated selections, missing-file restoration, index reopen, hashes, modification times, and the original hardlinks. The temporary copy was removed and the originals remained readable.
3. [ ] Confirm the media volume and backups satisfy the encrypted-storage requirement. Design and test disk-space limits, interrupted writes, a migration from the current index, and rollback. The copy trial did not cover migration.
4. [ ] Decide whether moving or renaming an imported file should trigger a new copy. Document the chosen behavior and write migration/recovery tests before replacing the current storage implementation.
5. [ ] Release direct storage separately only after those checks pass. It is not a gate for `v0.3.0`.
