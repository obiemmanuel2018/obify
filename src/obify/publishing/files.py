from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

from obify.publishing.models import PublishPlanResult


def load_publish_plan(video_dir: Path) -> PublishPlanResult:
    publish_dir = video_dir / "publish"
    package_json_path = publish_dir / "youtube-package.json"
    package_markdown_path = publish_dir / "youtube-package.md"
    thumbnail_prompt_path = publish_dir / "thumbnail-prompt.md"
    if not package_json_path.exists():
        raise FileNotFoundError(
            f"publish plan not found: {package_json_path}; run `obify publish plan` first"
        )
    return PublishPlanResult(
        video_dir=video_dir,
        package_json_path=package_json_path,
        package_markdown_path=package_markdown_path,
        thumbnail_prompt_path=thumbnail_prompt_path,
        package=read_json_mapping(package_json_path),
    )


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def read_yaml_mapping(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return raw if isinstance(raw, dict) else {}


def read_json_mapping(path: Path) -> dict[str, Any]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: top-level JSON must be an object")
    return raw


def relative_to_video(path: Path, video_dir: Path) -> str:
    try:
        return path.relative_to(video_dir).as_posix()
    except ValueError:
        return path.as_posix()
