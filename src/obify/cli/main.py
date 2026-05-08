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
