"""Atomic storage, MIME validation, and zero-copy view tests."""

from __future__ import annotations

import hashlib
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest
from PIL import Image

from custom_components.google_photos_local_importer.const import MediaKind
from custom_components.google_photos_local_importer.database import LibraryDatabase
from custom_components.google_photos_local_importer.metadata import (
    extract_capture_metadata,
)
from custom_components.google_photos_local_importer.models import (
    InvalidMediaError,
    PickedMediaItem,
    StagedAsset,
    StorageError,
)
from custom_components.google_photos_local_importer.storage import (
    MediaStorage,
    resolve_library_path,
    sanitize_filename,
    sanitize_folder_name,
)


def photo_item() -> PickedMediaItem:
    """Return stable Picker metadata for one JPEG."""
    return PickedMediaItem(
        google_id="storage-photo",
        create_time=datetime(2022, 8, 24, 10, tzinfo=UTC),
        kind=MediaKind.PHOTO,
        base_url="https://lh3.googleusercontent.com/test",
        mime_type="image/jpeg",
        filename="../unsafe holiday?.jpg",
        width=32,
        height=24,
        raw={},
    )


@pytest.mark.asyncio
async def test_finalize_and_hardlink_or_symlink_view(fake_hass, tmp_path: Path) -> None:
    """An asset exists once and views reference it without byte copies."""
    storage = MediaStorage(fake_hass, tmp_path / "photo-frame")
    await storage.async_prepare()
    stage = await storage.async_new_stage_path()
    Image.new("RGB", (32, 24), "blue").save(stage, format="JPEG")
    sha, size, mime, extension, renderable = await storage.async_hash_and_validate(
        stage, "image/jpeg", "image/jpeg; charset=binary", MediaKind.PHOTO
    )
    capture = extract_capture_metadata(stage, photo_item(), UTC)
    staged = StagedAsset(
        path=stage,
        sha256=sha,
        byte_size=size,
        mime_type=mime,
        extension=extension,
        kind=MediaKind.PHOTO,
        renderable=renderable,
        capture=capture,
    )
    final_path, created = await storage.async_finalize(
        stage, sha, extension, MediaKind.PHOTO, capture.capture_datetime
    )
    assert created
    assert final_path.exists()
    assert not stage.exists()

    database = LibraryDatabase(fake_hass, storage.database_path)
    await database.async_open()
    try:
        asset, inserted = await database.async_register_asset(
            photo_item(), staged, final_path
        )
        assert inserted
        await storage.async_rebuild_output([asset])
        await storage.async_rebuild_output([asset])
    finally:
        await database.async_close()

    view_files = list((storage.views_dir / "photos").iterdir())
    assert len(view_files) == 1
    assert view_files[0].read_bytes() == final_path.read_bytes()
    if storage.link_mode == "hardlink":
        assert os.path.samefile(view_files[0], final_path)
    else:
        assert view_files[0].is_symlink()


@pytest.mark.asyncio
async def test_mime_spoof_is_rejected_and_stage_can_be_discarded(
    fake_hass, tmp_path: Path
) -> None:
    """A declared JPEG with arbitrary bytes never reaches assets/."""
    storage = MediaStorage(fake_hass, tmp_path / "photo-frame")
    await storage.async_prepare()
    stage = await storage.async_new_stage_path()
    stage.write_bytes(b"definitely not a JPEG")
    with pytest.raises(InvalidMediaError):
        await storage.async_hash_and_validate(
            stage, "image/jpeg", "image/jpeg", MediaKind.PHOTO
        )
    await storage.async_discard(stage)
    assert not stage.exists()


@pytest.mark.asyncio
async def test_image_subtype_spoof_is_rejected(fake_hass, tmp_path: Path) -> None:
    """Valid PNG bytes cannot be smuggled through a JPEG declaration."""
    storage = MediaStorage(fake_hass, tmp_path / "photo-frame")
    await storage.async_prepare()
    stage = await storage.async_new_stage_path()
    Image.new("RGB", (8, 8), "red").save(stage, format="PNG")
    with pytest.raises(InvalidMediaError, match="contradicts declared MIME"):
        await storage.async_hash_and_validate(
            stage, "image/jpeg", "image/png", MediaKind.PHOTO
        )
    await storage.async_discard(stage)


