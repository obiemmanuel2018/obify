from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from obify.core.project import (
    create_channel_layout,
    create_video_layout,
    default_production_template,
    default_research_template,
    default_source_material_template,
    default_story_template,
    default_video_config,
)
from obify.core.settings import Settings
from obify.editorial.profiles import (
    default_profile_registry,
)


class AuthoringError(ValueError):
    pass


@dataclass(frozen=True)
class ChannelSummary:
    slug: str
    path: Path
    name: str | None
    video_count: int


@dataclass(frozen=True)
class EpisodeSummary:
    slug: str
    path: Path
    title: str | None
    story_exists: bool
    script_exists: bool
    manifest_exists: bool


@dataclass(frozen=True)
class ChannelCreateResult:
    channel_dir: Path
    channel_config_path: Path
    command_guide_path: Path
    created_dirs: tuple[Path, ...]


@dataclass(frozen=True)
class EpisodeCreateResult:
    video_dir: Path
    story_path: Path
    config_path: Path
    created_dirs: tuple[Path, ...]
    wrote_story: bool


@dataclass(frozen=True)
class StoryWriteResult:
    video_dir: Path
    story_path: Path
    wrote: bool
    existed: bool


@dataclass(frozen=True)
class RenameResult:
    old_path: Path
    new_path: Path
    config_path: Path | None
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class MetadataUpdateResult:
    path: Path
    config_path: Path
    updated: dict[str, Any]


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.strip().lower())
    slug = re.sub(r"-+", "-", slug).strip("-")
    if not slug:
        raise AuthoringError("slug cannot be empty")
    return slug


def title_from_slug(slug: str) -> str:
    return " ".join(
        part.capitalize() for part in slug.replace("_", "-").split("-") if part
    )


def ensure_slug(value: str, *, label: str) -> str:
    slug = slugify(value)
    if slug != value:
        raise AuthoringError(
            f"{label} must be lowercase hyphen-case; suggested slug: {slug}"
        )
    return slug


def resolve_channel_path(raw: str | Path, settings: Settings) -> Path:
    path = Path(raw)
    if path.exists():
        return path
    return settings.content_root / "channels" / slugify(str(raw))


def list_channels(settings: Settings) -> list[ChannelSummary]:
    channels_dir = settings.content_root / "channels"
    if not channels_dir.exists():
        return []
    channels: list[ChannelSummary] = []
    for channel_dir in sorted(path for path in channels_dir.iterdir() if path.is_dir()):
        config = _read_yaml_mapping(channel_dir / "channel.yaml")
        videos_dir = channel_dir / "videos"
        video_count = (
            len([p for p in videos_dir.iterdir() if p.is_dir()])
            if videos_dir.exists()
            else 0
        )
        channels.append(
            ChannelSummary(
                slug=channel_dir.name,
                path=channel_dir,
                name=config.get("name")
                if isinstance(config.get("name"), str)
                else None,
                video_count=video_count,
            )
        )
    return channels


def inspect_channel(channel: str | Path, settings: Settings) -> dict[str, Any]:
    channel_dir = resolve_channel_path(channel, settings)
    if not channel_dir.exists():
        raise FileNotFoundError(f"channel not found: {channel_dir}")
    config = _read_yaml_mapping(channel_dir / "channel.yaml")
    return {
        "slug": channel_dir.name,
        "path": channel_dir,
        "exists": True,
        "config_path": channel_dir / "channel.yaml",
        "name": config.get("name"),
        "videos_dir": channel_dir / "videos",
        "episode_count": len(list_episodes(channel_dir, settings)),
    }


