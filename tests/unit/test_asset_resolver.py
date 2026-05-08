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


def test_absolute_path_in_manifest_rejected(tmp_path: Path):
    base = tmp_path / "video"
    base.mkdir()
    with pytest.raises(AssetResolutionError) as ei:
        resolve_asset("/etc/passwd", base=base)
    assert "absolute" in str(ei.value).lower()
