from __future__ import annotations

from pathlib import Path

from obify.core.settings import Settings


class ProjectResolutionError(ValueError):
    pass


def resolve_video_path(raw: Path, settings: Settings) -> Path:
    """Resolve a video path or slug using the configured content root."""
    raw = Path(raw)
    if raw.exists():
        return raw

    channels_dir = settings.content_root / "channels"
    if not channels_dir.exists():
        return raw

    matches = [m for m in channels_dir.glob(f"*/videos/{raw.as_posix()}") if m.is_dir()]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        channel_names = sorted(m.parents[1].name for m in matches)
        raise ProjectResolutionError(
            f"video {raw.as_posix()!r} is ambiguous; found in channels: "
            f"{', '.join(channel_names)}. Pass a full path to disambiguate."
        )
    return raw


def resolve_story_path(raw: Path, settings: Settings) -> Path:
    """Resolve a direct story file, episode directory, or episode slug to story.md."""
    raw = Path(raw)
    if raw.exists() and raw.is_file():
        return raw
    if raw.exists() and raw.is_dir():
        return raw / "story.md"

    video_path = resolve_video_path(raw, settings)
    if video_path != raw or video_path.exists() and video_path.is_dir():
        return video_path / "story.md"
    return raw


def resolve_plan_path(video_dir: Path, plan_path: Path | None) -> Path:
    if plan_path is None:
        return Path(video_dir) / "cache" / "planning" / "plan.json"
    target = Path(plan_path)
    if not target.is_absolute():
        target = Path(video_dir) / target
    return target
