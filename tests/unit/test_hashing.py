from pathlib import Path
from obify.core.hashing import file_sha256, compute_input_hash


def test_file_sha256_stable(tmp_path: Path):
    f = tmp_path / "x.bin"
    f.write_bytes(b"hello")
    h1 = file_sha256(f)
    h2 = file_sha256(f)
    assert h1 == h2
    assert h1.startswith("sha256:")
    assert len(h1) == len("sha256:") + 64


def test_file_sha256_changes_with_content(tmp_path: Path):
    f = tmp_path / "x.bin"
    f.write_bytes(b"hello")
    h1 = file_sha256(f)
    f.write_bytes(b"world")
    h2 = file_sha256(f)
    assert h1 != h2


def test_input_hash_stable_under_dict_order():
    manifest_text = "a: 1\nb: 2\n"
    asset_hashes = {"x.mp3": "sha256:aaa", "y.png": "sha256:bbb"}
    h1 = compute_input_hash(manifest_text, asset_hashes)
    asset_hashes_reordered = {"y.png": "sha256:bbb", "x.mp3": "sha256:aaa"}
    h2 = compute_input_hash(manifest_text, asset_hashes_reordered)
    assert h1 == h2


def test_input_hash_changes_when_asset_changes():
    manifest_text = "a: 1\n"
    h1 = compute_input_hash(manifest_text, {"x.mp3": "sha256:aaa"})
    h2 = compute_input_hash(manifest_text, {"x.mp3": "sha256:bbb"})
    assert h1 != h2