def create_channel(
    channel_slug: str,
    *,
    settings: Settings,
    name: str | None = None,
    ken_burns_quality: str = "premium",
    content_mode: str = "documentary",
    format_profile: str = "long_form_narrative",
    channel_mode: str | None = None,
) -> ChannelCreateResult:
    channel_slug = ensure_slug(channel_slug, label="channel slug")
    default_profile_registry().content(content_mode)
    default_profile_registry().format(format_profile)
    channel_dir = settings.content_root / "channels" / channel_slug
    if channel_dir.exists():
        raise FileExistsError(f"channel already exists: {channel_dir}")

    layout = create_channel_layout(channel_dir)
    channel_config_path = channel_dir / "channel.yaml"
    command_guide_path = channel_dir / "command.md"
    channel_name = name or title_from_slug(channel_slug)
    channel_mode = channel_mode or (
        "discovery_led" if content_mode == "news" else "source_led"
    )
    if channel_mode not in {"discovery_led", "source_led"}:
        raise AuthoringError("channel_mode must be discovery_led or source_led")
    presentation_profile = _default_presentation_profile(content_mode, format_profile)
    research_defaults = _default_research_defaults(content_mode)
    publishing_defaults = _default_youtube_publishing_defaults(content_mode)
    _write_yaml_new(
        channel_config_path,
        {
            "name": channel_name,
            "channel": {
                "mode": channel_mode,
                "beat": "Describe the recurring subject area this channel covers.",
                "audience": "Describe the viewers this channel serves.",
                "episode_goal": "Describe what each episode should help viewers understand or feel.",
            },
            "brand": {
                "colors": {
                    "primary": "#b4493d",
                    "secondary": "#d8a94a",
                    "tertiary": "#536c7a",
                    "background": "#f4efe7",
                    "foreground": "#17191c",
                },
                "fonts": {
                    "display": "Georgia",
                    "body": "Inter",
                    "mono": "IBM Plex Mono",
                },
            },
            "content": {
                "mode": content_mode,
                "default_format": format_profile,
            },
            "research": research_defaults,
            "presentation": {
                "profile": presentation_profile,
                "visual_style": "realistic, evidence-led, visual-first",
                "avoid": [
                    "baked-in text",
                    "fake lower-thirds",
                    "generic illustrations",
                    "dark overlays hiding visuals",
                ],
            },
            "publishing": {"youtube": publishing_defaults},
            "opening": {
                "channel_announcement": {
                    "enabled": False,
                    "ident_image_path": "",
                },
            },
            "development": {
                "visual_strategy": {
                    "stills": {
                        "max_per_scene": None,
                    },
                    "video": {
                        "mode": "off",
                        "target_per_episode": 3,
                    },
                },
                "audio_strategy": {
                    "music": {
                        "target_tracks": None,
                    },
                    "sfx": {
                        "target_cues": None,
                    },
                },
            },
            "defaults": {
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 60,
                    "format": "mp4",
                    "codec": "h264",
                    "style": "cinematic",
                    "default_ken_burns": "subtle_zoom_in",
                    "ken_burns_quality": ken_burns_quality,
                    "transition_dur_sec": 0.4,
                },
                "audio": {"voiceover_gain_db": 0},
                "generation": {
                    "defaults": {
                        "stills": {
                            "provider": "fal",
                            "model": "openai/gpt-image-2",
                            "reference_model": "openai/gpt-image-2/edit",
                            "size": "landscape_16_9",
                        },
                        "motion": {
                            "provider": "depthflow",
                            "model": "cinematic-parallax",
                            "duration": 5,
                        },
                        "video": {
                            "provider": "fal",
                            "model": "bytedance/seedance-2.0/text-to-video",
                            "duration": 8,
                            "resolution": "720p",
                        },
                        "voiceover": {
                            "provider": "elevenlabs",
                            "model": "eleven_v3",
                            "voice": "your_eleven_labs_voice_id",
                        },
                        "music": {
                            "provider": "elevenlabs_music",
                            "model": "music_v1",
                        },
                        "sfx": {
                            "provider": "elevenlabs_sfx",
                            "model": "eleven_text_to_sound_v2",
                        },
                    },
                },
            },
        },
    )
    _write_text_new(
        command_guide_path,
        _channel_command_guide(
            channel_slug,
            name=channel_name,
            content_mode=content_mode,
            channel_mode=channel_mode,
        ),
    )
    return ChannelCreateResult(
        channel_dir=channel_dir,
        channel_config_path=channel_config_path,
        command_guide_path=command_guide_path,
        created_dirs=layout.created_dirs,
    )


def _default_presentation_profile(content_mode: str, format_profile: str) -> str:
    normalized = format_profile.strip().lower().replace("-", "_")
    aliases = {
        "market_explainer": "finance",
        "macro": "finance",
        "tech_review": "tech_review",
        "educational_explainer": "education",
        "explainer": "education",
        "sports_report": "sports",
    }
    if normalized in aliases:
        return aliases[normalized]
    if content_mode in {"documentary", "storytelling"}:
        return content_mode
    return "news"


