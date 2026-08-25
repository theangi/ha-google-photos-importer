# ai-context Agent Instructions

## End-of-task Commit Flow

When the requested goal is achieved, ask the user whether they want to commit
and push the changes.

If the user says yes, run:

```bash
./scripts/commit-and-push.sh "<emoji> <imperative phrase>"
```

The subject starts with one meaningful emoji followed by an imperative phrase
that naturally completes `This commit will ...`.

