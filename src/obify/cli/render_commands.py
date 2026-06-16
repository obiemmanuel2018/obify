from __future__ import annotations

import shutil
import inspect
import time
from dataclasses import replace
from pathlib import Path

import click
import yaml
from rich.console import Console

from obify.cli.progress import BatchProgress, BuildProgress
from obify.core.assembler import assemble, assemble_scene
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

from obify.cli.generation_commands import (
    _GEN_PROVIDER_CHOICE,
    _RENDERER_CHOICE,
    _format_estimated_usd,
    _generation_provider_registry,
    _generation_retry_policy,
    _print_render_readiness,
    _require_current_plan_for_generation,
    _select_renderer,
    _validate_retry_options,
)

@cli.command()
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--force", is_flag=True, help="Re-render even if state says done.")
@click.option("--scene", "scene_id", default=None, help="Render one scene through the production pipeline.")
@click.option("--renderer", type=_RENDERER_CHOICE, default=None,
              show_default=True, help="Renderer to use (default from settings or 'ffmpeg').")
@click.pass_context
def build(
    ctx: click.Context,
    video_path: Path,
    force: bool,
    scene_id: str | None,
    renderer: str | None,
) -> None:
    """Render a single video."""
    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if not (video_path / "manifest.yaml").exists():
        click.secho(f"error: no manifest.yaml at {video_path / 'manifest.yaml'}", fg="red")
        raise SystemExit(2)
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
    r = _select_renderer(name, **renderer_kwargs)

    bp = BuildProgress(video_name=video_path.name)
    if scene_id is not None:
        from obify.renderers.base import RenderRequest

        try:
            scoped = assemble_scene(
                video_path / "manifest.yaml",
                scene_id,
                settings=settings,
                status_cb=bp.set_status,
            )
            output_path = video_path / "cache" / "build" / "scenes" / f"{scene_id}.mp4"
            request = RenderRequest(
                scene_list=scoped,
                output_path=output_path,
                video_dir=video_path,
                scope_id=scene_id,
            )
            with bp as rp:
                bp.set_status(f"rendering scene {scene_id}")
                if "progress_cb" in inspect.signature(r.render).parameters:
                    r.render(request, progress_cb=rp.update)
                else:
                    r.render(request)
        except Exception as exc:
            click.secho(f"failed: {exc}", fg="red")
            raise SystemExit(1)
        click.secho(f"rendered scene: {output_path}", fg="green")
        return

    with bp as rp:
        results = run_videos(
            [video_path],
            renderer=r,
            force=force,
            progress=lambda _vname: _NullCM(rp),
            settings=settings,
            status_cb=bp.set_status,
        )
    result = results[0]
    if result.outcome == JobOutcome.RENDERED:
        click.secho(f"rendered: {result.output_path}", fg="green")
    elif result.outcome == JobOutcome.SKIPPED:
        click.secho(f"skipped (already done): {video_path}", fg="yellow")
    else:
        click.secho(f"failed: {result.error}", fg="red")
        raise SystemExit(1)

@cli.command()
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--allow-stale-render",
    is_flag=True,
    help="Run QA even when cache/render/summary.json is missing or stale.",
)
@click.pass_context
def qa(ctx: click.Context, video_path: Path, allow_stale_render: bool) -> None:
    """Inspect the rendered MP4 against the manifest's YouTube-ready basics."""
    from obify.core.quality import (
        create_quality_preview_artifacts,
        default_quality_preview_dir,
        default_quality_report_path,
        inspect_output,
        refresh_creative_feedback,
        write_quality_report,
    )
    from obify.core.render_summary import (
        assert_render_summary_current,
        load_render_summary,
        production_metadata_from_render_summary,
    )

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    manifest = video_path / "manifest.yaml"
    if not manifest.exists():
        click.secho(f"error: no manifest.yaml at {manifest}", fg="red")
        raise SystemExit(2)
    try:
        if allow_stale_render:
            try:
                render_summary = load_render_summary(video_path)
            except Exception:
                render_summary = {}
        else:
            render_summary = assert_render_summary_current(video_path)
        scene_list = assemble(manifest, settings=settings)
        output_path = video_path / "output" / f"{scene_list.slug}.mp4"
        report = inspect_output(output_path, scene_list)
        preview = dict(report.preview or {})
        preview["artifacts"] = create_quality_preview_artifacts(
            output_path,
            scene_list,
            default_quality_preview_dir(video_path),
        )
        report = type(report)(
            output_path=report.output_path,
            checks=report.checks,
            expected_duration_sec=report.expected_duration_sec,
            actual_duration_sec=report.actual_duration_sec,
            production=(
                production_metadata_from_render_summary(render_summary)
                if render_summary
                else None
            ),
            preview=preview,
            creative=report.creative,
        )
        report = refresh_creative_feedback(report, scene_list)
        report_path = write_quality_report(report, default_quality_report_path(video_path))
    except Exception as e:
        click.secho(f"qa error: {e}", fg="red")
        raise SystemExit(1)

    color = "green" if report.ok else "red"
    click.secho(f"QA {report.summary()}: {report.output_path}", fg=color)
    for check in report.checks:
        mark = "OK" if check.ok else ("WARN" if check.severity == "warning" else "FAIL")
        fg = "green" if check.ok else ("yellow" if check.severity == "warning" else "red")
        click.secho(f"{mark:<4} {check.name:<14} {check.detail}", fg=fg)
    click.secho(f"report: {report_path}", fg="cyan")
    if report.creative:
        click.secho(report.creative["summary"], fg="cyan")
        for suggestion in report.creative.get("suggestions", [])[:3]:
            click.echo(f"- {suggestion['priority']}: {suggestion['title']}")
    if not report.ok:
        raise SystemExit(1)


