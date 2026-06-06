from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from obify.core.channel import channel_dir_for_video
from obify.planning.development.models import StoryDevelopmentRequest
from obify.planning.development.pipeline.context import DevelopmentChainContext
from obify.publishing.files import read_json_mapping, read_text, read_yaml_mapping
from obify.publishing.settings import (
    public_figure_settings,
    publishing_youtube_settings,
    resolved_thumbnail_brief,
)


def episode_context(video_dir: Path) -> dict[str, Any]:
    story = read_text(video_dir / "story.md")
    script = read_text(video_dir / "script.md")
    manifest = read_yaml_mapping(video_dir / "manifest.yaml")
    video_config = read_yaml_mapping(video_dir / "obify.yaml")
    channel_dir = channel_dir_for_video(video_dir)
    channel_config = read_yaml_mapping(channel_dir / "channel.yaml") if channel_dir else {}
    timeline_path = video_dir / "cache" / "timeline" / "timeline.json"
    dossier_path = video_dir / "cache" / "research" / "dossier.json"
    return {
        "story": story,
        "script": script,
        "manifest": manifest,
        "video_config": video_config,
        "channel_config": channel_config,
        "timeline": read_json_mapping(timeline_path) if timeline_path.exists() else {},
        "research_dossier": read_json_mapping(dossier_path) if dossier_path.exists() else {},
    }


def publisher_agent_context(
    video_dir: Path,
    context: dict[str, Any],
    *,
    brief: str | None,
) -> DevelopmentChainContext:
    title = episode_title(video_dir, context)
    publishing = publishing_youtube_settings(context)
    resolved_brief = resolved_thumbnail_brief(publishing, brief)
    request = StoryDevelopmentRequest(
        path=video_dir / "story.md",
        frontmatter=frontmatter(context.get("story") or ""),
        title=title,
        body=context.get("story") or "",
        channel_name=channel_name(context),
        metadata={
            "episode_slug": video_dir.name,
            "publish_brief": resolved_brief,
            "publishing_settings": publishing,
            "public_figures": public_figure_settings(publishing),
            "script": context.get("script") or "",
            "manifest": context.get("manifest") or {},
            "timeline": context.get("timeline") or {},
            "research_dossier": context.get("research_dossier") or {},
            "video_config": context.get("video_config") or {},
            "channel_config": context.get("channel_config") or {},
            "chapter_candidates": chapters(context),
            "source_candidates": source_candidates(context, publishing),
        },
        research_dossier=context.get("research_dossier") or None,
    )
    return DevelopmentChainContext(request=request)


def chapters(context: dict[str, Any]) -> list[dict[str, str]]:
    timeline = context.get("timeline")
    if isinstance(timeline, dict):
        markers = timeline.get("markers")
        if isinstance(markers, list):
            timeline_chapters = []
            for marker in markers:
                if not isinstance(marker, dict):
                    continue
                kind = marker.get("kind")
                if kind not in {None, "scene", "intro", "outro"}:
                    continue
                start = marker.get("start_sec")
                label = marker.get("label") or marker.get("id")
                if isinstance(start, int | float) and isinstance(label, str) and label.strip():
                    timeline_chapters.append(
                        {"time": format_timestamp(float(start)), "title": label.strip()}
                    )
            if timeline_chapters:
                return timeline_chapters
    manifest = context.get("manifest")
    if not isinstance(manifest, dict):
        return []
    scenes = manifest.get("scenes")
    if not isinstance(scenes, list):
        return []
    manifest_chapters = []
    current_sec = 0.0
    for index, scene in enumerate(scenes, start=1):
        if not isinstance(scene, dict):
            continue
        label = str(scene.get("title") or scene.get("id") or f"Scene {index}")
        manifest_chapters.append({"time": format_timestamp(current_sec), "title": label})
        duration = scene.get("duration_sec")
        if isinstance(duration, int | float):
            current_sec += float(duration)
    return manifest_chapters


def source_candidates(context: dict[str, Any], publishing: dict[str, Any]) -> list[dict[str, str]]:
    description = publishing.get("description")
    if isinstance(description, dict) and description.get("include_sources") is False:
        return []
    max_sources = 5
    if isinstance(description, dict):
        try:
            max_sources = max(0, int(description.get("max_sources") or 5))
        except (TypeError, ValueError):
            max_sources = 5
    dossier = context.get("research_dossier")
    if not isinstance(dossier, dict):
        return []
    raw_sources = dossier.get("sources")
    if not isinstance(raw_sources, list):
        return []
    candidates = []
    for source in raw_sources:
        if not isinstance(source, dict):
            continue
        label = source.get("title") or source.get("label") or source.get("id")
        url = source.get("url")
        if isinstance(label, str) and label.strip() and isinstance(url, str) and url.strip():
            candidates.append({"label": label.strip(), "url": url.strip()})
    return candidates[:max_sources]


def episode_title(video_dir: Path, context: dict[str, Any]) -> str:
    for source in (context.get("manifest"), context.get("video_config")):
        if (
            isinstance(source, dict)
            and isinstance(source.get("title"), str)
            and source["title"].strip()
        ):
            return source["title"].strip()
    metadata = frontmatter(context.get("story") or "")
    if isinstance(metadata.get("title"), str) and metadata["title"].strip():
        return metadata["title"].strip()
    return video_dir.name.replace("-", " ").title()


def channel_name(context: dict[str, Any]) -> str:
    channel_config = context.get("channel_config")
    if isinstance(channel_config, dict) and isinstance(channel_config.get("name"), str):
        return channel_config["name"]
    return "Obify"


def frontmatter(markdown: str) -> dict[str, Any]:
    lines = markdown.splitlines()
    if not lines or lines[0] != "---":
        return {}
    try:
        end = lines.index("---", 1)
    except ValueError:
        return {}
    raw = yaml.safe_load("\n".join(lines[1:end])) or {}
    return raw if isinstance(raw, dict) else {}


def format_timestamp(seconds: float) -> str:
    total = max(0, int(seconds))
    minutes, sec = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{sec:02d}"
    return f"{minutes}:{sec:02d}"
