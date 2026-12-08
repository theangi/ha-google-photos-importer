"""Read-only gallery path and file filtering tests."""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from custom_components.google_photos_local_importer.gallery.library import (
    _list_photos,
    _media_url,
    _validate_photo_relative_path,
)
from custom_components.google_photos_local_importer.gallery.setup import (
    _gallery_module_url,
)


def test_list_photos_only_returns_images_from_managed_folder(tmp_path: Path) -> None:
    photos = tmp_path / "photo-frame" / "photos"
    photos.mkdir(parents=True)
    (photos / "2026-02.jpg").write_bytes(b"new")
    (photos / "2025-01.png").write_bytes(b"old")
    (photos / "clip.mp4").write_bytes(b"video")
    outside = tmp_path / "private.jpg"
    outside.write_bytes(b"outside")
    (photos / "outside.jpg").symlink_to(outside)
    (photos / "managed.jpg").symlink_to(
        tmp_path / "photo-frame" / ".index" / "asset.jpg"
    )
    managed = tmp_path / "photo-frame" / ".index" / "asset.jpg"
    managed.parent.mkdir()
    managed.write_bytes(b"managed")

    items, total = _list_photos(tmp_path / "photo-frame")

    assert total == 3
    assert {item.name for item in items} == {
        "managed.jpg",
        "2026-02.jpg",
        "2025-01.png",
    }


def test_list_photos_sorts_generated_capture_names_newest_first(tmp_path: Path) -> None:
    root = tmp_path / "library"
    photos = root / "photos"
    photos.mkdir(parents=True)
    older = photos / "20240201T120000_00000001.jpg"
    newer = photos / "20250301T120000_00000002.jpg"
    misleading_name = photos / "20240101T120000_00000003.jpg"
    for path in (older, newer, misleading_name):
        path.write_bytes(b"not decoded because the filename contains capture time")

    items, _ = _list_photos(root)

    assert [item.name for item in items] == [
        newer.name,
        older.name,
        misleading_name.name,
    ]


def test_list_photos_sorts_legacy_names_by_exif_then_file_time(tmp_path: Path) -> None:
    from PIL import Image

    root = tmp_path / "library"
    photos = root / "photos"
    photos.mkdir(parents=True)

    def make_photo(name: str, captured: str, modified: float) -> Path:
        path = photos / name
        exif = Image.Exif()
        exif[36867] = captured
        Image.new("RGB", (2, 2)).save(path, exif=exif)
        os.utime(path, (modified, modified))
        return path

    older = make_photo("holiday-older.jpg", "2024:06:01 10:00:00", 1_800_000_000)
    newer = make_photo("holiday-newer.jpg", "2025:06:01 10:00:00", 1_700_000_000)
    fallback = photos / "legacy-without-exif.jpg"
    Image.new("RGB", (2, 2)).save(fallback)
    os.utime(fallback, (1_720_000_000, 1_720_000_000))

    items, _ = _list_photos(root)

    assert [item.name for item in items] == [newer.name, fallback.name, older.name]


def test_list_photos_ignores_missing_or_symlinked_output_folder(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "photo.jpg").write_bytes(b"outside")
    root = tmp_path / "library"
    root.mkdir()
    (root / "photos").symlink_to(outside, target_is_directory=True)

    assert _list_photos(root) == ([], 0)


def test_list_photos_recurses_and_deduplicates_hardlinks(tmp_path: Path) -> None:
    root = tmp_path / "library"
    assets = root / "assets"
    views = root / "views"
    photos = root / "photos"
    assets.mkdir(parents=True)
    views.mkdir()
    photos.mkdir()
    original = assets / "legacy.jpg"
    original.write_bytes(b"legacy")
    (views / "friendly-name.jpg").hardlink_to(original)
    (photos / "new-photo.webp").write_bytes(b"new")
    internal = root / ".google_photos_local_importer" / "assets"
    internal.mkdir(parents=True)
    (internal / "internal.jpg").write_bytes(b"internal")

    items, total = _list_photos(root)

    assert total == 2
    assert {item.name for item in items} == {"friendly-name.jpg", "new-photo.webp"}


def test_media_url_stays_inside_configured_media_directory(tmp_path: Path) -> None:
    media = tmp_path / "media"
    root = media / "photo-frame"
    photos = root / "photos"
    photos.mkdir(parents=True)
    image = photos / "a photo.jpg"
    image.write_bytes(b"image")
    hass = SimpleNamespace(config=SimpleNamespace(media_dirs={"local": str(media)}))

    assert (
        _media_url(hass, root, image) == "/media/local/photo-frame/photos/a%20photo.jpg"
    )


def test_media_url_rejects_symlink_escaping_library(tmp_path: Path) -> None:
    media = tmp_path / "media"
    root = media / "photo-frame"
    photos = root / "photos"
    photos.mkdir(parents=True)
    outside = tmp_path / "secret.jpg"
    outside.write_bytes(b"secret")
    image = photos / "photo.jpg"
    image.symlink_to(outside)
    hass = SimpleNamespace(config=SimpleNamespace(media_dirs={"local": str(media)}))

    with pytest.raises(ValueError, match="escaped"):
        _media_url(hass, root, image)


def test_gallery_module_url_uses_manifest_version() -> None:
    import json

    from custom_components.google_photos_local_importer.const import (
        DOMAIN,
        GALLERY_STATIC_PATH,
    )

    manifest = (
        Path(__file__).parents[1] / "custom_components" / DOMAIN / "manifest.json"
    )
    version = json.loads(manifest.read_text())["version"]
    panel_source = manifest.with_name("www").joinpath("gallery-panel.js").read_text()
    gallery_setup = manifest.parent / "gallery" / "setup.py"
    setup_source = gallery_setup.read_text()

    assert _gallery_module_url(version) == (
        f"{GALLERY_STATIC_PATH}/{DOMAIN}-panel.js?v={version}"
    )
    assert f'const PANEL_VERSION = "{version}";' in panel_source
    assert 'Path(__file__).parents[1] / "www" / "gallery-panel.js"' in setup_source


@pytest.mark.parametrize(
    "value",
    [
        "../secret.jpg",
        "/photos/a.jpg",
        "photos/.x.jpg",
        ".legacy/a.jpg",
        "photos/../a.jpg",
        "photos/sub/.hidden/a.jpg",
    ],
)
def test_validate_photo_relative_path_rejects_unsafe_targets(value: str) -> None:
    with pytest.raises(ValueError, match="Invalid photo path"):
        _validate_photo_relative_path(value)


def test_validate_photo_relative_path_accepts_managed_photo() -> None:
    assert _validate_photo_relative_path("photos/example.jpg").as_posix() == (
        "photos/example.jpg"
    )


def test_validate_photo_relative_path_accepts_nested_visible_image() -> None:
    assert _validate_photo_relative_path("views/2026/example.jpg").as_posix() == (
        "views/2026/example.jpg"
    )