def _default_research_defaults(content_mode: str) -> dict[str, Any]:
    if content_mode == "news":
        selection_rules = [
            "freshness",
            "source strength",
            "audience relevance",
            "consequence",
            "visual potential",
            "unresolved tension",
        ]
        coverage_lanes = [
            "Add the recurring topic lanes Obify should scan for this channel."
        ]
        source_priorities = [
            "primary sources",
            "official documents",
            "reputable reporting",
            "expert context with clear attribution",
        ]
        avoid_sources = [
            "unsourced social posts",
            "rumor accounts",
            "anonymous screenshots",
        ]
    elif content_mode == "storytelling":
        selection_rules = [
            "source strength",
            "narrative clarity",
            "emotional resonance",
            "visual potential",
            "audience relevance",
        ]
        coverage_lanes = [
            "supplied stories, source passages, transcripts, or documents"
        ]
        source_priorities = [
            "primary source text",
            "official or canonical references",
            "historical or cultural context with clear attribution",
            "trusted commentary that supports the story without overtaking it",
        ]
        avoid_sources = [
            "thin summaries",
            "uncited claims",
            "sensational retellings",
            "visual references that contradict the source",
        ]
    elif content_mode == "fictional":
        selection_rules = [
            "story premise strength",
            "character potential",
            "emotional arc",
            "visual potential",
            "audience relevance",
        ]
        coverage_lanes = ["supplied premises, characters, worlds, or episode arcs"]
        source_priorities = [
            "approved story bible",
            "character notes",
            "worldbuilding references",
            "visual references supplied by the creator",
        ]
        avoid_sources = [
            "unapproved franchise material",
            "conflicting character references",
            "generic plot summaries",
        ]
    else:
        selection_rules = [
            "source strength",
            "audience relevance",
            "visual potential",
            "clarity",
        ]
        coverage_lanes = ["supplied source material"]
        source_priorities = [
            "primary sources",
            "official documents",
            "reputable reporting",
            "expert context with clear attribution",
        ]
        avoid_sources = ["unsourced social posts", "rumor accounts"]
    return {
        "discovery": {
            "depth": "standard",
            "max_topics": 5,
            "cadence": "weekly",
            "selection_rules": selection_rules,
            "coverage_lanes": coverage_lanes,
        },
        "selected_topic": {
            "depth": "deep",
        },
        "source_priorities": source_priorities,
        "avoid_sources": avoid_sources,
    }


def _default_youtube_publishing_defaults(content_mode: str) -> dict[str, Any]:
    if content_mode == "news":
        thumbnail_brief = "urgent, evidence-led, high-contrast news thumbnail"
        public_figures_enabled = True
        public_figure_policy = (
            "Use public figures only when they are central to the verified story. "
            "Avoid fake events, fake documents, implied endorsements, or unsupported "
            "claims."
        )
    elif content_mode == "storytelling":
        thumbnail_brief = "cinematic, story-led, emotionally clear thumbnail without news-broadcast styling"
        public_figures_enabled = False
        public_figure_policy = (
            "Do not use public figures by default for storytelling thumbnails. "
            "Use source characters, places, symbolic moments, or approved references "
            "instead; only an episode override should allow a real public figure."
        )
    elif content_mode == "fictional":
        thumbnail_brief = (
            "cinematic character-led thumbnail focused on mood, conflict, and setting"
        )
        public_figures_enabled = False
        public_figure_policy = (
            "Do not use real public figures for fictional thumbnails unless the "
            "episode explicitly requires and approves it. Prefer original characters, "
            "world details, and story conflict."
        )
    else:
        thumbnail_brief = "cinematic, evidence-led, high-contrast documentary thumbnail"
        public_figures_enabled = True
        public_figure_policy = (
            "Use public figures only when they are central to the episode. Avoid "
            "fake events, fake documents, implied endorsements, or misleading evidence."
        )
    return {
        "thumbnail": {
            "default_brief": thumbnail_brief,
            "default_count": 2,
            "public_figures": {
                "enabled": public_figures_enabled,
                "require_episode_relevance": True,
                "policy": public_figure_policy,
             },
        },
        "description": {
            "include_sources": True,
            "max_sources": 5,
        },
    }


