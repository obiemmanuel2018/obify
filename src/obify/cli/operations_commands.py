from __future__ import annotations

from pathlib import Path

import click

from obify.cli.root import _resolve_video_path, cli
from obify.core.operations_report import inspect_operations, write_operations_report
from obify.core.settings import Settings


@cli.group(name="ops")
def ops_cmd() -> None:
    """Inspect operational health, budgets, cache, and run history."""


@ops_cmd.command(name="report")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--generation-budget",
    "generation_budget_usd",
    type=float,
    default=None,
    help="Approved generation budget in USD for this report.",
)
@click.option("--output", "output_path", type=click.Path(dir_okay=False, path_type=Path), default=None)
@click.pass_context
def ops_report_cmd(
    ctx: click.Context,
    video_path: Path,
    generation_budget_usd: float | None,
    output_path: Path | None,
) -> None:
    """Write cache/ops/report.json and print operational risks."""
    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    report = inspect_operations(video_path, generation_budget_usd=generation_budget_usd)
    target = write_operations_report(report, output_path)

    click.secho(
        f"Ops report: {'OK' if report.ok else 'needs attention'}",
        fg="green" if report.ok else "red",
    )
    click.echo(f"stage DAG: {'current' if report.stage_ok else 'not current'}")
    if report.stage_next_command:
        click.echo(f"stage next: {report.stage_next_command}")
    for budget in report.budgets:
        if budget.within_limit is False:
            fg = "red"
        elif budget.within_limit is True:
            fg = "green"
        else:
            fg = "yellow"
        click.secho(f"budget {budget.name}: {budget.detail}", fg=fg)
    research_state = "ready" if report.research.dossier_exists else "missing"
    click.echo(f"research dossier: {research_state}")
    if report.research.estimated_total_usd is not None:
        click.echo(f"research cost: ~${report.research.estimated_total_usd:.2f}")
    for failure in report.research.failures:
        click.secho(f"research failure: {failure}", fg="red")
    click.echo("cache:")
    for area in report.cache:
        click.echo(
            f"- {area.name:<12} files={area.files:<3} "
            f"bytes={area.bytes:<6} retention={area.retention}"
        )
    if report.recent_events:
        click.echo("recent events:")
        for event in report.recent_events[-5:]:
            click.echo(f"- {event.created_at} {event.event} {event.status}")
    for issue in report.issues:
        click.secho(f"ISSUE: {issue}", fg="red")
    click.secho(f"wrote: {target}", fg="green")
    if not report.ok:
        raise SystemExit(1)
