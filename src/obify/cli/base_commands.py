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

@cli.command()
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.pass_context
def validate(ctx: click.Context, video_path: Path) -> None:
    """Validate a video's manifest and assets without rendering."""
    from obify.core.anchor_validation import validate_manifest_anchors

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    manifest = video_path / "manifest.yaml"
    if not manifest.exists():
        click.secho(f"error: no manifest.yaml at {manifest}", fg="red")
        raise SystemExit(2)
    try:
        anchor_validation = validate_manifest_anchors(manifest, settings=settings)
        _print_anchor_validation(anchor_validation)
        if not anchor_validation.ok:
            click.secho("validation error: visual anchors failed strict timing validation", fg="red")
            raise SystemExit(1)
        sl = assemble(manifest, settings=settings)
    except Exception as e:
        if isinstance(e, SystemExit):
            raise
        click.secho(f"validation error: {e}", fg="red")
        raise SystemExit(1)
    click.secho(f"OK: {sl.title} ({sl.slug}) — {len(sl.scenes)} scenes, "
                f"{sl.total_duration_sec:.2f}s total", fg="green")


def _print_anchor_validation(anchor_validation) -> None:
    if not anchor_validation.scenes:
        click.echo("Anchor validation: no anchored inferred visual scenes")
        return

    click.secho(
        (
            "Anchor validation: "
            f"{anchor_validation.checked_anchor_count} anchors across "
            f"{len(anchor_validation.scenes)} scenes"
        ),
        fg="cyan",
    )
    for scene in anchor_validation.scenes:
        color = "green" if scene.report.ok else "red"
        click.secho(
            (
                f"- {scene.scene_id}: {len(scene.report.clips)} clips, "
                f"{scene.scene_duration_sec:.2f}s voiceover, {scene.source}"
            ),
            fg=color,
        )
        for clip in scene.report.clips:
            start = "unmatched" if clip.start_sec is None else f"{clip.start_sec:.2f}s"
            duration = "-" if clip.duration_sec is None else f"{clip.duration_sec:.2f}s"
            anchor = clip.anchor or "<missing>"
            click.echo(
                f"  {clip.clip_id}: start={start}, duration={duration}, anchor={anchor!r}"
            )
        for issue in scene.report.issues:
            anchor = f" anchor={issue.anchor!r}" if issue.anchor else ""
            clip_id = f"{issue.clip_id}: " if issue.clip_id else ""
            click.secho(
                f"  {issue.level.upper()}: {clip_id}{issue.message}{anchor}",
                fg="red" if issue.level == "error" else "yellow",
            )


@cli.command(name="inspect")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.pass_context
def inspect_cmd(ctx: click.Context, video_path: Path) -> None:
    """Fast readiness check without transcription, agent calls, or rendering."""
    from obify.core.inspect import inspect_video

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    report = inspect_video(video_path)
    color = "green" if report.ok else "red"
    click.secho(
        f"Inspect: {video_path} - {report.scenes} scenes, "
        f"{report.referenced_assets} referenced assets",
        fg=color,
    )
    if not report.issues:
        click.secho("OK: no readiness issues found", fg="green")
        return
    for issue in report.issues:
        fg = "red" if issue.level == "error" else "yellow"
        click.secho(f"{issue.level.upper()}: {issue.message}", fg=fg)
    if not report.ok:
        raise SystemExit(1)


@cli.group(name="create")
def create_cmd() -> None:
    """Create channels and videos."""


@create_cmd.command(name="channel")
@click.argument("channel_slug", required=False)
@click.option("--name", default=None, help="Human-readable channel name.")
@click.option(
    "--ken-burns-quality",
    type=click.Choice(["standard", "premium"]),
    default="premium",
    show_default=True,
)
@click.option(
    "--content-mode",
    type=click.Choice(["documentary", "storytelling", "fictional", "news"]),
    default="documentary",
    show_default=True,
    help="Default editorial profile for episodes in this channel.",
)
@click.option(
    "--format-profile",
    type=click.Choice(
        [
            "long_form_narrative",
            "reported_update",
            "explainer",
            "market_explainer",
            "macro",
            "tech_review",
            "educational_explainer",
            "sports_report",
            "recap",
            "timeline",
        ]
    ),
    default="long_form_narrative",
    show_default=True,
    help="Default episode format for this channel.",
)
@click.option(
    "--channel-mode",
    type=click.Choice(["discovery_led", "source_led"]),
    default=None,
    help="How episodes are chosen: recurring discovery or user-supplied source material.",
)
@click.pass_context
def create_channel_cmd(
    ctx: click.Context,
    channel_slug: str | None,
    name: str | None,
    ken_burns_quality: str,
    content_mode: str,
    format_profile: str,
    channel_mode: str | None,
) -> None:
    """Create a channel folder and channel.yaml."""
    from obify.services import create_channel
    from obify.services.authoring import slugify

    settings: Settings = ctx.obj["settings"]
    if channel_slug is None:
        if name is None:
            raise click.UsageError("--name is required when CHANNEL_SLUG is omitted.")
        channel_slug = slugify(name)
    try:
        result = create_channel(
            channel_slug,
            settings=settings,
            name=name,
            ken_burns_quality=ken_burns_quality,
            content_mode=content_mode,
            format_profile=format_profile,
            channel_mode=channel_mode,
        )
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    click.secho(f"created channel: {result.channel_dir}", fg="green")
    click.echo(f"config: {result.channel_config_path}")
    click.echo(f"commands: {result.command_guide_path}")
    click.echo(f"story template: {result.story_template_path}")


@create_cmd.command(name="video")
@click.argument("channel_slug")
@click.argument("episode_slug", required=False)
@click.option("--title", required=True, help="Episode title.")
@click.pass_context
def create_video_cmd(
    ctx: click.Context,
    channel_slug: str,
    episode_slug: str | None,
    title: str,
) -> None:
    """Create an episode folder with story.md and obify.yaml.

    If EPISODE_SLUG is omitted, Obify derives it from --title.
    """
    from obify.services import create_episode

    settings: Settings = ctx.obj["settings"]
    try:
        result = create_episode(
            channel_slug,
            title=title,
            settings=settings,
            episode_slug=episode_slug,
        )
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    click.secho(f"created video: {result.video_dir}", fg="green")
    click.echo(f"story: {result.story_path}")