def rename_channel(
    channel: str | Path,
    new_slug: str,
    *,
    settings: Settings,
    new_name: str | None = None,
    force: bool = False,
) -> RenameResult:
    old_dir = resolve_channel_path(channel, settings)
    if not old_dir.exists():
        raise FileNotFoundError(f"channel not found: {old_dir}")
    resolved_slug = ensure_slug(new_slug, label="channel slug")
    new_dir = old_dir.parent / resolved_slug
    if new_dir.exists():
        raise FileExistsError(f"channel already exists: {new_dir}")
    warnings = _channel_state_warnings(old_dir)
    if warnings and not force:
        raise AuthoringError(
            "channel has production artifacts; pass force=True after user approval to rename it"
        )
    old_dir.rename(new_dir)
    config_path = new_dir / "channel.yaml"
    if config_path.exists() and new_name is not None:
        data = _read_yaml_mapping(config_path)
        data["name"] = new_name
        _write_yaml_replace(config_path, data)
    return RenameResult(
        old_path=old_dir,
        new_path=new_dir,
        config_path=config_path,
        warnings=tuple(warnings),
    )


def update_channel_metadata(
    channel: str | Path,
    *,
    settings: Settings,
    name: str | None = None,
) -> MetadataUpdateResult:
    channel_dir = resolve_channel_path(channel, settings)
    if not channel_dir.exists():
        raise FileNotFoundError(f"channel not found: {channel_dir}")
    if name is None:
        raise AuthoringError("no channel metadata updates provided")
    config_path = channel_dir / "channel.yaml"
    data = _read_yaml_mapping(config_path)
    data["name"] = name
    _write_yaml_replace(config_path, data)
    return MetadataUpdateResult(
        path=channel_dir, config_path=config_path, updated={"name": name}
    )


def list_episodes(channel: str | Path, settings: Settings) -> list[EpisodeSummary]:
    channel_dir = resolve_channel_path(channel, settings)
    videos_dir = channel_dir / "videos"
    if not videos_dir.exists():
        return []
    episodes: list[EpisodeSummary] = []
    for video_dir in sorted(path for path in videos_dir.iterdir() if path.is_dir()):
        config = _read_yaml_mapping(video_dir / "obify.yaml")
        episodes.append(
            EpisodeSummary(
                slug=video_dir.name,
                path=video_dir,
                title=config.get("title")
                if isinstance(config.get("title"), str)
                else None,
                story_exists=(video_dir / "story.md").exists(),
                script_exists=(video_dir / "script.md").exists(),
                manifest_exists=(video_dir / "manifest.yaml").exists(),
            )
        )
    return episodes


def create_episode(
    channel_slug: str,
    *,
    title: str,
    settings: Settings,
    episode_slug: str | None = None,
    story: str | None = None,
) -> EpisodeCreateResult:
    channel_dir = resolve_channel_path(channel_slug, settings)
    if not channel_dir.exists():
        raise FileNotFoundError(f"channel not found: {channel_dir}")

    resolved_slug = (
        ensure_slug(episode_slug, label="episode slug")
        if episode_slug
        else slugify(title)
    )
    video_dir = channel_dir / "videos" / resolved_slug
    if video_dir.exists():
        raise FileExistsError(f"episode already exists: {video_dir}")

    layout = create_video_layout(video_dir)
    config_path = video_dir / "obify.yaml"
    story_path = video_dir / "story.md"
    research_path = video_dir / "research.md"
    production_path = video_dir / "production.md"
    source_material_path = video_dir / "source-material.md"
    _write_yaml_new(config_path, default_video_config(title, resolved_slug))
    story_content = story
    if story_content is None:
        story_content = _story_from_channel_defaults(channel_dir, title)
    _write_text_new(story_path, story_content)
    _write_text_new(research_path, default_research_template())
    _write_text_new(production_path, default_production_template())
    _write_text_new(source_material_path, default_source_material_template())
    return EpisodeCreateResult(
        video_dir=video_dir,
        story_path=story_path,
        config_path=config_path,
        created_dirs=layout.created_dirs,
        wrote_story=True,
    )


