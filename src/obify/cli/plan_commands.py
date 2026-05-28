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

@cli.command(
    name="plan",
    context_settings={"ignore_unknown_options": True, "allow_extra_args": True},
)
@click.argument("args", nargs=-1, type=click.UNPROCESSED)
@click.pass_context
def plan_cmd(
    ctx: click.Context,
    args: tuple[str, ...],
) -> None:
    """Create a production plan from script.md."""
    if not args:
        raise click.UsageError("missing video path")
    if args[0] == "inspect":
        if len(args) < 2:
            raise click.UsageError("missing video path")
        plan_path = _parse_plan_path_args(list(args[2:]), default=None)
        _run_plan_inspect(ctx, Path(args[1]), plan_path)
        return
    if args[0] == "status":
        if len(args) < 2:
            raise click.UsageError("missing video path")
        if len(args) > 2:
            raise click.UsageError(f"unknown plan status option: {args[2]}")
        _run_plan_status(ctx, Path(args[1]))
        return
    if args[0] == "smoke":
        video_path = _parse_plan_smoke_args(list(args[1:]))
        _run_plan_smoke(ctx, video_path)
        return
    if args[0] == "readiness":
        if len(args) < 2:
            raise click.UsageError("missing video path")
        if len(args) > 2:
            raise click.UsageError(f"unknown plan readiness option: {args[2]}")
        _run_plan_readiness(ctx, Path(args[1]))
        return
    video_path = Path(args[0])
    output_path, dry_run = _merge_plan_extra_args(
        list(args[1:]),
        output_path=None,
        dry_run=False,
    )
    _run_plan(ctx, video_path, output_path, dry_run)


def _run_plan_readiness(
    ctx: click.Context,
    video_path: Path,
) -> None:
    """Check whether script.md can be planned."""
    from obify.planning import (
        PlanningError,
        build_planning_context,
    )
    from obify.planning.script import ScriptParseError

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    issues: list[tuple[str, str]] = []

    click.secho(f"Planning readiness: {video_path.name}", fg="cyan")
    if not video_path.exists():
        click.secho(f"ERROR: video folder not found: {video_path}", fg="red")
        raise SystemExit(2)

    try:
        build_planning_context(video_path)
    except (PlanningError, ScriptParseError, ValueError) as exc:
        issues.append(("error", str(exc)))
    else:
        click.secho("OK: script is ready", fg="green")
        click.secho("OK: project config loaded", fg="green")

    click.secho("OK: script planner is local and requires no agent", fg="green")
    for level, message in issues:
        fg = "red" if level == "error" else "yellow"
        click.secho(f"{level.upper()}: {message}", fg=fg)
    if any(level == "error" for level, _ in issues):
        raise SystemExit(1)


def _run_plan_inspect(
    ctx: click.Context,
    video_path: Path,
    plan_path: Path | None,
) -> None:
    from obify.planning import inspect_plan

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    target = _resolve_plan_path(video_path, plan_path)
    if not target.exists():
        click.secho(f"error: no plan JSON at {target}", fg="red")
        raise SystemExit(2)
    try:
        report = inspect_plan(target)
    except Exception as exc:
        click.secho(f"plan inspect error: {exc}", fg="red")
        raise SystemExit(1)

    color = "green" if report.ok else "red"
    plan = report.plan
    click.secho(f"Plan inspect: {plan.title} - {len(plan.scenes)} scenes", fg=color)
    click.echo(f"slug: {plan.slug}")
    click.echo(f"plan hash: {report.plan_hash}")
    if report.total_duration_sec is not None:
        click.echo(f"duration: {report.total_duration_sec:g}s")
    click.echo("assets:")
    for kind, count in report.asset_counts.items():
        click.echo(f"- {kind}: {count}")
    if report.providers:
        click.echo("providers:")
        for provider, count in sorted(report.providers.items()):
            click.echo(f"- {provider}: {count}")
    if report.models:
        click.echo("models:")
        for model, count in sorted(report.models.items()):
            click.echo(f"- {model}: {count}")
    if report.issues:
        click.echo("issues:")
        for issue in report.issues:
            fg = "red" if issue.level == "error" else "yellow"
            scene = f"{issue.scene_id}: " if issue.scene_id else ""
            click.secho(f"- {issue.level.upper()}: {scene}{issue.message}", fg=fg)
    else:
        click.secho("OK: plan is ready for manifest compile", fg="green")
    if not report.ok:
        raise SystemExit(1)


