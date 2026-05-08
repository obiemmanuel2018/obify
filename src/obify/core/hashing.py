import hashlib
import json
from pathlib import Path


def file_sha256(path: Path, *, chunk_size: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return f"sha256:{h.hexdigest()}"


def compute_input_hash(manifest_text: str, asset_hashes: dict[str, str]) -> str:
    """Order-stable hash of (manifest content + sorted asset hashes)."""
    sorted_assets = dict(sorted(asset_hashes.items()))
    payload = json.dumps(
        {"manifest": manifest_text, "assets": sorted_assets},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return f"sha256:{hashlib.sha256(payload).hexdigest()}"
