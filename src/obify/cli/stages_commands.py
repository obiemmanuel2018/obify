from __future__ import annotations

from pathlib import Path

import click

from obify.cli.root import _resolve_video_path, cli
from obify.core.settings import Settings
from obify.core.stages import inspect_stage_dag, write_stage_dag_report


@cli.group(name="stages")
def stages_cmd() -> None:
    """Inspect cached pipeline stages and dependency freshness."""


@stages_cmd.command(name="status")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.pass_context
def stages_status_cmd(ctx: click.Context, video_path: Path) -> None:
    """Print the stage DAG status for a video folder."""
    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    report = inspect_stage_dag(video_path)
    _print_stage_report(report, write=False)
    if not report.ok:
        raise SystemExit(1)


@stages_cmd.command(name="report")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--output", "output_path", type=click.Path(dir_okay=False, path_type=Path), default=None)
@click.pass_context
def stages_report_cmd(ctx: click.Context, video_path: Path, output_path: Path | None) -> None:
    """Write cache/stages/status.json and print a compact summary."""
    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    report = inspect_stage_dag(video_path)
    target = write_stage_dag_report(report, output_path)
    _print_stage_report(report, write=True)
    click.secho(f"wrote: {target}", fg="green")
    if not report.ok:
        raise SystemExit(1)


def _print_stage_report(report, *, write: bool) -> None:
    del write
    click.secho(
        f"Stage DAG: {'ready' if report.ok else 'needs work'}",
        fg="green" if report.ok else "red",
    )
    for stage in report.stages:
        if stage.ready:
            state = "OK"
            fg = "green"
        elif not stage.exists:
            state = "MISSING"
            fg = "red"
        else:
            state = "STALE"
            fg = "yellow"
        click.secho(f"{state:<8} {stage.id}", fg=fg)
        for path in stage.missing_outputs:
            click.echo(f"  missing output: {path}")
        for path in stage.stale_dependencies:
            click.echo(f"  stale dependency: {path}")
    if report.next_command:
        click.echo("next:")
        click.echo(report.next_command)
