# Direct-storage prototype

`direct_storage.py` explores writing one selected item straight to `photos/` or
`videos/`. It keeps a small SQLite index beside those folders. The SHA-256
filename makes retries converge on the same path, including a retry after the
file was written but before the index transaction committed. Existing files are
verified before reuse and never overwritten.

This prototype does not connect to Google or Home Assistant. It assumes one
writer and a filesystem that supports hardlinks. If a user moves or renames a
file, the next selection recopies it at its deterministic path. Missing indexed
files are restored on reselection. Those behaviors need to be accepted or
changed before replacing the current storage implementation.

Run only on a copy of a library. A real-library trial should check metadata,
link behavior, disk space, interrupted writes, and rollback before any migration.
