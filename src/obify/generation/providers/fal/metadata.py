from __future__ import annotations

from typing import Any


_SENSITIVE_KEYS = {"api_key", "authorization", "key", "token", "credentials"}


def safe_response_metadata(response: object) -> object:
    if not isinstance(response, dict):
        return {"type": type(response).__name__}
    return _sanitize(response)


def _sanitize(value: Any) -> Any:
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for key, item in value.items():
            if str(key).lower() in _SENSITIVE_KEYS:
                continue
            sanitized[str(key)] = _sanitize(item)
        return sanitized
    if isinstance(value, list):
        return [_sanitize(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_sanitize(item) for item in value)
    return value
