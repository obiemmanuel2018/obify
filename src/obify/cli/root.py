from __future__ import annotations

import shutil
import time
from dataclasses import replace
from pathlib import Path

import click
import yaml
from rich.console import Console

from obify.cli.progress import BatchProgress, BuildProgress
from obify.core.assembler import assemble
from obify.core.project import (
    create_channel_layout,
    create_video_layout,
    default_script_template,
    default_video_config,
)
from obify.core.settings import Settings, load_settings, SettingsError
from obify.orchestration.queue import run_videos, JobOutcome
from obify.orchestration.state import load_state
from obify.renderers.base import FakeRenderer


class _NullCM:
    """Wraps an existing RenderProgress so it can be used as a context manager
    that yields itself without doing anything on enter/exit.  Lets ``build``
    create one BuildProgress for its single render and reuse it inside
    run_videos's loop.
    """

    def __init__(self, rp):
        self._rp = rp

    def __enter__(self):
        return self._rp

    def __exit__(self, *a):
        pass


@click.group()
@click.version_option()
@click.option(
    "--settings",
    "settings_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="Path to settings.yaml. Defaults to $OBIFY_HOME/settings.yaml or ~/.config/obify/settings.yaml.",
)
@click.option(
    "--content-root",
    "content_root",
    type=click.Path(exists=True, file_okay=False, path_type=Path),
    default=None,
    help="Override content_root from settings. Directory containing channels/videos.",
)
@click.pass_context
def cli(ctx: click.Context, settings_path: Path | None, content_root: Path | None) -> None:
    """obify — compile multi-channel story videos via FFmpeg."""
    ctx.ensure_object(dict)
    try:
        settings = load_settings(settings_path)
    except SettingsError as e:
        if ctx.invoked_subcommand == "init-config":
            settings = Settings()
        else:
            raise click.UsageError(str(e))
    if content_root is not None:
        from dataclasses import replace
        settings = replace(settings, content_root=content_root)
    ctx.obj["settings"] = settings


def _resolve_video_path(raw: Path, settings: Settings) -> Path:
    """Resolve a video argument to a real directory.

    Order of precedence:
      1. Literal path (absolute or relative to CWD) that exists.
      2. If content_root is configured: glob ``<root>/channels/*/videos/<raw>``.
         - Exactly one match → return it.
         - Multiple matches → raise UsageError listing the channels.
         - Zero matches → fall through and let the caller error on the original.
    """
    if raw.exists():
        return raw
    channels_dir = settings.content_root / "channels"
    if not channels_dir.exists():
        return raw
    # Use as_posix so the glob pattern is forward-slash on Windows.
    matches = list(channels_dir.glob(f"*/videos/{raw.as_posix()}"))
    matches = [m for m in matches if m.is_dir()]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        channel_names = sorted(m.parents[1].name for m in matches)
        raise click.UsageError(
            f"video {raw.as_posix()!r} is ambiguous; found in channels: "
            f"{', '.join(channel_names)}. Pass a full path to disambiguate."
        )
    return raw


def _resolve_story_path(raw: Path, settings: Settings) -> Path:
    """Resolve a script-development input to a story.md file.

    Accepts a direct story file path, an episode directory, or an episode slug
    that can be found under content_root.
    """
    if raw.exists() and raw.is_file():
        return raw
    if raw.exists() and raw.is_dir():
        return raw / "story.md"
    video_path = _resolve_video_path(raw, settings)
    if video_path != raw or video_path.exists() and video_path.is_dir():
        return video_path / "story.md"
    return raw


def _resolve_channel_path(raw: Path, settings: Settings) -> Path:
    """Resolve a channel argument to its directory under content_root.

    Order:
      1. Literal path that exists.
      2. ``<content_root>/channels/<raw>``.
    """
    if raw.exists():
        return raw
    candidate = settings.content_root / "channels" / raw
    if candidate.exists():
        return candidate
    return raw