def _run_plan_status(ctx: click.Context, video_path: Path) -> None:
    from obify.planning import inspect_plan_status

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    status = inspect_plan_status(video_path)
    color = "green" if status.ok_for_generation else "red"
    click.secho(f"Plan status: {video_path.name}", fg=color)
    click.echo(f"script.md: {'yes' if status.script_exists else 'no'}")
    click.echo(f"plan.json: {'yes' if status.plan_exists else 'no'}")
    click.echo(f"manifest.yaml: {'yes' if status.manifest_exists else 'no'}")
    click.echo(f"manifest provenance: {'yes' if status.manifest_has_provenance else 'no'}")
    if status.current_plan_hash:
        click.echo(f"current plan hash: {status.current_plan_hash}")
    if status.manifest_plan_hash:
        click.echo(f"manifest plan hash: {status.manifest_plan_hash}")
    if status.issues:
        click.echo("issues:")
        for issue in status.issues:
            fg = "red" if issue.level == "error" else "yellow"
            click.secho(f"- {issue.level.upper()}: {issue.message}", fg=fg)
    if status.ok_for_generation:
        click.secho("OK: manifest is ready for generation", fg="green")
        return
    click.echo("next:")
    if not status.plan_exists:
        click.echo(f"obify plan {video_path}")
    click.echo(f"obify manifest compile {video_path} --force")
    raise SystemExit(1)


def _run_plan_smoke(ctx: click.Context, video_path: Path) -> None:
    from obify.planning import (
        PlanningError,
        build_planning_context,
        build_production_plan,
        write_plan_json,
    )
    from obify.planning.script import ScriptParseError

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if not video_path.exists():
        click.secho(f"error: video folder not found: {video_path}", fg="red")
        raise SystemExit(2)

    click.secho(f"Planning smoke: {video_path}", fg="cyan")
    try:
        build_planning_context(video_path)
    except (PlanningError, ScriptParseError, ValueError) as exc:
        click.secho(f"planning smoke error: {exc}", fg="red")
        raise SystemExit(1)

    try:
        plan = build_production_plan(video_path, planning_settings=settings.planning)
    except (PlanningError, ScriptParseError, ValueError) as exc:
        click.secho(f"planning smoke error: {exc}", fg="red")
        raise SystemExit(1)

    target = video_path / "cache" / "planning" / "plan.json"
    write_plan_json(plan, target)
    click.secho(f"Plan smoke: {plan.title} - {len(plan.scenes)} scenes", fg="green")
    click.secho(f"wrote: {target}", fg="green")


def _parse_plan_smoke_args(args: list[str]) -> Path:
    video_path = Path("examples/script-first-video")
    remaining = list(args)
    while remaining:
        token = remaining.pop(0)
        if token.startswith("--"):
            raise click.UsageError(f"unknown plan smoke option: {token}")
        video_path = Path(token)
    return video_path


def _parse_plan_path_args(args: list[str], *, default: Path | None) -> Path | None:
    plan_path = default
    remaining = list(args)
    while remaining:
        token = remaining.pop(0)
        if token == "--plan":
            if not remaining:
                raise click.UsageError("--plan requires an argument")
            plan_path = Path(remaining.pop(0))
            continue
        raise click.UsageError(f"unknown plan option: {token}")
    return plan_path


def _run_plan(
    ctx: click.Context,
    video_path: Path,
    output_path: Path | None,
    dry_run: bool,
) -> None:
    from obify.planning import PlanningError, build_production_plan, write_plan_json
    from obify.planning.script import ScriptParseError

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if not video_path.exists():
        click.secho(f"error: video folder not found: {video_path}", fg="red")
        raise SystemExit(2)
    try:
        plan = build_production_plan(
            video_path,
            planning_settings=settings.planning,
        )
    except (PlanningError, ScriptParseError, ValueError) as exc:
        click.secho(f"planning error: {exc}", fg="red")
        raise SystemExit(1)

    click.secho(
        f"Production plan: {plan.title} - {len(plan.scenes)} scenes",
        fg="cyan",
    )
    for scene in plan.scenes:
        assets = ["voiceover"]
        if scene.still:
            assets.append("still")
        if scene.motion:
            assets.append("motion")
        if scene.music:
            assets.append("music")
        if scene.sfx:
            assets.append("sfx")
        duration = f", duration={scene.duration}" if scene.duration else ""
        click.echo(f"- {scene.id}: {scene.title}{duration} ({', '.join(assets)})")

    if dry_run:
        click.secho("no file written; remove --dry-run to save the plan", fg="yellow")
        return

    target = _resolve_plan_path(video_path, output_path)
    write_plan_json(plan, target)
    click.secho(f"wrote: {target}", fg="green")


def _resolve_plan_path(video_path: Path, plan_path: Path | None) -> Path:
    if plan_path is None:
        return video_path / "cache" / "planning" / "plan.json"
    target = plan_path
    if not target.is_absolute():
        target = video_path / target
    return target


def _merge_plan_extra_args(
    args: list[str],
    *,
    output_path: Path | None,
    dry_run: bool,
) -> tuple[Path | None, bool]:
    remaining = list(args)
    while remaining:
        token = remaining.pop(0)
        if token == "--dry-run":
            dry_run = True
        elif token == "--output":
            if not remaining:
                raise click.UsageError("--output requires a path")
            output_path = Path(remaining.pop(0))
        else:
            raise click.UsageError(f"unknown plan option: {token}")
    return output_path, dry_run
