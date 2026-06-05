from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from obify.core.project import (
    create_channel_layout,
    create_video_layout,
    default_channel_story_template,
    default_story_template,
    default_video_config,
)
from obify.core.settings import Settings
from obify.editorial.profiles import (
    default_presentation_for_content_mode,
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
    story_template_path: Path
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
    return " ".join(part.capitalize() for part in slug.replace("_", "-").split("-") if part)


def ensure_slug(value: str, *, label: str) -> str:
    slug = slugify(value)
    if slug != value:
        raise AuthoringError(f"{label} must be lowercase hyphen-case; suggested slug: {slug}")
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
        video_count = len([p for p in videos_dir.iterdir() if p.is_dir()]) if videos_dir.exists() else 0
        channels.append(
            ChannelSummary(
                slug=channel_dir.name,
                path=channel_dir,
                name=config.get("name") if isinstance(config.get("name"), str) else None,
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
    story_template_path = channel_dir / "inputs" / "references" / "story-template.md"
    channel_name = name or title_from_slug(channel_slug)
    _write_yaml_new(
        channel_config_path,
        {
            "name": channel_name,
            "content": {
                "mode": content_mode,
                "default_format": format_profile,
            },
            "presentation": default_presentation_for_content_mode(content_mode),
            "opening": {
                "channel_announcement": {
                    "enabled": False,
                    "ident_image_path": "",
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
            },
        },
    )
    _write_text_new(
        command_guide_path,
        _channel_command_guide(
            channel_slug,
            name=channel_name,
            content_mode=content_mode,
        ),
    )
    _write_text_new(
        story_template_path,
        default_channel_story_template(
            channel_name=channel_name,
            content_mode=content_mode,
            format_profile=format_profile,
        ),
    )
    return ChannelCreateResult(
        channel_dir=channel_dir,
        channel_config_path=channel_config_path,
        command_guide_path=command_guide_path,
        story_template_path=story_template_path,
        created_dirs=layout.created_dirs,
    )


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
    return RenameResult(old_path=old_dir, new_path=new_dir, config_path=config_path, warnings=tuple(warnings))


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
    return MetadataUpdateResult(path=channel_dir, config_path=config_path, updated={"name": name})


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
                title=config.get("title") if isinstance(config.get("title"), str) else None,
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

    resolved_slug = ensure_slug(episode_slug, label="episode slug") if episode_slug else slugify(title)
    video_dir = channel_dir / "videos" / resolved_slug
    if video_dir.exists():
        raise FileExistsError(f"episode already exists: {video_dir}")

    layout = create_video_layout(video_dir)
    config_path = video_dir / "obify.yaml"
    story_path = video_dir / "story.md"
    _write_yaml_new(config_path, default_video_config(title, resolved_slug))
    story_content = story
    if story_content is None:
        story_content = _story_from_channel_template(channel_dir, title)
    _write_text_new(story_path, story_content)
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
    return RenameResult(old_path=old_dir, new_path=new_dir, config_path=config_path, warnings=tuple(warnings))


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
    return MetadataUpdateResult(path=video_dir, config_path=config_path, updated={"title": title})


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
        raise FileExistsError(f"story already exists: {story_path}; pass force=True to replace it")
    story_path.write_text(content, encoding="utf-8")
    return StoryWriteResult(video_dir=video_dir, story_path=story_path, wrote=True, existed=existed)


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


def _story_from_channel_template(channel_dir: Path, title: str) -> str:
    template_path = channel_dir / "inputs" / "references" / "story-template.md"
    if not template_path.exists():
        return default_story_template(title)
    template = template_path.read_text(encoding="utf-8")
    return _replace_frontmatter_title(template, title)


def _replace_frontmatter_title(markdown: str, title: str) -> str:
    lines = markdown.splitlines()
    if not lines or lines[0] != "---":
        return markdown
    try:
        end_index = lines.index("---", 1)
    except ValueError:
        return markdown
    replaced = False
    for index in range(1, end_index):
        if lines[index].startswith("title:"):
            lines[index] = f"title: {title}"
            replaced = True
            break
    if not replaced:
        lines.insert(1, f"title: {title}")
    suffix = "\n" if markdown.endswith("\n") else ""
    return "\n".join(lines) + suffix


def _channel_command_guide(channel_slug: str, *, name: str, content_mode: str) -> str:
    episode_slug = "episode-01"
    lines = [
        f"# {name} Commands",
        "",
        "Run these from the Obify project folder after activating the virtual environment.",
        "",
        "## 1. Create an Episode",
        "",
        f"```powershell\nobify create video {channel_slug} --title \"Episode 01\"\n```",
        "",
        "Creates the episode folder with `story.md`, `obify.yaml`, assets, cache, and output folders.",
        "",
        "## 2. Draft the Story",
        "",
        f"Edit `content/channels/{channel_slug}/videos/{episode_slug}/story.md` with the episode source material.",
        "",
    ]
    if content_mode == "news":
        lines.extend(
            [
                "## 3. Run Research",
                "",
                "```powershell\nobify research readiness\n```",
                "",
                "Checks whether the configured research provider is ready.",
                "",
                f"```powershell\nobify research run {episode_slug}\n```",
                "",
                "Collects research for the episode and stamps `reporting_cutoff` into `story.md` when it is missing.",
                "",
            ]
        )
        next_step = 4
    else:
        next_step = 3
    lines.extend(
        [
            f"## {next_step}. Develop the Script",
            "",
            f"```powershell\nobify script develop {episode_slug}\n```",
            "",
            "Turns the story into a production-ready script.",
            "",
            f"## {next_step + 1}. Build the Plan",
            "",
            f"```powershell\nobify plan {episode_slug}\n```",
            "",
            "Creates the production plan used by asset generation and manifest compilation.",
            "",
            f"## {next_step + 2}. Compile the Manifest",
            "",
            f"```powershell\nobify manifest compile {episode_slug} --force\n```",
            "",
            "Writes `manifest.yaml` from the current story, script, and plan.",
            "",
            f"## {next_step + 3}. Check Generation Readiness",
            "",
            f"```powershell\nobify generate readiness {episode_slug}\n```",
            "",
            "Reports missing inputs before spending generation budget.",
            "",
            f"## {next_step + 4}. Generate Assets",
            "",
            "\n".join(
                [
                    "```powershell",
                    f"obify generate stills {episode_slug}",
                    f"obify generate voiceover {episode_slug}",
                    f"obify generate sfx {episode_slug}",
                    f"obify generate music {episode_slug}",
                    f"obify generate motion {episode_slug}",
                    "```",
                ]
            ),
            "",
            "Generates stills, voiceover, sound effects, music, and motion in order.",
            "",
            f"## {next_step + 5}. Prepare the Presentation",
            "",
            f"```powershell\nobify presentation prepare {episode_slug}\n```",
            "",
            "Builds the presentation plan, QA report, variation report, and review HTML after generated assets are available.",
            "",
            f"## {next_step + 6}. Build the Video",
            "",
            f"```powershell\nobify build {episode_slug} --force\n```",
            "",
            "Renders the final MP4 output.",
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
