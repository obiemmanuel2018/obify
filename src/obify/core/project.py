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
    "assets/music",
    "assets/sfx",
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
    for subdir in (*CHANNEL_INPUT_SUBDIRS, *CHANNEL_ASSET_SUBDIRS, "videos"):
        path = channel_dir / subdir
        path.mkdir(parents=True, exist_ok=True)
        created_dirs.append(path)
    return ProjectLayout(root=channel_dir, created_dirs=tuple(created_dirs), created_files=())


def create_video_layout(video_dir: Path) -> ProjectLayout:
    created_dirs: list[Path] = []
    for subdir in (*VIDEO_INPUT_SUBDIRS, *VIDEO_ASSET_SUBDIRS, *VIDEO_CACHE_SUBDIRS, "output"):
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


def default_story_template(title: str) -> str:
    return (
        "---\n"
        f"title: {title}\n"
        "---\n"
        "\n"
        "Write the story here in natural prose. Focus on the audience, the emotional arc, "
        "the key moments, and the ending Obify should develop into production-ready scenes.\n"
    )


def default_channel_story_template(
    *,
    channel_name: str,
    content_mode: str = "documentary",
    format_profile: str = "long_form_narrative",
) -> str:
    return (
        "---\n"
        "title: Episode Title\n"
        f"content_mode: {content_mode}\n"
        f"format_profile: {format_profile}\n"
        "---\n"
        "\n"
        "# Episode Assignment\n"
        "\n"
        f"This episode belongs to {channel_name}. Use the channel beat in `channel.yaml` as the permanent "
        "assignment. For discovery-led channels, find the strongest current episode angle. For source-led "
        "channels, turn the supplied material into the strongest episode.\n"
        "\n"
        "# Episode Brief\n"
        "\n"
        "Describe the episode-specific idea, source material, or approved discovery result. Keep this short "
        "until research or source material adds more detail.\n"
        "\n"
        "# Core Question\n"
        "\n"
        "What must the viewer understand by the end of this episode?\n"
        "\n"
        "# Profile Intent\n"
        "\n"
        "Explain how this episode should behave for its profile: report, explain, review, teach, document, "
        "or tell a story. Keep the intent specific to the audience.\n"
        "\n"
        "# Source Material\n"
        "\n"
        "Add raw notes, links, claims, excerpts, rough thoughts, documents, references, product details, "
        "match notes, lesson material, or approved discovery findings here.\n"
        "\n"
        "# Research Direction\n"
        "\n"
        "Use this section when research is needed.\n"
        "\n"
        "## What To Investigate\n"
        "\n"
        "- the strongest current or source-backed angle\n"
        "- facts that confirm, update, challenge, or contextualize the angle\n"
        "- open questions, conflicts, and uncertainty\n"
        "\n"
        "## Source Priorities\n"
        "\n"
        "- primary sources and official documents\n"
        "- reputable reporting or expert context with clear attribution\n"
        "- source material supplied by the channel or episode\n"
        "\n"
        "## Evidence Needed\n"
        "\n"
        "- what happened or what the source establishes\n"
        "- who or what confirms it\n"
        "- dates, numbers, examples, or comparisons\n"
        "- what remains uncertain\n"
        "\n"
        "# Editorial Shape\n"
        "\n"
        "1. Hook the viewer with the clearest promise.\n"
        "2. Establish the confirmed facts or source foundation.\n"
        "3. Explain the context that makes it matter.\n"
        "4. Show the impact, stakes, tradeoff, or emotional turn.\n"
        "5. Include uncertainty, counterpoint, or limits where needed.\n"
        "6. End with the takeaway, next thing to watch, verdict, or resolution.\n"
        "\n"
        "# Narration Direction\n"
        "\n"
        "- speak clearly and naturally\n"
        "- keep claims grounded\n"
        "- avoid hype and unsupported certainty\n"
        "- explain consequences in plain language\n"
        "\n"
        "# Visual Direction\n"
        "\n"
        "Describe what Obify should show. Prioritize visuals that carry the episode: people, places, objects, "
        "documents, products, environments, actions, evidence, process, atmosphere, or grounded b-roll.\n"
        "\n"
        "## Avoid Visually\n"
        "\n"
        "- baked-in headlines, captions, labels, source boxes, or fake UI\n"
        "- unrelated symbolic images\n"
        "- copyrighted-looking recreations\n"
        "- dark overlays that hide the visual\n"
        "- fake charts, logos, or readable documents unless supplied and approved\n"
        "\n"
        "# Avoid\n"
        "\n"
        "- unsupported claims\n"
        "- generic filler\n"
        "- repeating channel-level instructions unless this episode needs an exception\n"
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
