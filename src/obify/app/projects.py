"""V2 project configuration loading for application entrypoints."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from obify.agents.base import MODEL_BACKED_AGENT_ROLES
from obify.storage import ChannelRef


@dataclass(frozen=True)
class ProjectConfig:
    video_dir: Path
    channel_dir: Path | None
    channel_config: dict[str, Any]
    video_config: dict[str, Any]
    effective_config: dict[str, Any]
    migration_warnings: tuple[str, ...] = ()


def load_project_config(video_dir: Path) -> ProjectConfig:
    video_dir = Path(video_dir).resolve()
    channel_dir = _channel_dir_for_video(video_dir)
    channel_config = _read_yaml_mapping(channel_dir / "channel.yaml") if channel_dir else {}
    video_config = _read_yaml_mapping(video_dir / "obify.yaml")
    effective_config = _deep_merge(channel_config, video_config)
    return ProjectConfig(
        video_dir=video_dir,
        channel_dir=channel_dir,
        channel_config=channel_config,
        video_config=video_config,
        effective_config=_normalized_effective_config(effective_config),
        migration_warnings=_migration_warnings(
            channel_config,
            video_config,
            channel_path=channel_dir / "channel.yaml" if channel_dir else None,
            video_path=video_dir / "obify.yaml",
        ),
    )


def agent_prompt_override(config: dict[str, Any], role: str) -> str | None:
    """Return one role override from a channel or episode configuration mapping."""

    v2 = config.get("v2") if isinstance(config.get("v2"), dict) else {}
    agents = v2.get("agents") if isinstance(v2.get("agents"), dict) else config.get("agents")
    overrides = agents.get("prompt_overrides") if isinstance(agents, dict) else None
    value = overrides.get(role) if isinstance(overrides, dict) else None
    return value.strip() if isinstance(value, str) and value.strip() else None


def _channel_dir_for_video(video_dir: Path) -> Path | None:
    channel = ChannelRef.from_episode_root(video_dir)
    return channel.root if channel is not None else None


def _read_yaml_mapping(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: top-level must be a mapping")
    _validate_prompt_overrides(raw, path=path)
    return raw


def _validate_prompt_overrides(config: dict[str, Any], *, path: Path) -> None:
    roots = (("agents", config), ("v2.agents", config.get("v2")))
    for prefix, root in roots:
        if not isinstance(root, dict):
            continue
        agents = root.get("agents")
        if not isinstance(agents, dict):
            continue
        _validate_agent_compliance(agents, path=path, prefix=prefix)
        if "prompt_overrides" not in agents:
            continue
        overrides = agents["prompt_overrides"]
        field = f"{prefix}.prompt_overrides"
        if not isinstance(overrides, dict):
            raise ValueError(f"{path}: {field} must be a mapping")
        for role, value in overrides.items():
            if role not in MODEL_BACKED_AGENT_ROLES:
                raise ValueError(f"{path}: {field}.{role} is not a model-backed agent prompt")
            if value is not None and not isinstance(value, str):
                raise ValueError(f"{path}: {field}.{role} must be a string or null")


def _validate_agent_compliance(
    agents: dict[str, Any], *, path: Path, prefix: str
) -> None:
    if "compliance" not in agents:
        return
    compliance = agents["compliance"]
    field = f"{prefix}.compliance"
    if not isinstance(compliance, dict):
        raise ValueError(f"{path}: {field} must be a mapping")
    unknown = sorted(set(compliance) - {"mode"})
    if unknown:
        raise ValueError(
            f"{path}: {field} contains unknown field(s): {', '.join(unknown)}"
        )
    mode = compliance.get("mode", "deterministic")
    if mode not in {"off", "deterministic", "hybrid"}:
        raise ValueError(
            f"{path}: {field}.mode must be off, deterministic, or hybrid"
        )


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


_OBSOLETE_CONFIG_PATHS = (
    ("format",),
    ("v2", "format"),
    ("visual_identity", "channel_rules", "recurring_characters"),
    ("v2", "visual_identity", "channel_rules", "recurring_characters"),
)


def _normalized_effective_config(config: dict[str, Any]) -> dict[str, Any]:
    """Return runtime configuration without obsolete production-treatment controls."""

    normalized = deepcopy(config)
    for path in _OBSOLETE_CONFIG_PATHS:
        _remove_nested_key(normalized, path)
    return normalized


def _migration_warnings(
    channel_config: dict[str, Any],
    video_config: dict[str, Any],
    *,
    channel_path: Path | None,
    video_path: Path,
) -> tuple[str, ...]:
    warnings: list[str] = []
    for source, path in ((channel_config, channel_path), (video_config, video_path)):
        if path is None:
            continue
        for key_path in _OBSOLETE_CONFIG_PATHS:
            if _has_nested_key(source, key_path):
                dotted = ".".join(key_path)
                warnings.append(f"{path}: {dotted} is obsolete and ignored; remove it from YAML")
    return tuple(dict.fromkeys(warnings))


def _has_nested_key(config: dict[str, Any], path: tuple[str, ...]) -> bool:
    current: object = config
    for key in path[:-1]:
        if not isinstance(current, dict) or key not in current:
            return False
        current = current[key]
    return isinstance(current, dict) and path[-1] in current


def _remove_nested_key(config: dict[str, Any], path: tuple[str, ...]) -> None:
    current: object = config
    for key in path[:-1]:
        if not isinstance(current, dict):
            return
        current = current.get(key)
    if isinstance(current, dict):
        current.pop(path[-1], None)