@pytest.mark.asyncio
async def test_existing_content_address_is_verified(fake_hass, tmp_path: Path) -> None:
    """A corrupt pre-existing content-addressed file is never silently reused."""
    storage = MediaStorage(fake_hass, tmp_path / "photo-frame")
    await storage.async_prepare()
    stage = await storage.async_new_stage_path()
    stage.write_bytes(b"correct bytes")
    sha = hashlib.sha256(b"correct bytes").hexdigest()
    destination = storage.assets_dir / "photos" / sha[:2] / f"{sha}.jpg"
    destination.parent.mkdir(parents=True)
    destination.write_bytes(b"corrupt bytes")

    with pytest.raises(StorageError, match="does not match"):
        await storage.async_finalize(
            stage,
            sha,
            ".jpg",
            MediaKind.PHOTO,
            datetime(2020, 1, 1, tzinfo=UTC),
        )
    assert stage.exists()


@pytest.mark.asyncio
async def test_transcoded_video_uses_local_response_mime(
    fake_hass, tmp_path: Path
) -> None:
    """The =dv output records its local container rather than the source one."""
    storage = MediaStorage(fake_hass, tmp_path / "photo-frame")
    await storage.async_prepare()
    stage = await storage.async_new_stage_path()
    stage.write_bytes(b"\x00\x00\x00\x18ftypisom\x00\x00\x00\x00isommp42")
    _, _, mime, extension, renderable = await storage.async_hash_and_validate(
        stage,
        "video/quicktime",
        "video/mp4",
        MediaKind.VIDEO,
    )
    assert mime == "video/mp4"
    assert extension == ".mp4"
    assert not renderable
    await storage.async_discard(stage)


@pytest.mark.asyncio
async def test_prepare_preserves_unknown_files_in_output(
    fake_hass, tmp_path: Path
) -> None:
    """Names resembling temporary workdirs do not authorize deletion."""
    root = tmp_path / "photo-frame"
    storage = MediaStorage(fake_hass, root)
    await storage.async_prepare()
    temporary = storage.views_dir / "photos" / ".tmp-view-photos-abcd1234"
    backup = storage.views_dir / "photos" / ".old-view-photos-deadbeef"
    temporary.mkdir()
    backup.mkdir()
    (temporary / "leftover").write_bytes(b"bytes")
    (backup / "leftover").write_bytes(b"bytes")

    await MediaStorage(fake_hass, root).async_prepare()
    assert (temporary / "leftover").read_bytes() == b"bytes"
    assert (backup / "leftover").read_bytes() == b"bytes"


def test_filename_slug_and_traversal_protection(tmp_path: Path) -> None:
    """User and Google names cannot escape managed paths."""
    assert sanitize_filename("../../Summer 2025?.JPG") == "Summer_2025_.JPG"
    assert sanitize_folder_name("Le mie Vacanze!") == "le-mie-vacanze"
    with pytest.raises(StorageError):
        sanitize_folder_name("../")


@pytest.mark.asyncio
async def test_rebuild_preserves_unmanaged_output(fake_hass, tmp_path: Path) -> None:
    """An unrelated file in the user's photo folder is never replaced."""
    root = tmp_path / "photo-frame"
    photos = root / "photos"
    photos.mkdir(parents=True)
    personal = photos / "personal.jpg"
    personal.write_bytes(b"personal photo")
    storage = MediaStorage(fake_hass, root)
    await storage.async_prepare()

    with pytest.raises(StorageError, match="not managed"):
        await storage.async_rebuild_output([])

    assert personal.read_bytes() == b"personal photo"


@pytest.mark.asyncio
async def test_rebuild_rejects_symlinked_output(fake_hass, tmp_path: Path) -> None:
    """A configured output folder cannot redirect writes elsewhere."""
    root = tmp_path / "photo-frame"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "photos").symlink_to(outside, target_is_directory=True)
    with pytest.raises(StorageError, match="Unsafe output folder"):
        resolve_library_path(str(root), [str(tmp_path)])
    storage = MediaStorage(fake_hass, root)
    await storage.async_prepare()

    with pytest.raises(StorageError, match="symlink"):
        await storage.async_rebuild_output([])

    assert (root / "photos").is_symlink()
