# ai-context Agent Instructions

## Code quality and maintainability

- Treat code quality as a requirement for every change, including small bug
  fixes and pre-1.0 releases.
- Before adding logic, inspect the responsibilities and size of the surrounding
  modules. A large file is a prompt to review its boundaries, not a reason to
  split it mechanically. Separate cohesive responsibilities when doing so makes
  ownership, testing, or future changes clearer.
- For every reported bug, add a regression test that reproduces it and verifies
  the fix. Update agent instructions when a concrete workflow or verification
  rule could prevent the same bug from recurring.
- When refactoring, preserve public integration APIs where practical, update
  affected tests, and run the relevant local quality checks before committing or
  publishing.

## Repository language and code comments

- English is the only language for repository content, including code,
  identifiers, documentation, tests, commit messages, and release notes.
  Non-English text is allowed only in translation resources.
- Do not add comments to code. Keep code self-explanatory through clear names
  and structure.

## Pull requests, commits, and releases

- Every repository change, including documentation-only changes, requires a
  new integration release.
- Run all relevant checks locally and confirm they pass before pushing any
  changes.
- Use a pull request for changes to `main`. Squash every pull request into one
  commit when merging it.
- Every commit that lands on `main`, including release commits, must start with
  one meaningful emoji followed by an imperative phrase that naturally
  completes `This commit will ...`.
- Keep release notes in English and describe the actual user-visible change.
- After CI passes, merge the pull request and verify that the release workflow
  published the tag and integration ZIP.
- Before release, keep `www/gallery-panel.js` `PANEL_VERSION` equal to the
  integration manifest version. The gallery module URL uses the manifest
  version for cache invalidation, so add and run a test that asserts this
  equality whenever either version changes. Test the authenticated HTTP route
  for the panel module and verify it returns the JavaScript source. Resolve its
  disk path from the integration root, since the module is in `www/` beside
  `gallery/`, not inside the gallery package directory.
- Panel version polling may reload only when the version reported by the
  running Home Assistant process is newer than the frontend module. When the
  frontend module is newer than the loaded backend, Home Assistant needs a
  restart; reloading the browser repeats the same mismatch and can loop
  indefinitely. Add regression tests for both mismatch directions.
- Import progress counts completed media items, not bytes within the item being
  downloaded. Keep the progress bar visibly animated while a download is active
  even when its item percentage has not advanced, and poll the gallery during
  both downloading and finalizing so completed items appear before the batch
  finishes. Add regression tests for the zero-progress state and live gallery
  refresh during downloading.

## Branch commit flow

Create branch commits with the repository helper:

```bash
./scripts/commit-and-push.sh "<emoji> <imperative phrase>"
```

The subject follows the same emoji and imperative-phrase convention used for
commits on `main`.
