from __future__ import annotations

from pathlib import Path

import click

from obify.core.assembler import assemble
from obify.orchestration.queue import run_videos, JobOutcome
from obify.renderers.base import FakeRenderer


@click.group()
@click.version_option()
def cli() -> None:
    """obify — compile multi-channel story videos via DaVinci Resolve."""


@cli.command()
@click.argument("video_path", type=click.Path(exists=True, file_okay=False, path_type=Path))
def validate(video_path: Path) -> None:
    """Validate a video's manifest and assets without rendering."""
    manifest = video_path / "manifest.yaml"
    if not manifest.exists():
        click.secho(f"error: no manifest.yaml at {manifest}", fg="red")
        raise SystemExit(2)
    try:
        sl = assemble(manifest)
    except Exception as e:
        click.secho(f"validation error: {e}", fg="red")
        raise SystemExit(1)
    click.secho(f"OK: {sl.title} ({sl.slug}) — {len(sl.scenes)} scenes, "
                f"{sl.total_duration_sec:.2f}s total", fg="green")


def _select_renderer(use_fake: bool):
    if use_fake:
        return FakeRenderer()
    # Real Resolve adapter is wired in Task 20.
    raise click.ClickException(
        "Resolve renderer not yet available; run with --fake-renderer for now."
    )


@cli.command()
@click.argument("video_path", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option("--force", is_flag=True, help="Re-render even if state says done.")
@click.option("--fake-renderer", is_flag=True,
              help="Use the in-process FakeRenderer instead of DaVinci Resolve.")
def build(video_path: Path, force: bool, fake_renderer: bool) -> None:
    """Render a single video."""
    renderer = _select_renderer(fake_renderer)
    results = run_videos([video_path], renderer=renderer, force=force)
    r = results[0]
    if r.outcome == JobOutcome.RENDERED:
        click.secho(f"rendered: {r.output_path}", fg="green")
    elif r.outcome == JobOutcome.SKIPPED:
        click.secho(f"skipped (already done): {video_path}", fg="yellow")
    else:
        click.secho(f"failed: {r.error}", fg="red")
        raise SystemExit(1)


@cli.command()
@click.argument("channel_path", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option("--force", is_flag=True)
@click.option("--fake-renderer", is_flag=True)
@click.option("--fail-fast", is_flag=True)
def batch(channel_path: Path, force: bool, fake_renderer: bool, fail_fast: bool) -> None:
    """Render every video in a channel."""
    videos_dir = channel_path / "videos"
    if not videos_dir.exists():
        raise click.ClickException(f"no videos/ directory under {channel_path}")
    video_dirs = sorted(d for d in videos_dir.iterdir()
                         if d.is_dir() and (d / "manifest.yaml").exists())
    if not video_dirs:
        click.secho("no videos found", fg="yellow")
        return

    renderer = _select_renderer(fake_renderer)
    results = run_videos(video_dirs, renderer=renderer, force=force, fail_fast=fail_fast)
    rendered = sum(1 for r in results if r.outcome == JobOutcome.RENDERED)
    skipped = sum(1 for r in results if r.outcome == JobOutcome.SKIPPED)
    failed = sum(1 for r in results if r.outcome == JobOutcome.FAILED)
    click.echo(f"summary: {rendered} rendered, {skipped} skipped, {failed} failed")
    for r in results:
        if r.outcome == JobOutcome.FAILED:
            click.secho(f"  FAILED {r.video_dir.name}: {r.error}", fg="red")
    if failed:
        raise SystemExit(1)
