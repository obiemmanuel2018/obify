from __future__ import annotations

from pathlib import Path

import click

from obify.cli.root import _resolve_video_path, cli
from obify.core.settings import Settings


def _parse_frames(value: str | None) -> tuple[int, ...] | None:
    if value is None or not value.strip():
        return None
    frames: list[int] = []
    for raw in value.split(","):
        item = raw.strip()
        if not item:
            continue
        try:
            frame = int(item)
        except ValueError as exc:
            raise click.BadParameter("frames must be comma-separated integers") from exc
        if frame < 0:
            raise click.BadParameter("frames must be >= 0")
        frames.append(frame)
    return tuple(frames) if frames else None


@cli.group(name="presentation")
def presentation_cmd() -> None:
    """Prepare, preview, approve, and inspect designed video composition."""


@presentation_cmd.command(name="prepare")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.pass_context
def presentation_prepare_cmd(ctx: click.Context, video_path: Path) -> None:
    """Compile inspectable presentation artifacts from pipeline output."""
    from obify.services.presentation import prepare_presentation

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    try:
        result = prepare_presentation(video_path, settings=settings)
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    click.secho(
        f"Presentation: {result.plan.template_family} / {result.plan.style_pack}",
        fg="cyan",
    )
    click.echo(f"scenes: {len(result.plan.scenes)}")
    click.echo(result.qa.summary())
    click.echo(result.variation.summary())
    for path in result.artifact_paths:
        click.secho(f"wrote: {path}", fg="green")


@presentation_cmd.command(name="preview")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--frame", type=int, default=0, show_default=True, help="Zero-based frame to render.")
@click.option("--output", "output_path", type=click.Path(dir_okay=False, path_type=Path), default=None)
@click.pass_context
def presentation_preview_cmd(
    ctx: click.Context,
    video_path: Path,
    frame: int,
    output_path: Path | None,
) -> None:
    """Export props and render one Remotion still for review."""
    from obify.services.presentation import render_presentation_preview

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    try:
        result = render_presentation_preview(
            video_path,
            settings=settings,
            frame=frame,
            output_path=output_path,
        )
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    click.secho(f"props: {result.props_path}", fg="green")
    click.secho(f"preview: {result.preview_path}", fg="green")


@presentation_cmd.command(name="review")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--frames",
    type=str,
    default=None,
    help="Comma-separated zero-based frames. Defaults to first, middle, and final frame.",
)
@click.pass_context
def presentation_review_cmd(
    ctx: click.Context,
    video_path: Path,
    frames: str | None,
) -> None:
    """Prepare presentation artifacts and render a multi-frame review sheet."""
    from obify.services.presentation import review_presentation

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    try:
        result = review_presentation(
            video_path,
            settings=settings,
            frames=_parse_frames(frames),
        )
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    click.secho(
        f"Presentation: {result.preparation.plan.template_family} / "
        f"{result.preparation.plan.style_pack}",
        fg="cyan",
    )
    click.echo(result.preparation.qa.summary())
    click.echo(result.preparation.variation.summary())
    click.secho(f"props: {result.props_path}", fg="green")
    for path in result.preview_paths:
        click.secho(f"preview: {path}", fg="green")
    click.secho(f"contact sheet: {result.contact_sheet_path}", fg="green")
    click.echo(f"approved: {'yes' if result.review.approved else 'no'}")


@presentation_cmd.command(name="approve")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--reviewer", type=str, default=None, help="Optional reviewer name.")
@click.pass_context
def presentation_approve_cmd(
    ctx: click.Context,
    video_path: Path,
    reviewer: str | None,
) -> None:
    """Approve the current presentation plan hash for hybrid rendering."""
    from obify.services.presentation import approve_presentation

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    try:
        status = approve_presentation(video_path, settings=settings, reviewer=reviewer)
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    click.secho(f"approved: {status.plan_hash}", fg="green")
    click.echo(f"wrote: {status.approval_path}")


@presentation_cmd.command(name="status")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.pass_context
def presentation_status_cmd(ctx: click.Context, video_path: Path) -> None:
    """Report whether the reviewed presentation plan is current."""
    from obify.services.presentation import inspect_presentation_status

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    try:
        status = inspect_presentation_status(video_path, settings=settings)
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    click.secho(
        f"Presentation status: {'approved' if status.approved else 'not approved'}",
        fg="green" if status.approved else "red",
    )
    click.echo(f"plan.json: {'yes' if status.plan_exists else 'no'}")
    click.echo(f"approved.json: {'yes' if status.approval_exists else 'no'}")
    if status.plan_hash:
        click.echo(f"current plan hash: {status.plan_hash}")
    if status.approved_plan_hash:
        click.echo(f"approved plan hash: {status.approved_plan_hash}")
    for issue in status.issues:
        click.secho(f"- ERROR: {issue}", fg="red")
    if not status.approved:
        raise SystemExit(1)
