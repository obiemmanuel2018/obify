from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from obify.core.channel import channel_dir_for_video


CHANNEL_INPUT_SUBDIRS = (
    "inputs/brand",
    "inputs/references",
    "inputs/existing-assets",
)
CHANNEL_ASSET_SUBDIRS = (
    "assets/brand",
    "assets/references/characters",
    "assets/stills",
    "assets/motion",
    "assets/video",
    "assets/music",
    "assets/sfx",
)
CHANNEL_TEMPLATE_SUBDIRS = (
    "templates/adapters",
    "templates/vendor",
)
VIDEO_INPUT_SUBDIRS = (
    "inputs/references",
    "inputs/brand",
    "inputs/existing-assets",
)
VIDEO_ASSET_SUBDIRS = (
    "assets/references/characters",
    "assets/voiceover",
    "assets/stills",
    "assets/motion",
    "assets/video",
    "assets/music",
    "assets/sfx",
    "assets/captions",
    "assets/thumbnails",
)
VIDEO_CACHE_SUBDIRS = (
    "cache/planning",
    "cache/generation",
    "cache/render",
    "cache/qa",
)
VIDEO_TEMPLATE_SUBDIRS = (
    "templates",
)


@dataclass(frozen=True)
class ProjectLayout:
    root: Path
    created_dirs: tuple[Path, ...]
    created_files: tuple[Path, ...]


@dataclass(frozen=True)
class ProjectConfig:
    video_dir: Path
    channel_dir: Path | None
    channel_config: dict[str, Any]
    video_config: dict[str, Any]
    effective_config: dict[str, Any]


def create_channel_layout(channel_dir: Path) -> ProjectLayout:
    created_dirs: list[Path] = []
    for subdir in (*CHANNEL_INPUT_SUBDIRS, *CHANNEL_ASSET_SUBDIRS, *CHANNEL_TEMPLATE_SUBDIRS, "videos"):
        path = channel_dir / subdir
        path.mkdir(parents=True, exist_ok=True)
        created_dirs.append(path)
    return ProjectLayout(root=channel_dir, created_dirs=tuple(created_dirs), created_files=())


def create_video_layout(video_dir: Path) -> ProjectLayout:
    created_dirs: list[Path] = []
    for subdir in (*VIDEO_INPUT_SUBDIRS, *VIDEO_ASSET_SUBDIRS, *VIDEO_CACHE_SUBDIRS, *VIDEO_TEMPLATE_SUBDIRS, "output"):
        path = video_dir / subdir
        path.mkdir(parents=True, exist_ok=True)
        created_dirs.append(path)
    return ProjectLayout(root=video_dir, created_dirs=tuple(created_dirs), created_files=())


def default_script_template(title: str) -> str:
    return (
        "---\n"
        f"title: {title}\n"
        "---\n"
        "\n"
        "## Scene 01: Opening\n"
        "\n"
        "Voiceover:\n"
        "Write the scene narration here.\n"
        "\n"
        "Visual:\n"
        "Describe the still or motion the audience should see.\n"
        "\n"
        "Music:\n"
        "Describe the mood of the music bed.\n"
        "\n"
        "SFX:\n"
        "Describe any sound effect moments.\n"
    )


def default_story_template(
    title: str,
    *,
    content_mode: str = "documentary",
    format_profile: str = "long_form_narrative",
) -> str:
    return (
        "---\n"
        f"title: {title}\n"
        f"content_mode: {content_mode}\n"
        f"format_profile: {format_profile}\n"
        "---\n"
        "\n"
        "# Episode Brief\n"
        "\n"
        "Short name: episode seed.\n"
        "Write the clean human brief for what this episode is about. Keep research tasks, raw links, "
        "and production preferences in the separate files next to this one.\n"
    )


def default_research_template() -> str:
    return (
        "# Research Brief\n"
        "\n"
        "Short name: research assignment.\n"
        "Write what research should find, verify, compare, or challenge. Topic discovery and "
        "`obify discover select` write the selected topic here.\n"
        "\n"
        "# Research Result\n"
        "\n"
        "Short name: selected topic seed.\n"
        "This section is filled by discovery selection. After `obify research run`, the full source "
        "of truth lives in `cache/research/dossier.json`.\n"
    )


def default_production_template() -> str:
    return (
        "# Production Notes\n"
        "\n"
        "Short name: how to make it.\n"
        "Add tone, pacing, audience, narration, visual, sound, presentation, and avoidance notes for "
        "the development agents.\n"
    )


def default_source_material_template() -> str:
    return (
        "# Source Material\n"
        "\n"
        "Short name: supplied raw material.\n"
        "Paste user-provided links, excerpts, transcripts, documents, claims, notes, or approved "
        "references here. Research and production agents can use this as supplied context.\n"
    )


def default_video_config(title: str, slug: str) -> dict[str, Any]:
    return {
        "title": title,
        "slug": slug,
        "defaults": {},
        "inputs": {
            "inherit_channel_brand": True,
            "inherit_channel_references": True,
            "inherit_channel_existing_assets": True,
        },
    }


def load_project_config(video_dir: Path) -> ProjectConfig:
    video_dir = Path(video_dir).resolve()
    channel_dir = channel_dir_for_video(video_dir)
    channel_config = _read_yaml_mapping(channel_dir / "channel.yaml") if channel_dir else {}
    video_config = _read_yaml_mapping(video_dir / "obify.yaml")
    effective = _deep_merge(channel_config, video_config)
    return ProjectConfig(
        video_dir=video_dir,
        channel_dir=channel_dir,
        channel_config=channel_config,
        video_config=video_config,
        effective_config=effective,
    )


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
        base_value = merged.get(key)
        if isinstance(base_value, dict) and isinstance(override_value, dict):
            merged[key] = _deep_merge(base_value, override_value)
        else:
            merged[key] = override_value
    return merged