def rename_episode(
    project: str | Path,
    new_slug: str,
    *,
    settings: Settings,
    new_title: str | None = None,
    force: bool = False,
) -> RenameResult:
    from obify.services.projects import resolve_video_path

    old_dir = resolve_video_path(Path(project), settings)
    if not old_dir.exists():
        raise FileNotFoundError(f"episode not found: {old_dir}")
    resolved_slug = ensure_slug(new_slug, label="episode slug")
    new_dir = old_dir.parent / resolved_slug
    if new_dir.exists():
        raise FileExistsError(f"episode already exists: {new_dir}")
    warnings = _episode_state_warnings(old_dir)
    if warnings and not force:
        raise AuthoringError(
            "episode has production artifacts; pass force=True after user approval to rename it"
        )
    old_dir.rename(new_dir)
    config_path = new_dir / "obify.yaml"
    data = _read_yaml_mapping(config_path)
    data["slug"] = resolved_slug
    if new_title is not None:
        data["title"] = new_title
    _write_yaml_replace(config_path, data)
    return RenameResult(
        old_path=old_dir,
        new_path=new_dir,
        config_path=config_path,
        warnings=tuple(warnings),
    )


def update_episode_metadata(
    project: str | Path,
    *,
    settings: Settings,
    title: str | None = None,
) -> MetadataUpdateResult:
    from obify.services.projects import resolve_video_path

    video_dir = resolve_video_path(Path(project), settings)
    if not video_dir.exists():
        raise FileNotFoundError(f"episode not found: {video_dir}")
    if title is None:
        raise AuthoringError("no episode metadata updates provided")
    config_path = video_dir / "obify.yaml"
    data = _read_yaml_mapping(config_path)
    data["title"] = title
    _write_yaml_replace(config_path, data)
    return MetadataUpdateResult(
        path=video_dir, config_path=config_path, updated={"title": title}
    )


def write_story(
    project: str | Path,
    *,
    content: str,
    settings: Settings,
    force: bool = False,
) -> StoryWriteResult:
    from obify.services.projects import resolve_video_path

    video_dir = resolve_video_path(Path(project), settings)
    if not video_dir.exists():
        raise FileNotFoundError(f"episode not found: {video_dir}")
    story_path = video_dir / "story.md"
    existed = story_path.exists()
    if existed and not force:
        raise FileExistsError(
            f"story already exists: {story_path}; pass force=True to replace it"
        )
    story_path.write_text(content, encoding="utf-8")
    return StoryWriteResult(
        video_dir=video_dir, story_path=story_path, wrote=True, existed=existed
    )


