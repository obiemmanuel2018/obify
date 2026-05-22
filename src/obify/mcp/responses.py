from __future__ import annotations

from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any


def ok(**payload: Any) -> dict[str, Any]:
    return {"ok": True, **to_jsonable(payload)}


def error(exc: Exception, *, code: str | None = None) -> dict[str, Any]:
    return {
        "ok": False,
        "error": {
            "code": code or exc.__class__.__name__,
            "message": str(exc),
        },
    }


def to_jsonable(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value)
    if is_dataclass(value):
        return to_jsonable(asdict(value))
    if isinstance(value, dict):
        return {str(key): to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [to_jsonable(item) for item in value]
    if hasattr(value, "model_dump"):
        return to_jsonable(value.model_dump(mode="json", exclude_none=True))
    return value


def issue_dict(issue: Any) -> dict[str, Any]:
    return to_jsonable(issue)
