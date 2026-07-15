from __future__ import annotations

from pathlib import Path


MAX_MANAGED_DOCUMENT_BYTES = 5_000_000
MAX_PERFORMANCE_SNAPSHOTS = 10_000
MAX_EXPERIMENTS = 2_000


class IntelligenceResourceLimitError(ValueError):
    """Raised before an intelligence artifact can consume unreasonable resources."""


def read_bounded_text(
    path: Path,
    *,
    max_bytes: int = MAX_MANAGED_DOCUMENT_BYTES,
    encoding: str = "utf-8-sig",
) -> str:
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise IntelligenceResourceLimitError(
            f"Could not inspect managed document {path}: {type(exc).__name__}."
        ) from exc
    if size > max_bytes:
        raise IntelligenceResourceLimitError(
            f"Managed document {path} is {size} bytes; limit is {max_bytes}."
        )
    try:
        return path.read_text(encoding=encoding)
    except (OSError, UnicodeError) as exc:
        raise IntelligenceResourceLimitError(
            f"Could not read managed document {path}: {type(exc).__name__}."
        ) from exc


def read_bounded_bytes(
    path: Path,
    *,
    max_bytes: int = MAX_MANAGED_DOCUMENT_BYTES,
) -> bytes:
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise IntelligenceResourceLimitError(
            f"Could not inspect managed document {path}: {type(exc).__name__}."
        ) from exc
    if size > max_bytes:
        raise IntelligenceResourceLimitError(
            f"Managed document {path} is {size} bytes; limit is {max_bytes}."
        )
    try:
        return path.read_bytes()
    except OSError as exc:
        raise IntelligenceResourceLimitError(
            f"Could not read managed document {path}: {type(exc).__name__}."
        ) from exc


def enforce_count_limit(count: int, *, limit: int, label: str) -> None:
    if count > limit:
        raise IntelligenceResourceLimitError(f"{label} count {count} exceeds limit {limit}.")
