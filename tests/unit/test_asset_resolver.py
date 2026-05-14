from pathlib import Path
import pytest

from obify.core.asset_resolver import resolve_asset, AssetResolutionError


def test_resolve_existing_relative_path(tmp_path: Path):
    base = tmp_path / "video"
    (base / "assets").mkdir(parents=True)
    (base / "assets" / "vo.mp3").write_bytes(b"x")

    result = resolve_asset("assets/vo.mp3", base=base)
    assert result == (base / "assets" / "vo.mp3").resolve()
    assert result.is_absolute()


def test_resolve_missing_file_raises(tmp_path: Path):
    base = tmp_path / "video"
    base.mkdir()
    with pytest.raises(AssetResolutionError) as ei:
        resolve_asset("assets/missing.mp3", base=base)
    assert "missing.mp3" in str(ei.value)


def test_traversal_outside_base_rejected(tmp_path: Path):
    base = tmp_path / "video"
    base.mkdir()
    (tmp_path / "outside.mp3").write_bytes(b"x")
    with pytest.raises(AssetResolutionError) as ei:
        resolve_asset("../outside.mp3", base=base)
    assert "outside" in str(ei.value).lower()


def test_traversal_within_explicit_allowed_base_is_accepted(tmp_path: Path):
    channel = tmp_path / "channel"
    base = channel / "videos" / "episode"
    brand = channel / "brand"
    brand.mkdir(parents=True)
    base.mkdir(parents=True)
    (brand / "ident-card.png").write_bytes(b"x")

    result = resolve_asset(
        "../../brand/ident-card.png",
        base=base,
        allowed_base=channel,
    )

    assert result == (brand / "ident-card.png").resolve()


def test_traversal_outside_explicit_allowed_base_rejected(tmp_path: Path):
    channel = tmp_path / "channel"
    base = channel / "videos" / "episode"
    outside = tmp_path / "outside.png"
    base.mkdir(parents=True)
    outside.write_bytes(b"x")

    with pytest.raises(AssetResolutionError):
        resolve_asset("../../../outside.png", base=base, allowed_base=channel)


def test_absolute_path_in_manifest_rejected(tmp_path: Path):
    base = tmp_path / "video"
    base.mkdir()
    with pytest.raises(AssetResolutionError) as ei:
        resolve_asset("/etc/passwd", base=base)
    assert "absolute" in str(ei.value).lower()
