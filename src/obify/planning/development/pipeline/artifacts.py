from __future__ import annotations

import json
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any


def default_artifact_dir(story_path: Path) -> Path:
    return story_path.parent / "cache" / "development"


def write_stage_artifact(cache_dir: Path, filename: str, payload: Any) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    target = cache_dir / filename
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(_to_jsonable(payload), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def read_stage_artifact(cache_dir: Path, filename: str) -> dict[str, Any]:
    return json.loads((cache_dir / filename).read_text(encoding="utf-8"))


def _to_jsonable(value: Any) -> Any:
    if is_dataclass(value):
        return _to_jsonable(asdict(value))
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, tuple):
        return [_to_jsonable(item) for item in value]
    if isinstance(value, list):
        return [_to_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _to_jsonable(item) for key, item in value.items()}
    return value
