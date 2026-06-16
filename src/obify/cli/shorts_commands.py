from __future__ import annotations

from pathlib import Path

import click

from obify.cli.generation_commands import _RENDERER_CHOICE, _select_renderer
from obify.cli.progress import BuildProgress
from obify.cli.root import _NullCM, _resolve_video_path, cli
from obify.core.settings import Settings
from obify.orchestration.queue import JobOutcome, run_videos
from obify.shorts.manifest_builder import compile_shorts
from obify.shorts.package import package_shorts
from obify.shorts.planner import DEFAULT_MAX_DURATION_SEC, DEFAULT_SHORT_COUNT, plan_shorts
from obify.shorts.qa import qa_shorts


@cli.group(name="shorts")
def shorts_cmd() -> None:
    """Plan, compile, render, QA, and package YouTube Shorts derivatives."""


@shorts_cmd.command(name="plan")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--count", type=int, default=DEFAULT_SHORT_COUNT, show_default=True)
@click.option("--max-duration", "max_duration_sec", type=float, default=DEFAULT_MAX_DURATION_SEC, show_default=True)
@click.option(
    "--strategy",
    type=click.Choice(["deterministic", "ai"], case_sensitive=False),
    default="deterministic",
    show_default=True,
    help="Candidate strategy. AI uses the configured planning provider for editorial ranking.",
)
@click.option("--force", is_flag=True, help="Overwrite an existing shorts plan.")
@click.pass_context
def shorts_plan_cmd(
    ctx: click.Context,
    video_path: Path,
    count: int,
    max_duration_sec: float,
    strategy: str,
    force: bool,
) -> None:
    """Create candidate Shorts windows from a source episode."""
    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    try:
        provider = None
        if strategy.lower() == "ai":
            from obify.planning.development.providers.factory import build_story_development_provider

            provider = build_story_development_provider(settings.planning)
        result = plan_shorts(
            video_path,
            settings=settings,
            count=count,
            max_duration_sec=max_duration_sec,
            strategy=strategy.lower(),  # type: ignore[arg-type]
            ai_provider=provider,
            force=force,
        )
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    click.secho(f"Shorts plan ready: {len(result.plan.candidates)} candidate(s)", fg="green")
    click.echo(f"strategy: {result.plan.strategy}")
    click.echo(f"json: {result.json_path}")
    click.echo(f"markdown: {result.markdown_path}")
    for candidate in result.plan.candidates:
        click.echo(
            f"- {candidate.id}: {candidate.duration_sec:g}s, "
            f"score {candidate.score.total}, scenes {', '.join(candidate.source_scenes)}"
        )


@shorts_cmd.command(name="compile")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--selected", multiple=True, help="Compile only these short ids.")
@click.option("--force", is_flag=True, help="Overwrite existing short manifests.")
@click.pass_context
def shorts_compile_cmd(
    ctx: click.Context,
    video_path: Path,
    selected: tuple[str, ...],
    force: bool,
) -> None:
    """Write renderable vertical manifests for selected Shorts."""
    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    try:
        result = compile_shorts(video_path, selected=list(selected) or None, force=force)
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    click.secho(f"Compiled {len(result.outputs)} short manifest(s)", fg="green")
    for item in result.outputs:
        click.echo(f"- {item.candidate.id}: {item.manifest_path}")


@shorts_cmd.command(name="build")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--selected", multiple=True, help="Build only these short ids.")
@click.option("--renderer", type=_RENDERER_CHOICE, default=None, help="Renderer to use.")
@click.option("--force", is_flag=True, help="Re-render even if state says done.")
@click.pass_context
def shorts_build_cmd(
    ctx: click.Context,
    video_path: Path,
    selected: tuple[str, ...],
    renderer: str | None,
    force: bool,
) -> None:
    """Render selected compiled Shorts."""
    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    try:
        short_dirs = _compiled_short_dirs(video_path, list(selected) or None)
        name = renderer or settings.renderer.default
        renderer_kwargs = {
            "ffmpeg_exe": settings.ffmpeg.exe,
            "ffmpeg_temp_dir": settings.ffmpeg.temp_dir,
            "after_effects_app_exe": settings.after_effects.app_exe,
            "after_effects_aerender_exe": settings.after_effects.aerender_exe,
            "after_effects_templates_dir": settings.after_effects.templates_dir,
            "after_effects_content_root": settings.content_root,
            "after_effects_template": settings.after_effects.template,
            "after_effects_render_mode": settings.after_effects.render_mode,
            "after_effects_allow_title_fallback": settings.after_effects.allow_title_fallback,
            "after_effects_optional_overlay_passes": settings.after_effects.optional_overlay_passes,
            "after_effects_ffmpeg_exe": settings.ffmpeg.exe,
            "after_effects_ffmpeg_temp_dir": settings.ffmpeg.temp_dir,
            "after_effects_require_smoke_render": settings.after_effects.require_smoke_render,
        }
        selected_renderer = _select_renderer(name, **renderer_kwargs)
        progress = BuildProgress(video_name=f"{video_path.name} shorts")
        with progress as rp:
            results = run_videos(
                short_dirs,
                renderer=selected_renderer,
                force=force,
                progress=lambda _vname: _NullCM(rp),
                settings=settings,
                status_cb=progress.set_status,
            )
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    failed = [result for result in results if result.outcome == JobOutcome.FAILED]
    for result in results:
        color = "green" if result.outcome == JobOutcome.RENDERED else ("yellow" if result.outcome == JobOutcome.SKIPPED else "red")
        detail = result.output_path if result.output_path is not None else result.error
        click.secho(f"{result.video_dir.name}: {result.outcome.value} {detail}", fg=color)
    if failed:
        raise SystemExit(1)


