"""Validated library locations and safe user-visible folder names."""

from __future__ import annotations

import os
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Final

from ..models import StorageError

_SAFE_COMPONENT: Final = re.compile(r"[^a-zA-Z0-9._-]+")


def resolve_library_path(value: str, media_dirs: Iterable[str]) -> Path:
    """Resolve a writable library path below a Home Assistant media directory."""
    path = Path(value.strip())
    if not path.is_absolute():
        raise StorageError("The library path must be absolute")
    try:
        root = path.resolve()
        allowed_roots = [Path(base).resolve() for base in media_dirs]
        if root in allowed_roots or not any(
            root.is_relative_to(base) for base in allowed_roots
        ):
            raise StorageError("The library path must be inside a media directory")
        parent = next((path for path in (root, *root.parents) if path.exists()), root)
        if not parent.is_dir() or not os.access(parent, os.W_OK | os.X_OK):
            raise StorageError("The library path is not writable")
        for output in (root / "photos", root / "videos"):
            if output.is_symlink() or (output.exists() and not output.is_dir()):
                raise StorageError(f"Unsafe output folder: {output}")
    except (OSError, RuntimeError, ValueError) as err:
        raise StorageError("The library path could not be resolved") from err
    return root


def sanitize_filename(filename: str) -> str:
    """Return a safe display filename component."""
    basename = Path(filename.replace("\\", "/")).name.strip(" .")
    basename = _SAFE_COMPONENT.sub("_", basename)
    return basename[:120] or "media"


def sanitize_folder_name(value: str) -> str:
    """Return a safe folder name for initial configuration."""
    name = _SAFE_COMPONENT.sub("-", value.strip().lower()).strip("-._")
    if not name or name in {".", ".."}:
        raise StorageError("Folder name does not produce a safe path")
    return name[:64]
