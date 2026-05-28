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


