from __future__ import annotations

from pathlib import Path

from obify.generation.providers.fal.client import FalClient
from obify.generation.providers.fal.errors import FalClientError


def upload_cache_key(path: Path) -> str:
    try:
        stat = path.stat()
    except OSError:
        return path.as_posix()
    return f"{path.as_posix()}:{stat.st_mtime_ns}:{stat.st_size}"


def cached_upload(
    *,
    client: FalClient,
    cache: dict[str, str],
    path: Path,
    label: str,
) -> str:
    cache_key = upload_cache_key(path)
    cached = cache.get(cache_key)
    if cached:
        return cached
    try:
        uploaded = client.upload_file(path)
    except FalClientError as exc:
        raise FalClientError(f"could not upload Fal {label} {path}: {exc}") from exc
    cache[cache_key] = uploaded
    return uploaded