@cli.group(name="production")
def production_cmd() -> None:
    """Inspect final production readiness and release reports."""


@production_cmd.command(name="status")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.pass_context
def production_status_cmd(ctx: click.Context, video_path: Path) -> None:
    """Check whether one video is ready to publish."""
    from obify.core.production_status import inspect_production_status

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    status = inspect_production_status(video_path)
    color = "green" if status.ok else "red"
    click.secho(f"Production status: {video_path.name}", fg=color)
    for check in status.checks:
        mark = "OK" if check.ok else "BLOCKED"
        fg = "green" if check.ok else "red"
        click.secho(f"{mark:<7} {check.name:<20} {check.detail}", fg=fg)
    if status.next_command:
        click.secho(f"next: {status.next_command}", fg="yellow")
    if not status.ok:
        raise SystemExit(1)


@production_cmd.command(name="report")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.pass_context
def production_report_cmd(ctx: click.Context, video_path: Path) -> None:
    """Write a consolidated production readiness report."""
    from obify.core.production_status import (
        inspect_production_status,
        write_production_report,
    )

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    status = inspect_production_status(video_path)
    report_path = write_production_report(status)
    color = "green" if status.ok else "red"
    click.secho(f"production report: {report_path}", fg=color)
    if status.next_command:
        click.secho(f"next: {status.next_command}", fg="yellow")
    if not status.ok:
        raise SystemExit(1)


@cli.command()
@click.argument("channel_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--force", is_flag=True)
@click.option("--renderer", type=_RENDERER_CHOICE, default=None, show_default=True)
@click.option("--fail-fast", is_flag=True)
@click.option(
    "--allow-unapproved-plan",
    is_flag=True,
    help="Render channel videos even when manifests lack current approved-plan provenance.",
)
@click.pass_context
def batch(ctx: click.Context, channel_path: Path, force: bool,
          renderer: str | None, fail_fast: bool, allow_unapproved_plan: bool) -> None:
    """Render every video in a channel."""
    settings: Settings = ctx.obj["settings"]
    channel_path = _resolve_channel_path(channel_path, settings)
    videos_dir = channel_path / "videos"
    if not videos_dir.exists():
        raise click.ClickException(f"no videos/ directory under {channel_path}")
    video_dirs = sorted(d for d in videos_dir.iterdir()
                         if d.is_dir() and (d / "manifest.yaml").exists())
    if not video_dirs:
        click.secho("no videos found", fg="yellow")
        return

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
    r = _select_renderer(name, **renderer_kwargs)

    with BatchProgress(total_videos=len(video_dirs)) as bp:
        results = run_videos(
            video_dirs,
            renderer=r,
            force=force,
            fail_fast=fail_fast,
            progress=bp.start_video,
            on_video_done=bp.video_done,
            settings=settings,
            status_cb=bp.set_status,
            require_approved_plan=not allow_unapproved_plan,
        )
    failed = sum(1 for res in results if res.outcome == JobOutcome.FAILED)
    for res in results:
        if res.outcome == JobOutcome.FAILED:
            click.secho(f"  FAILED {res.video_dir.name}: {res.error}", fg="red")
    if failed:
        raise SystemExit(1)


