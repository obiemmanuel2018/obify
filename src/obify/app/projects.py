"""V2 project configuration loading for application entrypoints."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class ProjectConfig:
    video_dir: Path
    channel_dir: Path | None
    channel_config: dict[str, Any]
    video_config: dict[str, Any]
    effective_config: dict[str, Any]


def load_project_config(video_dir: Path) -> ProjectConfig:
    video_dir = Path(video_dir).resolve()
    channel_dir = _channel_dir_for_video(video_dir)
    channel_config = _read_yaml_mapping(channel_dir / "channel.yaml") if channel_dir else {}
    video_config = _read_yaml_mapping(video_dir / "obify.yaml")
    return ProjectConfig(
        video_dir=video_dir,
        channel_dir=channel_dir,
        channel_config=channel_config,
        video_config=video_config,
        effective_config=_deep_merge(channel_config, video_config),
    )


def _channel_dir_for_video(video_dir: Path) -> Path | None:
    return video_dir.parent.parent if video_dir.parent.name == "videos" else None


def _read_yaml_mapping(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: top-level must be a mapping")
    return raw


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, override_value in override.items():
        if override_value is None:
            continue
        base_value = merged.get(key)
        merged[key] = (
            _deep_merge(base_value, override_value)
            if isinstance(base_value, dict) and isinstance(override_value, dict)
            else override_value
        )
    return merged
