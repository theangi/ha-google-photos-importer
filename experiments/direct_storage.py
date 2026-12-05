"""Isolated prototype for direct media storage. Not loaded by Home Assistant."""

from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
import tempfile
from pathlib import Path


def sha256_file(path: Path) -> str:
    """Hash a media file without loading a whole video into memory."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class DirectStorage:
    """Store a selected file once in the visible output and index its identity."""

    def __init__(self, root: Path) -> None:
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(root / ".direct-storage-prototype.sqlite3")
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS assets (
                sha256 TEXT PRIMARY KEY,
                relative_path TEXT NOT NULL UNIQUE
            );
            CREATE TABLE IF NOT EXISTS selections (
                google_id TEXT PRIMARY KEY,
                sha256 TEXT NOT NULL REFERENCES assets(sha256)
            );
            """
        )

    def import_file(self, google_id: str, source: Path, kind: str) -> Path:
        """Copy a selected item and recover a copy left by an interrupted insert."""
        if kind not in {"photos", "videos"}:
            raise ValueError("kind must be photos or videos")
        digest = sha256_file(source)
        found = self.connection.execute(
            "SELECT relative_path FROM assets WHERE sha256 = ?", (digest,)
        ).fetchone()
        relative = (
            Path(found[0]) if found else Path(kind) / f"{digest}{source.suffix.lower()}"
        )
        target = self.root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            if sha256_file(target) != digest:
                raise ValueError(f"Existing file differs: {target}")
        else:
            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stage:
                staged_path = Path(stage.name)
            try:
                shutil.copyfile(source, staged_path)
                if sha256_file(staged_path) != digest:
                    raise ValueError("Source changed during copy")
                try:
                    os.link(staged_path, target)
                except FileExistsError as error:
                    if sha256_file(target) != digest:
                        raise ValueError(f"Existing file differs: {target}") from error
            finally:
                staged_path.unlink(missing_ok=True)
        with self.connection:
            self.connection.execute(
                "INSERT OR IGNORE INTO assets VALUES (?, ?)", (digest, str(relative))
            )
            self.connection.execute(
                "INSERT OR REPLACE INTO selections VALUES (?, ?)", (google_id, digest)
            )
        return target

    def close(self) -> None:
        self.connection.close()