@cli.command(name="batch-generate")
@click.argument("channel_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--dry-run", is_flag=True, default=False)
@click.option("--force", is_flag=True)
@click.option("--fail-fast", is_flag=True)
@click.option(
    "--max-cost",
    "max_cost_usd",
    type=float,
    default=None,
    help="Abort if estimated pending batch generation cost exceeds this USD amount.",
)
@click.option(
    "--provider",
    "provider_override",
    type=_GEN_PROVIDER_CHOICE,
    default=None,
    help="Execute generation with a provider override.",
)
@click.option("--retry-attempts", type=int, default=None, help="Override provider retry attempts.")
@click.option("--retry-delay", type=float, default=None, help="Override initial retry delay in seconds.")
@click.option("--retry-backoff", type=float, default=None, help="Override retry backoff factor.")
@click.option(
    "--allow-unapproved-plan",
    is_flag=True,
    help="Run batch generation even when manifests lack current approved-plan provenance.",
)
@click.pass_context
def batch_generate(
    ctx: click.Context,
    channel_path: Path,
    dry_run: bool,
    force: bool,
    fail_fast: bool,
    max_cost_usd: float | None,
    provider_override: str | None,
    retry_attempts: int | None,
    retry_delay: float | None,
    retry_backoff: float | None,
    allow_unapproved_plan: bool,
) -> None:
    """Generate declared source assets for every video in a channel."""
    from obify.generation import generate_channel_assets

    settings: Settings = ctx.obj["settings"]
    channel_path = _resolve_channel_path(channel_path, settings)
    try:
        _validate_retry_options(retry_attempts, retry_delay, retry_backoff)
        providers = _generation_provider_registry(settings, provider_override=provider_override)
        retry_policy = _generation_retry_policy(
            settings,
            max_attempts=retry_attempts,
            initial_delay_sec=retry_delay,
            backoff_factor=retry_backoff,
        )
        result = generate_channel_assets(
            channel_path,
            force=force,
            dry_run=dry_run,
            providers=providers,
            provider_override=provider_override,
            max_cost_usd=max_cost_usd,
            fail_fast=fail_fast,
            retry_policy=retry_policy,
            require_approved_plan=not allow_unapproved_plan,
        )
    except Exception as exc:
        click.secho(f"batch generation error: {exc}", fg="red")
        raise SystemExit(1)

    label = "Batch generation dry run" if dry_run else "Batch generation"
    click.secho(f"{label}: {channel_path.name}", fg="cyan")
    if not result.items:
        click.echo("No videos found.")
        return
    click.echo(f"Estimated pending cost: {_format_estimated_usd(result.estimate.total_usd)}")
    for item in result.items:
        if item.error:
            click.secho(f"- failed   {item.video_dir.name}: {item.error}", fg="red")
            continue
        assert item.result is not None
        status = "ok" if item.result.ok else "failed"
        total = len(item.result.results)
        failed = len(item.result.failed)
        fg = "green" if item.result.ok else "red"
        click.secho(
            f"- {status:<7} {item.video_dir.name}: {total} job(s), {failed} failed",
            fg=fg,
        )
    if result.failed:
        raise SystemExit(1)


@cli.command(name="list")
@click.argument("channel_path", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.pass_context
def list_videos(ctx: click.Context, channel_path: Path) -> None:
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
@click.pass_context
def doctor(ctx: click.Context) -> None:
    """Preflight checks: ffprobe, ffmpeg."""
    settings: Settings = ctx.obj["settings"]
    ffmpeg_path = settings.ffmpeg.exe or shutil.which("ffmpeg")
    ffprobe_path = shutil.which("ffprobe")
    failures: list[str] = []

    if ffprobe_path is None:
        failures.append("ffprobe not found on PATH (install ffmpeg)")
    else:
        click.secho(f"OK ffprobe: {ffprobe_path}", fg="green")

    if ffmpeg_path is None:
        failures.append("ffmpeg not found on PATH (install ffmpeg or set ffmpeg.exe in settings)")
    elif settings.ffmpeg.exe and not Path(ffmpeg_path).exists():
        failures.append(f"ffmpeg.exe in settings points at non-existent path: {ffmpeg_path}")
    else:
        click.secho(f"OK ffmpeg: {ffmpeg_path}", fg="green")

    if failures:
        for f in failures:
            click.secho(f"FAIL {f}", fg="red")
        raise SystemExit(1)


@cli.command()
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--model", default="small.en", show_default=True,
              help="Whisper model: tiny, base, small, medium, large (or .en variants for English-only)")
@click.option("--force", is_flag=True, help="Re-transcribe even if cached.")
@click.pass_context
def transcribe(ctx: click.Context, video_path: Path, model: str, force: bool) -> None:
    """Transcribe all voiceovers for a video. Caches results next to each MP3."""
    from obify.core.transcription import transcribe as transcribe_audio
    settings = ctx.obj["settings"]
    resolved = _resolve_video_path(video_path, settings)
    vo_dir = resolved / "assets" / "voiceover"
    if not vo_dir.exists():
        raise click.ClickException(f"no assets/voiceover/ under {resolved}")
    mp3s = sorted(vo_dir.glob("*.mp3"))
    if not mp3s:
        click.secho("no voiceover MP3s found", fg="yellow")
        return
    for mp3 in mp3s:
        click.echo(f"transcribing {mp3.name} ...", nl=False)
        result = transcribe_audio(mp3, model_name=model, force=force)
        click.echo(f" {len(result.words)} words")
