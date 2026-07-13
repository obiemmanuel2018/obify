from __future__ import annotations

import json
import time
from pathlib import Path

from obify.generation.providers.fal.client import FalClient
from obify.generation.providers.fal.errors import FalClientError


_DEFAULT_UPLOAD_ATTEMPTS = 3
_DEFAULT_UPLOAD_RETRY_DELAY_SEC = 1.0
_RETRYABLE_UPLOAD_MARKERS = (
    "403",
    "429",
    "500",
    "502",
    "503",
    "504",
    "connection",
    "rate",
    "temporarily",
    "timeout",
    "timed out",
    "token",
    "too many requests",
)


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
    cache_path: Path | None = None,
    attempts: int = _DEFAULT_UPLOAD_ATTEMPTS,
    retry_delay_sec: float = _DEFAULT_UPLOAD_RETRY_DELAY_SEC,
) -> str:
    cache_key = upload_cache_key(path)
    cached = cache.get(cache_key)
    if cached:
        return cached
    total_attempts = max(1, attempts)
    last_error: FalClientError | None = None
    for attempt in range(1, total_attempts + 1):
        try:
            uploaded = client.upload_file(path)
        except FalClientError as exc:
            last_error = exc
            if attempt >= total_attempts or not _retryable_upload_error(exc):
                raise FalClientError(f"could not upload Fal {label} {path}: {exc}") from exc
            time.sleep(max(0.0, retry_delay_sec) * attempt)
            continue
        cache[cache_key] = uploaded
        if cache_path is not None:
            save_upload_cache(cache_path, cache)
        return uploaded
    assert last_error is not None
    raise FalClientError(f"could not upload Fal {label} {path}: {last_error}") from last_error


def _retryable_upload_error(error: FalClientError) -> bool:
    message = str(error).lower()
    if "source does not exist" in message:
        return False
    return any(marker in message for marker in _RETRYABLE_UPLOAD_MARKERS)


def load_upload_cache(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    entries = raw.get("entries", raw)
    if not isinstance(entries, dict):
        return {}
    return {
        str(key): str(value)
        for key, value in entries.items()
        if isinstance(key, str)
        and isinstance(value, str)
        and value.startswith(("http://", "https://"))
    }


def save_upload_cache(path: Path, cache: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "provider": "fal",
                "kind": "upload_cache",
                "entries": dict(sorted(cache.items())),
            },
            indent=2,
            sort_keys=True,
        ),
        encoding="utf-8",
    )
