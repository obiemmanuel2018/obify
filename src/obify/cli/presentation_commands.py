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


def _parse_frame_range(value: str | None) -> tuple[int, int] | None:
    if value is None or not value.strip():
        return None
    parts = [part.strip() for part in value.split("-", 1)]
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise click.BadParameter("clip frames must use START-END")
    try:
        start = int(parts[0])
        end = int(parts[1])
    except ValueError as exc:
        raise click.BadParameter("clip frames must use integer START-END") from exc
    if start < 0 or end < start:
        raise click.BadParameter("clip frames must be an inclusive non-negative range")
    return (start, end)


def _presentation_status(message: str) -> None:
    click.secho(f"[presentation] {message}", fg="cyan")


@cli.group(name="presentation")
def presentation_cmd() -> None:
    """Prepare, preview, and inspect designed video composition."""


@presentation_cmd.group(name="kit")
def presentation_kit_cmd() -> None:
    """Inspect and sync Remotion kit contracts with Obify catalogs."""


@presentation_kit_cmd.command(name="sync")
@click.option("--write", is_flag=True, help="Write safe catalog/profile updates declared by kit contracts.")
@click.option(
    "--skip-registry-export",
    is_flag=True,
    help="Use the existing generated registry contract without running npm.",
)
@click.option("--contract", "contract_path", type=click.Path(dir_okay=False, path_type=Path), default=None)
@click.option("--catalog-root", type=click.Path(file_okay=False, path_type=Path), default=None)
@click.option("--profile-root", type=click.Path(file_okay=False, path_type=Path), default=None)
def presentation_kit_sync_cmd(
    write: bool,
    skip_registry_export: bool,
    contract_path: Path | None,
    catalog_root: Path | None,
    profile_root: Path | None,
) -> None:
    """Align Obify catalogs/profiles from Remotion kit sync metadata."""
    from obify.presentation.kit_sync import sync_remotion_kits

    try:
        result = sync_remotion_kits(
            write=write,
            run_registry_export=not skip_registry_export,
            contract_path=contract_path,
            catalog_root=catalog_root,
            profile_catalog_root=profile_root,
        )
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    click.secho("Presentation kit sync", fg="cyan")
    click.echo(f"registry export: {'yes' if result.registry_exported else 'skipped'}")
    click.echo(f"checked patterns: {result.checked_patterns}")
    for change in result.catalog_changes:
        click.secho(f"catalog: {change}", fg="green" if write else "yellow")
    for change in result.profile_changes:
        click.secho(f"profile: {change}", fg="green" if write else "yellow")
    for path in result.wrote_paths:
        click.secho(f"wrote: {path}", fg="green")
    for warning in result.warnings:
        click.secho(f"warning: {warning}", fg="yellow")
    if not result.changed and not result.warnings:
        click.secho("all kit contracts are aligned", fg="green")
    elif result.changed and not write:
        click.echo("run with --write to apply declared sync updates")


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
            status_cb=_presentation_status,
        )
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    click.secho(f"props: {result.props_path}", fg="green")
    click.secho(f"public dir: {result.public_dir}", fg="green")
    click.secho(f"preview: {result.preview_path}", fg="green")


@presentation_cmd.command(name="review")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--frames",
    type=str,
    default=None,
    help="Comma-separated zero-based frames. Defaults to contract-informed review frames.",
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
            status_cb=_presentation_status,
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
    click.secho(f"public dir: {result.public_dir}", fg="green")
    for path in result.preview_paths:
        click.secho(f"preview: {path}", fg="green")
    click.secho(f"contact sheet: {result.contact_sheet_path}", fg="green")
    click.echo(f"prepared: {'yes' if result.review.ready else 'no'}")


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
        f"Presentation status: {status.readiness}",
        fg="green" if status.ready else "red",
    )
    click.echo(f"plan.json: {'yes' if status.plan_exists else 'no'}")
    click.echo(f"contract.json: {'yes' if status.contract_exists else 'no'}")
    click.echo(f"review.html: {'yes' if status.review_sheet_exists else 'no'}")
    click.echo(f"contact-sheet.html: {'yes' if status.contact_sheet_exists else 'no'}")
    if status.qa_errors or status.qa_warnings:
        click.echo(f"qa: {status.qa_errors} error(s), {status.qa_warnings} warning(s)")
    if status.plan_hash:
        click.echo(f"current plan hash: {status.plan_hash}")
    if status.review_sheet_exists and status.review_sheet_path is not None:
        click.secho(f"review sheet: {status.review_sheet_path}", fg="green")
    if status.contact_sheet_exists and status.contact_sheet_path is not None:
        click.secho(f"contact sheet: {status.contact_sheet_path}", fg="green")
    for issue in status.issues:
        click.secho(f"- ERROR: {issue}", fg="red")
    for warning in status.warnings:
        click.secho(f"- WARN: {warning}", fg="yellow")
    if not status.ready:
        raise SystemExit(1)


@presentation_cmd.command(name="qa")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--frames",
    type=str,
    default=None,
    help="Comma-separated zero-based still frames. Defaults to contract-informed review frames.",
)
@click.option(
    "--clip-frames",
    type=str,
    default=None,
    help="Inclusive preview clip frame range, for example 900-1120. Defaults to the strongest timed overlay window.",
)
@click.option("--no-clip", is_flag=True, help="Skip the short Remotion MP4 preview clip.")
@click.pass_context
def presentation_qa_cmd(
    ctx: click.Context,
    video_path: Path,
    frames: str | None,
    clip_frames: str | None,
    no_clip: bool,
) -> None:
    """Prepare, render, and package presentation QA artifacts."""
    from obify.services.presentation import qa_presentation

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    try:
        result = qa_presentation(
            video_path,
            settings=settings,
            frames=_parse_frames(frames),
            clip_frames=_parse_frame_range(clip_frames),
            render_clip=not no_clip,
            status_cb=_presentation_status,
        )
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    click.secho(
        f"Presentation QA: {result.preparation.plan.template_family} / "
        f"{result.preparation.plan.style_pack}",
        fg="cyan",
    )
    click.echo(result.preparation.qa.summary())
    click.echo(result.preparation.variation.summary())
    click.secho(f"props: {result.props_path}", fg="green")
    click.secho(f"public dir: {result.public_dir}", fg="green")
    for path in result.preview_paths:
        click.secho(f"preview: {path}", fg="green")
    if result.preview_clip_path is not None:
        click.secho(f"preview clip: {result.preview_clip_path}", fg="green")
    click.secho(f"contact sheet: {result.contact_sheet_path}", fg="green")
    click.secho(f"summary: {result.summary_path}", fg="green")
    click.echo(f"prepared: {'yes' if result.review.ready else 'no'}")


@presentation_cmd.command(name="refresh-contract")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.pass_context
def presentation_refresh_contract_cmd(ctx: click.Context, video_path: Path) -> None:
    """Rebuild contract.json from the prepared presentation plan."""
    from obify.services.presentation import refresh_presentation_contract

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    try:
        result = refresh_presentation_contract(video_path, settings=settings)
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    click.secho(
        f"Presentation contract: {result.contract.content_mode} / "
        f"{result.contract.format_profile}",
        fg="cyan",
    )
    click.secho(f"wrote: {result.contract_path}", fg="green")
