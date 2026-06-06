from __future__ import annotations

from typing import Any


def publishing_youtube_settings(context: dict[str, Any]) -> dict[str, Any]:
    channel = nested_mapping(context.get("channel_config"), "publishing", "youtube")
    video = nested_mapping(context.get("video_config"), "publishing", "youtube")
    merged = deep_merge(channel, video)
    thumbnail = merged.setdefault("thumbnail", {})
    if isinstance(thumbnail, dict):
        thumbnail.setdefault("default_count", 1)
        thumbnail.setdefault("default_brief", "")
        figures = thumbnail.setdefault("public_figures", {})
        if isinstance(figures, dict):
            figures.setdefault("enabled", False)
            figures.setdefault("require_episode_relevance", True)
            figures.setdefault(
                "policy",
                (
                    "Use public figures only when they are central to the episode; "
                    "avoid misleading scenes."
                ),
            )
    description = merged.setdefault("description", {})
    if isinstance(description, dict):
        description.setdefault("include_sources", True)
        description.setdefault("max_sources", 5)
    return merged


def resolved_thumbnail_brief(publishing: dict[str, Any], cli_brief: str | None) -> str:
    if cli_brief and cli_brief.strip():
        return cli_brief.strip()
    thumbnail = publishing.get("thumbnail")
    if isinstance(thumbnail, dict):
        default_brief = thumbnail.get("default_brief")
        if isinstance(default_brief, str) and default_brief.strip():
            return default_brief.strip()
    return ""


def public_figure_settings(publishing: dict[str, Any]) -> dict[str, Any]:
    thumbnail = publishing.get("thumbnail")
    if not isinstance(thumbnail, dict):
        return {"enabled": False, "require_episode_relevance": True, "policy": ""}
    figures = thumbnail.get("public_figures")
    if not isinstance(figures, dict):
        return {"enabled": False, "require_episode_relevance": True, "policy": ""}
    return {
        "enabled": bool(figures.get("enabled")),
        "require_episode_relevance": figures.get("require_episode_relevance") is not False,
        "policy": str(figures.get("policy") or ""),
    }


def nested_mapping(value: Any, *keys: str) -> dict[str, Any]:
    current = value
    for key in keys:
        if not isinstance(current, dict):
            return {}
        current = current.get(key)
    return dict(current) if isinstance(current, dict) else {}


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        existing = merged.get(key)
        if isinstance(existing, dict) and isinstance(value, dict):
            merged[key] = deep_merge(existing, value)
        else:
            merged[key] = value
    return merged
