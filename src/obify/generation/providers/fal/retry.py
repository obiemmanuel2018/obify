from __future__ import annotations

import time
from collections.abc import Callable
from typing import TypeVar

from obify.generation.providers.fal.errors import FalClientError


T = TypeVar("T")


TRANSIENT_ERROR_MARKERS = (
    "winerror 10060",
    "timed out",
    "timeout",
    "connection attempt failed",
    "connection aborted",
    "connection reset",
    "connection refused",
    "connection failed",
    "temporarily unavailable",
    "temporary failure",
    "network is unreachable",
    "remote end closed connection",
    "502",
    "503",
    "504",
    "429",
    "rate limit",
    "too many requests",
)


def retry_fal_transient(
    operation: Callable[[], T],
    *,
    attempts: int,
    backoff_sec: float,
    label: str,
) -> T:
    """Retry transient Fal/network failures without masking permanent provider errors."""

    total_attempts = max(1, attempts)
    last_exc: Exception | None = None
    for attempt in range(1, total_attempts + 1):
        try:
            return operation()
        except (FalClientError, OSError) as exc:
            last_exc = exc
            if attempt >= total_attempts or not is_transient_fal_error(exc):
                raise
            delay = max(0.0, backoff_sec) * (2 ** (attempt - 1))
            if delay > 0:
                time.sleep(delay)
    assert last_exc is not None
    raise last_exc


def is_transient_fal_error(exc: BaseException) -> bool:
    text = str(exc).lower()
    return any(marker in text for marker in TRANSIENT_ERROR_MARKERS)

