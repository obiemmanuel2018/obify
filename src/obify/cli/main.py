from __future__ import annotations

import shutil
from pathlib import Path

import click

from obify.core.assembler import assemble
from obify.orchestration.queue import run_videos, JobOutcome
from obify.orchestration.state import load_state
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


def _select_renderer(name: str):
    if name == "fake":
        return FakeRenderer()
    if name == "ffmpeg":
        from obify.renderers.ffmpeg.renderer import FFmpegRenderer
        return FFmpegRenderer()
    if name == "resolve":
        from obify.renderers.resolve.render import ResolveRenderer
        return ResolveRenderer()
    raise click.UsageError(f"unknown renderer: {name!r}")


_RENDERER_CHOICE = click.Choice(["fake", "ffmpeg", "resolve"], case_sensitive=False)


@cli.command()
@click.argument("video_path", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option("--force", is_flag=True, help="Re-render even if state says done.")
@click.option("--renderer", type=_RENDERER_CHOICE, default="ffmpeg",
              show_default=True, help="Renderer to use.")
def build(video_path: Path, force: bool, renderer: str) -> None:
    """Render a single video."""
    r = _select_renderer(renderer)
    results = run_videos([video_path], renderer=r, force=force)
    result = results[0]
    if result.outcome == JobOutcome.RENDERED:
        click.secho(f"rendered: {result.output_path}", fg="green")
    elif result.outcome == JobOutcome.SKIPPED:
        click.secho(f"skipped (already done): {video_path}", fg="yellow")
    else:
        click.secho(f"failed: {result.error}", fg="red")
        raise SystemExit(1)


@cli.command()
@click.argument("channel_path", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option("--force", is_flag=True)
@click.option("--renderer", type=_RENDERER_CHOICE, default="ffmpeg", show_default=True)
@click.option("--fail-fast", is_flag=True)
def batch(channel_path: Path, force: bool, renderer: str, fail_fast: bool) -> None:
    """Render every video in a channel."""
    videos_dir = channel_path / "videos"
    if not videos_dir.exists():
        raise click.ClickException(f"no videos/ directory under {channel_path}")
    video_dirs = sorted(d for d in videos_dir.iterdir()
                         if d.is_dir() and (d / "manifest.yaml").exists())
    if not video_dirs:
        click.secho("no videos found", fg="yellow")
        return

    r = _select_renderer(renderer)
    results = run_videos(video_dirs, renderer=r, force=force, fail_fast=fail_fast)
    rendered = sum(1 for r in results if r.outcome == JobOutcome.RENDERED)
    skipped = sum(1 for r in results if r.outcome == JobOutcome.SKIPPED)
    failed = sum(1 for r in results if r.outcome == JobOutcome.FAILED)
    click.echo(f"summary: {rendered} rendered, {skipped} skipped, {failed} failed")
    for r in results:
        if r.outcome == JobOutcome.FAILED:
            click.secho(f"  FAILED {r.video_dir.name}: {r.error}", fg="red")
    if failed:
        raise SystemExit(1)


@cli.command(name="list")
@click.argument("channel_path", type=click.Path(exists=True, file_okay=False, path_type=Path))
def list_videos(channel_path: Path) -> None:
    """List videos in a channel and their render state."""
    videos_dir = channel_path / "videos"
    if not videos_dir.exists():
        raise click.ClickException(f"no videos/ directory under {channel_path}")
    for d in sorted(videos_dir.iterdir()):
        if not d.is_dir() or not (d / "manifest.yaml").exists():
            continue
        state = load_state(d / ".state.json")
        click.echo(f"{d.name:<40} {state.status.value}")


@cli.command()
def doctor() -> None:
    """Preflight checks: ffprobe, render presets, etc."""
    failures: list[str] = []

    if shutil.which("ffprobe") is None:
        failures.append("ffprobe not found on PATH (install ffmpeg)")
    else:
        click.secho(f"OK ffprobe: {shutil.which('ffprobe')}", fg="green")

    if shutil.which("ffmpeg") is None:
        failures.append("ffmpeg not found on PATH (install ffmpeg)")
    else:
        click.secho(f"OK ffmpeg: {shutil.which('ffmpeg')}", fg="green")

    presets_dir = Path(__file__).resolve().parent.parent / "renderers" / "resolve" / "presets"
    presets = list(presets_dir.glob("*.xml")) if presets_dir.exists() else []
    if not presets:
        click.secho("WARN no render presets found in renderers/resolve/presets/", fg="yellow")
    else:
        click.secho(f"OK render presets: {[p.name for p in presets]}", fg="green")

    try:
        from obify.renderers.resolve.driver import check_scripting_paths
        check_scripting_paths()
        click.secho("OK Resolve scripting paths (Resolve.exe, fusionscript.dll, scripting modules)", fg="green")
    except Exception as e:
        click.secho(f"FAIL Resolve scripting: {e}", fg="red")
        failures.append(str(e))

    if failures:
        for f in failures:
            click.secho(f"FAIL {f}", fg="red")
        raise SystemExit(1)
