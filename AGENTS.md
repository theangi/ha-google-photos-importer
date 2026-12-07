# ai-context Agent Instructions

## Code quality and maintainability

- Treat code quality as a requirement for every change, including small bug
  fixes and pre-1.0 releases.
- Before adding logic, inspect the responsibilities and size of the surrounding
  modules. A large file is a prompt to review its boundaries, not a reason to
  split it mechanically. Separate cohesive responsibilities when doing so makes
  ownership, testing, or future changes clearer.
- When refactoring, preserve public integration APIs where practical, update
  affected tests, and run the relevant local quality checks before asking to
  commit or publish.

## End-of-task Commit Flow

When the requested goal is achieved, ask the user whether they want to commit
and push the changes.

If the user says yes, run:

```bash
./scripts/commit-and-push.sh "<emoji> <imperative phrase>"
```

The subject starts with one meaningful emoji followed by an imperative phrase
that naturally completes `This commit will ...`.

