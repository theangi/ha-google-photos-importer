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

Run only on a copy of a library. On 2026-12-05, an isolated trial copied the
existing media within the same HA media volume, imported one photo and one
video, repeated both selections, removed and restored an output, and reopened
the index. SHA-256 contents and file modification times matched the copied
sources. The original media hashes and hardlinks remained intact, and the trial
directory was removed. The trial did not perform a migration. Migration,
interrupted writes, disk-space limits, and rollback still need design and tests
before this can replace the current implementation.