@shorts_cmd.command(name="qa")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--selected", multiple=True, help="QA only these short ids.")
@click.pass_context
def shorts_qa_cmd(ctx: click.Context, video_path: Path, selected: tuple[str, ...]) -> None:
    """Run Shorts-specific QA gates."""
    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    try:
        result = qa_shorts(video_path, settings=settings, selected=list(selected) or None)
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    click.secho(
        f"Shorts QA: {'OK' if result.ok else 'FAILED'} "
        f"({len(result.errors)} error(s), {len(result.issues) - len(result.errors)} warning(s))",
        fg="green" if result.ok else "red",
    )
    click.echo(f"report: {result.report_path}")
    for issue in result.issues:
        click.echo(f"{issue.level.upper()}: {issue.short_id}: {issue.message}")
    if not result.ok:
        raise SystemExit(1)


@shorts_cmd.command(name="package")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--selected", multiple=True, help="Package only these short ids.")
@click.option("--force", is_flag=True, help="Overwrite existing short packages.")
@click.pass_context
def shorts_package_cmd(
    ctx: click.Context,
    video_path: Path,
    selected: tuple[str, ...],
    force: bool,
) -> None:
    """Write YouTube Shorts title, description, hashtags, and checklist files."""
    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    try:
        result = package_shorts(video_path, selected=list(selected) or None, force=force)
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    click.secho(f"Packaged {len(result.packages)} short(s)", fg="green")
    for package in result.packages:
        click.echo(f"- {package.short_id}: {package.package_markdown_path}")


@shorts_cmd.command(name="create")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--count", type=int, default=DEFAULT_SHORT_COUNT, show_default=True)
@click.option("--max-duration", "max_duration_sec", type=float, default=DEFAULT_MAX_DURATION_SEC, show_default=True)
@click.option(
    "--strategy",
    type=click.Choice(["deterministic", "ai"], case_sensitive=False),
    default="deterministic",
    show_default=True,
    help="Candidate strategy. AI uses the configured planning provider for editorial ranking.",
)
@click.option("--selected", multiple=True, help="After planning, build/package only these short ids.")
@click.option("--renderer", type=_RENDERER_CHOICE, default=None, help="Renderer to use.")
@click.option("--force", is_flag=True, help="Overwrite plans/manifests/packages and re-render.")
@click.option("--skip-build", is_flag=True, help="Only plan and compile/package metadata.")
@click.option("--skip-package", is_flag=True, help="Do not write upload metadata.")
@click.pass_context
def shorts_create_cmd(
    ctx: click.Context,
    video_path: Path,
    count: int,
    max_duration_sec: float,
    strategy: str,
    selected: tuple[str, ...],
    renderer: str | None,
    force: bool,
    skip_build: bool,
    skip_package: bool,
) -> None:
    """Run the full Shorts workflow."""
    ctx.invoke(
        shorts_plan_cmd,
        video_path=video_path,
        count=count,
        max_duration_sec=max_duration_sec,
        strategy=strategy,
        force=force,
    )
    ctx.invoke(shorts_compile_cmd, video_path=video_path, selected=selected, force=force)
    if not skip_build:
        ctx.invoke(shorts_build_cmd, video_path=video_path, selected=selected, renderer=renderer, force=force)
        ctx.invoke(shorts_qa_cmd, video_path=video_path, selected=selected)
    if not skip_package:
        ctx.invoke(shorts_package_cmd, video_path=video_path, selected=selected, force=force)


def _compiled_short_dirs(video_path: Path, selected: list[str] | None) -> list[Path]:
    root = video_path / "shorts"
    if selected:
        dirs = [root / short_id for short_id in selected]
    else:
        dirs = sorted(path for path in root.iterdir() if path.is_dir()) if root.exists() else []
    missing = [path for path in dirs if not (path / "manifest.yaml").exists()]
    if missing:
        names = ", ".join(path.name for path in missing)
        raise click.ClickException(f"missing compiled short manifest(s): {names}")
    if not dirs:
        raise click.ClickException("no compiled shorts found; run `obify shorts compile` first")
    return dirs
