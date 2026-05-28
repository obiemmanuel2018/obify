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

from obify.cli.root import (
    _NullCM,
    _resolve_channel_path,
    _resolve_story_path,
    _resolve_video_path,
    cli,
)
from obify.cli.generation_commands import (
    _KEN_BURNS_QUALITY_CHOICE,
    _ensure_slug,
    _title_from_slug,
    _write_yaml_new,
)

def _write_text_new(path: Path, text: str) -> None:
    if path.exists():
        raise click.ClickException(f"already exists: {path}")
    path.write_text(text, encoding="utf-8")


@cli.command(name="init")
@click.argument("workspace", type=click.Path(file_okay=False, path_type=Path))
def init_workspace(workspace: Path) -> None:
    """Create an obify workspace in a directory."""
    from obify.services.configuration import write_env_template

    workspace.mkdir(parents=True, exist_ok=True)
    settings_path = workspace / "obify.settings.yaml"
    env_path = workspace / ".env"
    content_dir = workspace / "content"
    (content_dir / "channels").mkdir(parents=True, exist_ok=True)
    _write_yaml_new(settings_path, {
        "content_root": "./content",
        "renderer": {"default": "ffmpeg"},
    })
    click.secho(f"created workspace: {workspace.resolve()}", fg="green")
    click.echo(f"settings: {settings_path}")
    click.echo(f"content: {content_dir}")
    if write_env_template(env_path):
        click.echo(f"env template: {env_path}")
    else:
        click.echo(f"env template exists: {env_path}")


@cli.command(name="init-config")
@click.option(
    "--config-dir",
    type=click.Path(file_okay=False, path_type=Path),
    default=None,
    help="User config directory. Defaults to ~/.config/obify.",
)
@click.option(
    "--content-root",
    type=click.Path(file_okay=False, path_type=Path),
    default=None,
    help="Content root to write into settings.yaml. Defaults to ~/obify/content.",
)
@click.option("--force", is_flag=True, help="Overwrite existing settings.yaml and .env template.")
def init_config(config_dir: Path | None, content_root: Path | None, force: bool) -> None:
    """Create user-level settings.yaml and .env template."""
    from obify.services.configuration import init_user_config

    result = init_user_config(config_dir=config_dir, content_root=content_root, force=force)
    click.secho(f"created config directory: {result.config_dir}", fg="green")
    click.echo(f"settings: {result.settings_path}")
    click.echo(f"env template: {result.env_path}")
    click.echo(f"content root: {result.content_root}")
    if result.skipped:
        click.secho("skipped existing files; pass --force to overwrite:", fg="yellow")
        for path in result.skipped:
            click.echo(f"- {path}")
    click.echo("Fill in provider keys in .env, then restart Codex/MCP clients.")


@cli.group()
def create() -> None:
    """Create channel and video skeletons."""


@create.command(name="channel")
@click.argument("channel_slug")
@click.option("--name", default=None, help="Human-readable channel name.")
@click.option(
    "--ken-burns-quality",
    type=_KEN_BURNS_QUALITY_CHOICE,
    default="standard",
    show_default=True,
    help="Ken Burns render quality for this channel.",
)
@click.pass_context
def create_channel(
    ctx: click.Context,
    channel_slug: str,
    name: str | None,
    ken_burns_quality: str,
) -> None:
    """Create a channel skeleton under content_root."""
    settings: Settings = ctx.obj["settings"]
    channel_slug = _ensure_slug(channel_slug, label="channel slug")
    channel_dir = settings.content_root / "channels" / channel_slug
    if channel_dir.exists():
        raise click.ClickException(f"channel already exists: {channel_dir}")

    create_channel_layout(channel_dir)
    _write_yaml_new(channel_dir / "channel.yaml", {
        "name": name or _title_from_slug(channel_slug),
        "defaults": {
            "output": {
                "resolution": "1920x1080",
                "framerate": 30,
                "format": "mp4",
                "codec": "h264",
                "style": "cinematic",
                "default_ken_burns": "subtle_zoom_in",
                "ken_burns_quality": ken_burns_quality,
                "transition_dur_sec": 0.4,
            },
            "audio": {"voiceover_gain_db": 0},
        },
    })
    click.secho(f"created channel: {channel_dir}", fg="green")


@create.command(name="video")
@click.argument("channel_slug")
@click.argument("video_slug")
@click.option("--title", default=None, help="Human-readable video title.")
@click.pass_context
def create_video(
    ctx: click.Context,
    channel_slug: str,
    video_slug: str,
    title: str | None,
) -> None:
    """Create a video skeleton under a channel."""
    settings: Settings = ctx.obj["settings"]
    channel_slug = _ensure_slug(channel_slug, label="channel slug")
    video_slug = _ensure_slug(video_slug, label="video slug")
    channel_dir = _resolve_channel_path(Path(channel_slug), settings)
    if not channel_dir.exists():
        raise click.ClickException(
            f"channel not found: {channel_slug}. Create it first with "
            f"`obify create channel {channel_slug}`."
        )
    video_dir = channel_dir / "videos" / video_slug
    if video_dir.exists():
        raise click.ClickException(f"video already exists: {video_dir}")

    create_video_layout(video_dir)
    resolved_title = title or _title_from_slug(video_slug)
    _write_text_new(video_dir / "script.md", default_script_template(resolved_title))
    _write_yaml_new(video_dir / "obify.yaml", default_video_config(resolved_title, video_slug))
    _write_yaml_new(video_dir / "manifest.yaml", {
        "version": 1,
        "title": resolved_title,
        "slug": video_slug,
        "scenes": [
            {
                "id": "scene-01",
                "voiceover": "assets/voiceover/01-scene.mp3",
                "visual": {
                    "type": "still",
                    "path": "assets/stills/shot-01.png",
                    "fit": "cover",
                },
            },
        ],
    })
    click.secho(f"created video: {video_dir}", fg="green")