def _read_yaml_mapping(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise AuthoringError(f"{path}: top-level must be a mapping")
    return raw


def _write_yaml_new(path: Path, data: dict[str, Any]) -> None:
    if path.exists():
        raise FileExistsError(f"file already exists: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def _write_yaml_replace(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def _write_text_new(path: Path, text: str) -> None:
    if path.exists():
        raise FileExistsError(f"file already exists: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _story_from_channel_defaults(channel_dir: Path, title: str) -> str:
    config = _read_yaml_mapping(channel_dir / "channel.yaml")
    content = config.get("content")
    content_mode = "documentary"
    format_profile = "long_form_narrative"
    if isinstance(content, dict):
        raw_mode = content.get("mode")
        raw_format = content.get("default_format")
        if isinstance(raw_mode, str) and raw_mode.strip():
            content_mode = raw_mode.strip()
        if isinstance(raw_format, str) and raw_format.strip():
            format_profile = raw_format.strip()
    return default_story_template(
        title,
        content_mode=content_mode,
        format_profile=format_profile,
    )


def _channel_command_guide(
    channel_slug: str, *, name: str, content_mode: str, channel_mode: str
) -> str:
    episode_slug = "episode-01"
    lines = [
        f"# {name} Commands",
        "",
        "Run from the Obify project folder.",
        "",
        "## 1. Create Episode",
        "",
        f'```powershell\nobify create video {channel_slug} --title "Episode 01"\n```',
        "",
        "## 2. Prepare Story",
        "",
        f"Edit `content/channels/{channel_slug}/videos/{episode_slug}/story.md` for the episode seed, "
        "`research.md` for research direction, `production.md` for making notes, and "
        "`source-material.md` for supplied raw material.",
        "",
    ]
    if channel_mode == "discovery_led":
        lines.extend(
            [
                "## 3. Discover Topics",
                "",
                "```powershell\nobify discover topics episode-01\n```",
                "",
                "Optional: narrow the scan inside the channel beat.",
                "",
                '```powershell\nobify discover topics episode-01 --query "..." --limit 5\n```',
                "",
                "Review `cache/research/topics.md`, then select one topic.",
                "",
                "```powershell\nobify discover select episode-01 --topic 1\n```",
                "",
                "## 4. Run Research",
                "",
                "Run full research on the selected topic before script development.",
                "",
                f"```powershell\nobify research run {episode_slug}\n```",
                "",
            ]
        )
        next_step = 5
    else:
        research_intro = (
            "Run research against the episode seed, research direction, and supplied source material before script development."
        )
        readiness_lines: list[str] = []
        if content_mode == "news":
            research_intro = "Run research before script development so reporting checks and source context are available."
            readiness_lines = [
                "```powershell\nobify research readiness\n```",
                "",
            ]
        lines.extend(
            [
                "## 3. Run Research",
                "",
                research_intro,
                "",
                *readiness_lines,
                f"```powershell\nobify research run {episode_slug}\n```",
                "",
            ]
        )
        next_step = 4
    lines.extend(
        [
            f"## {next_step}. Develop Script",
            "",
            f"```powershell\nobify script develop {episode_slug}\n```",
            "",
            f"## {next_step + 1}. Build Plan",
            "",
            f"```powershell\nobify plan {episode_slug}\n```",
            "",
            f"## {next_step + 2}. Compile Manifest",
            "",
            f"```powershell\nobify manifest compile {episode_slug} --force\n```",
            "",
            f"## {next_step + 3}. Check Generation",
            "",
            f"```powershell\nobify generate readiness {episode_slug}\n```",
            "",
            f"## {next_step + 4}. Generate Character References",
            "",
            "For profiles that support recurring characters, sync and generate approved character references before "
            "still or video generation. If the episode declares no characters, these commands will report that and "
            "you can continue.",
            "",
            "\n".join(
                [
                    "```powershell",
                    f"obify characters sync {episode_slug}",
                    f"obify characters status {episode_slug}",
                    f"obify characters generate {episode_slug}",
                    "```",
                ]
            ),
            "",
            f"## {next_step + 5}. Generate Assets",
            "",
            "\n".join(
                [
                    "```powershell",
                    f"obify generate stills {episode_slug}",
                    f"obify generate voiceover {episode_slug}",
                    f"obify generate sfx {episode_slug}",
                    f"obify generate music {episode_slug}",
                    f"obify generate motion {episode_slug}",
                    f"obify generate video {episode_slug}",
                    "```",
                ]
            ),
            "",
            f"## {next_step + 6}. Build Video",
            "",
            f"```powershell\nobify build {episode_slug} --force\n```",
            "",
            f"## {next_step + 7}. Optional After Effects Templates",
            "",
            "Channel-scoped AE template packages live under "
            f"`content/channels/{channel_slug}/templates/vendor/`. Shareable Obify adapter metadata lives under "
            f"`content/channels/{channel_slug}/templates/adapters/`. Episode-specific override templates can live under "
            f"`content/channels/{channel_slug}/videos/{episode_slug}/templates/`.",
            "",
            "A template package should contain `template.obify.yaml`, `template.mapping.yaml`, the user-licensed "
            "AE project file, and any allowed local fonts/assets. Paid template files, fonts, previews, plugins, "
            "and vendor media remain the user's licensing responsibility.",
            "",
            "Install a reviewed template globally, or copy it into this channel's `templates/vendor/` folder:",
            "",
            "```powershell\nobify ae template install C:\\path\\to\\template-package --name cinematic-doc\n```",
            "",
            "After adding a template, inspect and validate it:",
            "",
            "\n".join(
                [
                    "```powershell",
                    "obify ae template validate cinematic-doc",
                    "obify ae template inspect cinematic-doc",
                    "obify ae template map validate cinematic-doc",
                    "obify ae template security cinematic-doc --strict",
                    "obify ae template compatibility cinematic-doc",
                    "obify ae template smoke cinematic-doc --execute",
                    "```",
                ]
            ),
            "",
            "Select a channel default in `channel.yaml`:",
            "",
            "\n".join(
                [
                    "```yaml",
                    "render:",
                    "  renderer: after_effects",
                    "  template: cinematic-doc",
                    "  mode: hybrid",
                    "  adapter: cinematic-documentary",
                    "```",
                ]
            ),
            "",
            "A single episode can override the channel default in its `obify.yaml`:",
            "",
            "\n".join(
                [
                    "```yaml",
                    "render:",
                    "  template: kinetic-shorts",
                    "  mode: after_effects",
                    "  adapter: kinetic-shorts",
                    "```",
                ]
            ),
            "",
            "Use the one-command AE path after the template is reviewed:",
            "",
            f"```powershell\nobify produce {episode_slug} --template cinematic-doc --renderer after_effects --approve-template-risk\n```",
            "",
            "For a non-rendering AE preflight/export run:",
            "",
            f"```powershell\nobify produce {episode_slug} --template cinematic-doc --skip-generation --skip-render\n```",
            "",
            f"## {next_step + 8}. Export Timeline For Chapters",
            "",
            f"```powershell\nobify timeline export {episode_slug}\n```",
            "",
            "This writes `cache/timeline/timeline.json` and `cache/timeline/timeline.md`. "
            "The publish package uses these scene start times for accurate YouTube chapters.",
            "",
            f"## {next_step + 9}. Prepare YouTube Package",
            "",
            f"```powershell\nobify publish plan {episode_slug}\n```",
            "",
            "This runs the Publisher agent to create title options, description, tags, chapters, a pinned comment, "
            'source links when available, and the thumbnail prompt. Add `--brief "..."` '
            "when you want a specific thumbnail or packaging angle. Channel defaults live in "
            "`channel.yaml` under `publishing.youtube`.",
            "",
            f"## {next_step + 10}. Generate Thumbnail",
            "",
            f"```powershell\nobify publish thumbnail {episode_slug}\n```",
            "",
            "By default this generates one thumbnail image. Use `--count 3` or another "
            "number when you want multiple options.",
            "",
            f"## {next_step + 11}. Review And Finalize Upload Package",
            "",
            "\n".join(
                [
                    "```powershell",
                    f"obify publish review {episode_slug}",
                    f"obify publish package {episode_slug}",
                    "```",
                ]
            ),
            "",
            f"## {next_step + 12}. Create YouTube Shorts",
            "",
            "After the full episode is rendered, create vertical Shorts derivatives from the "
            "same manifest and generated assets.",
            "",
            f"```powershell\nobify shorts create {episode_slug} --strategy ai --count 3 --max-duration 58 --force\n```",
            "",
            "For review control, run the Shorts workflow one stage at a time. "
            "Use `--strategy deterministic` when you want a cheap local shortlist only.",
            "",
            "\n".join(
                [
                    "```powershell",
                    f"obify shorts plan {episode_slug} --strategy ai --count 5 --max-duration 58 --force",
                    f"obify shorts compile {episode_slug} --selected short-01 --force",
                    f"obify shorts build {episode_slug} --selected short-01 --force",
                    f"obify shorts qa {episode_slug} --selected short-01",
                    f"obify shorts package {episode_slug} --selected short-01 --force",
                    "```",
                ]
            ),
            "",
        ]
    )
    return "\n".join(lines)


def _episode_state_warnings(video_dir: Path) -> list[str]:
    warnings: list[str] = []
    markers = {
        "script": video_dir / "script.md",
        "manifest": video_dir / "manifest.yaml",
        "planning cache": video_dir / "cache" / "planning" / "plan.json",
        "generation cache": video_dir / "cache" / "generation",
        "render cache": video_dir / "cache" / "render",
        "qa cache": video_dir / "cache" / "qa",
        "output": video_dir / "output",
    }
    for label, path in markers.items():
        if path.is_file() or path.is_dir() and any(path.iterdir()):
            warnings.append(f"{label} exists")
    return warnings


def _channel_state_warnings(channel_dir: Path) -> list[str]:
    warnings: list[str] = []
    videos_dir = channel_dir / "videos"
    if not videos_dir.exists():
        return warnings
    for video_dir in sorted(path for path in videos_dir.iterdir() if path.is_dir()):
        episode_warnings = _episode_state_warnings(video_dir)
        if episode_warnings:
            warnings.append(f"{video_dir.name}: {', '.join(episode_warnings)}")
    return warnings
