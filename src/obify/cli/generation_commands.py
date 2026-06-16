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
from obify.cli.plan_commands import _resolve_plan_path
from obify.cli.script_commands import _GenerationLoader, _generation_stage_from_event

@cli.group(name="manifest")
def manifest_cmd() -> None:
    """Inspect and maintain video manifests."""


@manifest_cmd.command(name="compile")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--plan",
    "plan_path",
    type=click.Path(dir_okay=False, path_type=Path),
    default=None,
    help="Plan JSON path. Defaults to cache/planning/plan.json.",
)
@click.option(
    "--output",
    "output_path",
    type=click.Path(dir_okay=False, path_type=Path),
    default=None,
    help="Manifest output path. Defaults to manifest.yaml.",
)
@click.option("--force", is_flag=True, help="Overwrite an existing manifest output.")
@click.option("--dry-run", is_flag=True, help="Validate and summarize without writing YAML.")
@click.pass_context
def manifest_compile_cmd(
    ctx: click.Context,
    video_path: Path,
    plan_path: Path | None,
    output_path: Path | None,
    force: bool,
    dry_run: bool,
) -> None:
    """Compile cache/planning/plan.json into manifest.yaml."""
    from obify.planning import (
        ManifestCompileError,
        load_plan_json,
        manifest_from_plan,
        provenance_for_plan,
    )
    from obify.planning import write_manifest_from_plan

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if not video_path.exists():
        click.secho(f"error: video folder not found: {video_path}", fg="red")
        raise SystemExit(2)

    plan_file = _resolve_plan_path(video_path, plan_path)
    manifest_file = output_path or Path("manifest.yaml")
    if not manifest_file.is_absolute():
        manifest_file = video_path / manifest_file

    if not plan_file.exists():
        click.secho(f"error: no plan JSON at {plan_file}", fg="red")
        raise SystemExit(2)
    provenance = None if dry_run else provenance_for_plan(
        plan_file,
        source_plan=_relative_to_video(plan_file, video_path),
    )
    if manifest_file.exists() and not force and not dry_run:
        click.secho(
            f"error: {manifest_file} already exists; pass --force to overwrite",
            fg="red",
        )
        raise SystemExit(2)

    try:
        plan = load_plan_json(plan_file)
        manifest = manifest_from_plan(
            plan,
            provenance=provenance,
            audio_mix_floors=settings.generation.audio_mix_floors,
        )
    except (ManifestCompileError, ValueError) as exc:
        click.secho(f"manifest compile error: {exc}", fg="red")
        raise SystemExit(1)

    click.secho(
        f"Manifest: {manifest.title} - {len(manifest.scenes)} scenes",
        fg="cyan",
    )
    click.echo(f"source plan: {plan_file}")
    if dry_run:
        click.secho("no file written; remove --dry-run to save the manifest", fg="yellow")
        return

    write_manifest_from_plan(
        plan,
        manifest_file,
        provenance=provenance,
        audio_mix_floors=settings.generation.audio_mix_floors,
    )
    click.secho(f"wrote: {manifest_file}", fg="green")


@cli.group(name="generate")
def generate_cmd() -> None:
    """Plan and create generated source assets."""


_GEN_PROVIDER_CHOICE = click.Choice(
    ["fake", "elevenlabs", "elevenlabs_music", "elevenlabs_sfx", "fal", "depthflow"],
    case_sensitive=False,
)
_RENDERER_CHOICE = click.Choice(["fake", "ffmpeg", "after_effects"], case_sensitive=False)


def _generation_provider_registry(
    settings: Settings,
    *,
    provider_override: str | None = None,
):
    from obify.generation.providers import build_provider_registry

    return build_provider_registry(
        settings,
        include_fake=provider_override == "fake",
        include_elevenlabs=provider_override in {None, "elevenlabs"},
        include_elevenlabs_music=provider_override in {None, "elevenlabs_music"},
        include_elevenlabs_sfx=provider_override in {None, "elevenlabs_sfx"},
        include_fal=provider_override in {None, "fal"},
        include_depthflow=provider_override in {None, "depthflow"},
    )


def _generation_retry_policy(
    settings: Settings,
    *,
    max_attempts: int | None = None,
    initial_delay_sec: float | None = None,
    backoff_factor: float | None = None,
):
    from obify.generation import RetryPolicy

    retry = settings.generation.retry
    return RetryPolicy(
        max_attempts=max_attempts if max_attempts is not None else retry.max_attempts,
        initial_delay_sec=(
            initial_delay_sec
            if initial_delay_sec is not None
            else retry.initial_delay_sec
        ),
        backoff_factor=backoff_factor if backoff_factor is not None else retry.backoff_factor,
    )


def _require_current_plan_for_generation(
    video_path: Path,
    *,
    allow_unapproved_plan: bool,
    dry_run: bool,
) -> None:
    if dry_run or allow_unapproved_plan:
        return
    from obify.planning import assert_manifest_from_current_plan

    assert_manifest_from_current_plan(video_path)


def _validate_retry_options(
    retry_attempts: int | None,
    retry_delay: float | None,
    retry_backoff: float | None,
) -> None:
    if retry_attempts is not None and retry_attempts < 1:
        raise click.UsageError("--retry-attempts must be at least 1")
    if retry_delay is not None and retry_delay < 0:
        raise click.UsageError("--retry-delay must be at least 0")
    if retry_backoff is not None and retry_backoff < 1:
        raise click.UsageError("--retry-backoff must be at least 1")


def _print_generation_plan(plan, video_path: Path) -> None:
    if not plan.jobs:
        click.echo("No generated assets declared.")
        return
    for job in plan.jobs:
        rel_output = _relative_to_video(job.output_path, video_path)
        provider = job.provider or "default-provider"
        model = job.model or "default-model"
        click.echo(
            f"- {job.status.value:<7} {job.asset_type.value:<9} {job.scene_id:<12} "
            f"{rel_output} ({provider}/{model})"
        )
        if job.source_path is not None:
            click.echo(f"  source: {_relative_to_video(job.source_path, video_path)}")
        timing_source = job.params.get("timing_source")
        if timing_source:
            click.echo(f"  timing: {_format_timing_mode(str(timing_source))}")
        if job.reason:
            click.echo(f"  reason: {job.reason}")


def _print_generation_cost(estimate) -> None:
    if not estimate.lines:
        click.echo("No pending generated assets.")
        return
    for line in estimate.lines:
        quantity = line.quantity if line.quantity is not None else line.count
        click.echo(
            f"- {line.asset_type.value:<9} {line.count:>3} job(s) "
            f"{line.label} {quantity:g} {line.unit_label}(s) x "
            f"${line.unit_cost_usd:.4f} = {_format_estimated_usd(line.total_usd)}"
        )
    click.echo(f"Total: {_format_estimated_usd(estimate.total_usd)}")
    if estimate.timing_mode != "not_applicable":
        click.echo(f"Timing: {_format_timing_mode(estimate.timing_mode)}")
    click.secho("Note: estimates use configured provider/model pricing and may drift.", fg="yellow")


def _format_estimated_usd(value: float) -> str:
    return f"~${value:.2f}"


def _format_timing_mode(mode: str) -> str:
    if mode == "measured_voiceover":
        return "locked to measured voiceover"
    if mode == "hint":
        return "using script/manifest duration hints"
    if mode == "mixed":
        return "mixed measured voiceover and hint-based durations"
    return mode.replace("_", " ")


@cli.group(name="characters")
def characters_cmd() -> None:
    """Sync, generate, approve, and inspect character references."""


@characters_cmd.command(name="sync")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.pass_context
def characters_sync_cmd(ctx: click.Context, video_path: Path) -> None:
    """Sync the character registry from script.md or plan.json."""
    from obify.core.characters import sync_character_registry

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    try:
        registry = sync_character_registry(video_path)
    except Exception as exc:
        click.secho(f"characters sync error: {exc}", fg="red")
        raise SystemExit(1)

    click.secho(f"Character sync: {video_path.name}", fg="cyan")
    click.echo(f"registry: {video_path / 'inputs' / 'references' / 'characters.yaml'}")
    if not registry.characters:
        click.echo("No characters declared in script.md or plan.json.")
        return
    for character in registry.characters:
        state = "approved" if character.approved else "draft"
        click.echo(f"- {character.id:<20} {state:<8} lock={character.lock_strength}")


@characters_cmd.command(name="status")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.pass_context
def characters_status_cmd(ctx: click.Context, video_path: Path) -> None:
    """Show character reference readiness for a video."""
    from obify.core.characters import inspect_character_status

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    try:
        report = inspect_character_status(video_path)
    except Exception as exc:
        click.secho(f"characters status error: {exc}", fg="red")
        raise SystemExit(1)

    color = "green" if report.ready else "red"
    click.secho(f"Character status: {video_path.name}", fg=color)
    click.echo(f"registry: {report.registry_path}")
    if not report.characters:
        click.echo("No characters declared.")
        return
    for item in report.characters:
        state = "ready" if item.ready else "blocked"
        fg = "green" if item.ready else "red"
        refs = len(item.reference_images)
        click.secho(
            f"- {state:<7} {item.id:<20} lock={item.lock_strength} refs={refs} "
            f"approved={'yes' if item.approved else 'no'}",
            fg=fg,
        )
        for missing in item.missing_reference_images:
            click.secho(f"  missing: {missing}", fg="red")
        if item.next_command:
            click.secho(f"  next: {item.next_command}", fg="yellow")
    if not report.ready:
        raise SystemExit(1)


@characters_cmd.command(name="generate")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--dry-run", is_flag=True, default=False, help="Preview character reference jobs.")
@click.option("--force", is_flag=True, help="Regenerate approved references.")
@click.option(
    "--provider",
    "provider_override",
    type=_GEN_PROVIDER_CHOICE,
    default="fal",
    show_default=True,
    help="Provider used for reference image generation.",
)
@click.option("--retry-attempts", type=int, default=None, help="Override provider retry attempts.")
@click.option("--retry-delay", type=float, default=None, help="Override initial retry delay in seconds.")
@click.option("--retry-backoff", type=float, default=None, help="Override retry backoff factor.")
@click.pass_context
def characters_generate_cmd(
    ctx: click.Context,
    video_path: Path,
    dry_run: bool,
    force: bool,
    provider_override: str | None,
    retry_attempts: int | None,
    retry_delay: float | None,
    retry_backoff: float | None,
) -> None:
    """Generate approved reference images for registered characters."""
    from obify.generation.references import build_character_references

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    try:
        _validate_retry_options(retry_attempts, retry_delay, retry_backoff)
        providers = _generation_provider_registry(settings, provider_override=provider_override)
        retry_policy = _generation_retry_policy(
            settings,
            max_attempts=retry_attempts,
            initial_delay_sec=retry_delay,
            backoff_factor=retry_backoff,
        )
        with _GenerationLoader("generating character references") as loader:
            result = build_character_references(
                video_path,
                force=force,
                dry_run=dry_run,
                providers=providers,
                provider_override=provider_override,
                retry_policy=retry_policy,
                progress_callback=loader.update,
            )
    except Exception as exc:
        click.secho(f"characters generate error: {exc}", fg="red")
        raise SystemExit(1)

    label = "Character reference dry run" if dry_run else "Character reference generation"
    click.secho(f"{label}: {video_path.name}", fg="cyan")
    if not result.run.results:
        click.echo("No characters declared.")
        return
    for item in result.run.results:
        rel_output = _relative_to_video(item.job.output_path, video_path)
        click.echo(f"- {item.status.value:<9} {item.job.scene_id:<24} {rel_output}")
        if item.error:
            click.echo(f"  error: {item.error}")
    if result.run.failed:
        raise SystemExit(1)


@characters_cmd.command(name="approve")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.argument("character_id")
@click.option(
    "--candidate",
    "candidate_path",
    type=click.Path(exists=False, dir_okay=False, path_type=Path),
    default=None,
    help="Candidate image to approve. Defaults to assets/references/characters/<id>/candidate.png.",
)
@click.pass_context
def characters_approve_cmd(
    ctx: click.Context,
    video_path: Path,
    character_id: str,
    candidate_path: Path | None,
) -> None:
    """Approve a legacy candidate reference image for one character."""
    from obify.core.characters import approve_character_reference

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    try:
        if candidate_path is not None and not candidate_path.is_absolute():
            candidate_path = video_path / candidate_path
        character = approve_character_reference(
            video_path,
            character_id,
            candidate_path=candidate_path,
        )
    except Exception as exc:
        click.secho(f"characters approve error: {exc}", fg="red")
        raise SystemExit(1)

    click.secho(f"approved character: {character.id}", fg="green")
    for image in character.reference_images:
        click.echo(f"reference: {image}")


@generate_cmd.command(name="plan")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.pass_context
def generate_plan_cmd(ctx: click.Context, video_path: Path) -> None:
    """Show generated assets that Obify would create."""
    from obify.generation import plan_generation

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if not (video_path / "manifest.yaml").exists():
        click.secho(f"error: no manifest.yaml at {video_path / 'manifest.yaml'}", fg="red")
        raise SystemExit(2)

    try:
        plan = plan_generation(video_path, include_timing_hints=True)
    except Exception as exc:
        click.secho(f"generation plan error: {exc}", fg="red")
        raise SystemExit(1)

    click.secho(f"Generation plan: {video_path.name}", fg="cyan")
    _print_generation_plan(plan, video_path)


@generate_cmd.command(name="readiness")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--force", is_flag=True, help="Treat existing outputs as pending.")
@click.option(
    "--provider",
    "provider_override",
    type=_GEN_PROVIDER_CHOICE,
    default=None,
    help="Check readiness using a provider override.",
)
@click.pass_context
def generate_readiness_cmd(
    ctx: click.Context,
    video_path: Path,
    force: bool,
    provider_override: str | None,
) -> None:
    """Check generated asset readiness before paid provider calls."""
    from obify.generation import check_generation_readiness

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if not (video_path / "manifest.yaml").exists():
        click.secho(f"error: no manifest.yaml at {video_path / 'manifest.yaml'}", fg="red")
        raise SystemExit(2)

    try:
        providers = _generation_provider_registry(settings, provider_override=provider_override)
        report = check_generation_readiness(
            video_path,
            settings=settings,
            providers=providers,
            provider_override=provider_override,
            force=force,
        )
    except Exception as exc:
        click.secho(f"generation readiness error: {exc}", fg="red")
        raise SystemExit(1)

    _print_generation_readiness(report, video_path)
    if not report.ok:
        raise SystemExit(1)


@generate_cmd.command(name="cost")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.pass_context
def generate_cost_cmd(ctx: click.Context, video_path: Path) -> None:
    """Estimate generated asset cost from the current manifest."""
    from obify.generation import estimate_plan_cost, plan_generation

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if not (video_path / "manifest.yaml").exists():
        click.secho(f"error: no manifest.yaml at {video_path / 'manifest.yaml'}", fg="red")
        raise SystemExit(2)

    try:
        estimate = estimate_plan_cost(plan_generation(video_path))
    except Exception as exc:
        click.secho(f"generation cost error: {exc}", fg="red")
        raise SystemExit(1)

    click.secho(f"Generation cost estimate: {video_path.name}", fg="cyan")
    _print_generation_cost(estimate)


@generate_cmd.command(name="report")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.pass_context
def generate_report_cmd(ctx: click.Context, video_path: Path) -> None:
    """Report provider usage from the latest generation summary."""
    from obify.generation import load_generation_usage_report

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    try:
        report = load_generation_usage_report(video_path)
    except Exception as exc:
        click.secho(f"generation report error: {exc}", fg="red")
        raise SystemExit(1)

    click.secho(f"Generation usage report: {video_path.name}", fg="cyan")
    click.echo(f"Summary: {_relative_to_video(report.summary_path, video_path)}")
    if report.run_id:
        click.echo(f"Run ID: {report.run_id}")
    if report.generated_at:
        click.echo(f"Generated at: {report.generated_at}")
    click.echo(f"Status: {'ok' if report.ok else 'failed'}")
    click.echo(f"Total jobs: {report.total_jobs}")
    click.echo(f"Estimated successful cost: {_format_estimated_usd(report.estimated_total_usd)}")
    if report.timing_mode != "not_applicable":
        click.echo(f"Timing: {_format_timing_mode(report.timing_mode)}")
    if report.counts:
        click.echo(
            "Counts: "
            + ", ".join(f"{name}={count}" for name, count in sorted(report.counts.items()))
        )
    if report.character_locks:
        click.echo("Character locks:")
        for lock in report.character_locks:
            approved = "approved" if lock.approved else "unapproved"
            characters = ", ".join(lock.characters)
            click.echo(
                f"- {lock.asset_type:<9} {lock.scene_id}: {characters} "
                f"lock={lock.lock_strength or 'unknown'} refs={lock.reference_image_count} "
                f"{approved}"
            )
    if not report.providers:
        return
    click.echo("Providers:")
    for provider in report.providers:
        click.echo(
            f"- {provider.asset_type:<9} {provider.label}: "
            f"{provider.jobs} job(s), {provider.succeeded} succeeded, "
            f"{provider.failed} failed, {_format_estimated_usd(provider.estimated_total_usd)}"
        )
        if provider.timing_mode != "not_applicable":
            click.echo(f"  timing: {_format_timing_mode(provider.timing_mode)}")


@generate_cmd.command(name="all")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--dry-run",
    is_flag=True,
    default=False,
    help="Preview generation job statuses without writing cache metadata.",
)
@click.option("--force", is_flag=True, help="Ignore existing outputs and cache metadata.")
@click.option("--scene", "scene_id", default=None, help="Generate assets required by one scene only.")
@click.option(
    "--max-cost",
    "max_cost_usd",
    type=float,
    default=None,
    help="Abort if estimated pending generation cost exceeds this USD amount.",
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
    help="Run generation even when manifest.yaml lacks current approved-plan provenance.",
)
@click.pass_context
def generate_all_cmd(
    ctx: click.Context,
    video_path: Path,
    dry_run: bool,
    force: bool,
    scene_id: str | None,
    max_cost_usd: float | None,
    provider_override: str | None,
    retry_attempts: int | None,
    retry_delay: float | None,
    retry_backoff: float | None,
    allow_unapproved_plan: bool,
) -> None:
    """Prepare generation jobs for all declared generated assets."""
    from obify.generation import generate_all_assets
    from obify.core.manifest import load_manifest
    from obify.planning import assert_manifest_from_current_plan

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if not (video_path / "manifest.yaml").exists():
        click.secho(f"error: no manifest.yaml at {video_path / 'manifest.yaml'}", fg="red")
        raise SystemExit(2)

    try:
        scene_ids = {scene_id} if scene_id else None
        if scene_id and scene_id not in {scene.id for scene in load_manifest(video_path / "manifest.yaml").scenes}:
            raise ValueError(f"unknown scene id: {scene_id!r}")
        _validate_retry_options(retry_attempts, retry_delay, retry_backoff)
        providers = _generation_provider_registry(settings, provider_override=provider_override)
        if not dry_run:
            if not allow_unapproved_plan:
                assert_manifest_from_current_plan(video_path)
            from obify.generation import check_generation_readiness

            readiness = check_generation_readiness(
                video_path,
                settings=settings,
                providers=providers,
                provider_override=provider_override,
                force=force,
                scene_ids=scene_ids,
            )
            if not readiness.ok:
                raise RuntimeError(_readiness_error_summary(readiness))
        retry_policy = _generation_retry_policy(
            settings,
            max_attempts=retry_attempts,
            initial_delay_sec=retry_delay,
            backoff_factor=retry_backoff,
        )
        with _GenerationLoader("generating assets") as loader:
            result = generate_all_assets(
                video_path,
                force=force,
                dry_run=dry_run,
                providers=providers,
                provider_override=provider_override,
                max_cost_usd=max_cost_usd,
                retry_policy=retry_policy,
                progress_callback=loader.update,
                scene_ids=scene_ids,
            )
    except Exception as exc:
        click.secho(f"generation run error: {exc}", fg="red")
        raise SystemExit(1)

    label = "Generation dry run" if dry_run else "Generation run"
    click.secho(f"{label}: {video_path.name}", fg="cyan")
    if not result.results:
        click.echo("No generated assets declared.")
        return
    for stage in result.stages:
        if not stage.run.results:
            continue
        click.echo(f"{stage.name}:")
        for item in stage.run.results:
            rel_output = _relative_to_video(item.job.output_path, video_path)
            click.echo(
                f"- {item.status.value:<7} {item.job.asset_type.value:<9} "
                f"{item.job.scene_id:<12} {rel_output}"
            )
            if item.error:
                click.echo(f"  error: {item.error}")
    if not dry_run:
        if provider_override:
            click.secho("Provider execution completed where jobs were pending.", fg="green")
        else:
            click.secho(
                "Configured provider execution completed where jobs were pending.",
                fg="green",
            )
    if result.failed:
        raise SystemExit(1)


@cli.group(name="smoke")
def smoke_cmd() -> None:
    """Run the official Obify smoke workflow."""


@cli.group(name="cache")
def cache_cmd() -> None:
    """Inspect and maintain Obify cache artifacts."""


@cache_cmd.command(name="clean")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--development", "areas", flag_value="development", multiple=True, help="Clean cache/development.")
@click.option("--editorial", "areas", flag_value="editorial", multiple=True, help="Clean cache/editorial.")
@click.option("--media", "areas", flag_value="media", multiple=True, help="Clean cache/media.")
@click.option("--planning", "areas", flag_value="planning", multiple=True, help="Clean cache/planning.")
@click.option("--generation", "areas", flag_value="generation", multiple=True, help="Clean cache/generation.")
@click.option("--research", "areas", flag_value="research", multiple=True, help="Clean cache/research.")
@click.option("--render", "areas", flag_value="render", multiple=True, help="Clean cache/render.")
@click.option("--qa", "areas", flag_value="qa", multiple=True, help="Clean cache/qa.")
@click.option("--ops", "areas", flag_value="ops", multiple=True, help="Clean cache/ops.")
@click.option("--stages", "areas", flag_value="stages", multiple=True, help="Clean cache/stages.")
@click.option("--timeline", "areas", flag_value="timeline", multiple=True, help="Clean cache/timeline.")
@click.option("--all", "all_areas", is_flag=True, help="Clean all known cache areas.")
@click.option("--dry-run", is_flag=True, help="Show what would be removed.")
@click.pass_context
def cache_clean_cmd(
    ctx: click.Context,
    video_path: Path,
    areas: tuple[str, ...],
    all_areas: bool,
    dry_run: bool,
) -> None:
    """Clean selected cache folders for one video."""
    from obify.core.cache_maintenance import clean_video_cache

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    try:
        result = clean_video_cache(
            video_path,
            areas=set(areas) if areas else None,
            all_areas=all_areas,
            dry_run=dry_run,
        )
    except Exception as exc:
        click.secho(f"cache clean error: {exc}", fg="red")
        raise SystemExit(1)

    label = "Cache clean dry run" if dry_run else "Cache clean"
    click.secho(f"{label}: {video_path.name}", fg="cyan")
    for target in result.targets:
        click.echo(f"- {_relative_to_video(target, video_path)}")
    click.echo(
        f"{'Would remove' if dry_run else 'Removed'} "
        f"{result.removed_files} file(s), {result.removed_dirs} folder(s)."
    )


@smoke_cmd.command(name="run")
@click.argument(
    "video_path",
    required=False,
    default="examples/smoke-video",
    type=click.Path(exists=False, file_okay=False, path_type=Path),
)
@click.option("--live", is_flag=True, help="Actually call paid providers and render.")
@click.option("--force", is_flag=True, help="Regenerate and re-render even if outputs exist.")
@click.option(
    "--max-cost",
    "max_cost_usd",
    type=float,
    default=2.0,
    show_default=True,
    help="Abort live smoke if estimated pending generation cost exceeds this USD amount.",
)
@click.option(
    "--renderer",
    type=_RENDERER_CHOICE,
    default=None,
    show_default=True,
    help="Renderer to use for the live smoke render.",
)
@click.pass_context
def smoke_run_cmd(
    ctx: click.Context,
    video_path: Path,
    live: bool,
    force: bool,
    max_cost_usd: float,
    renderer: str | None,
) -> None:
    """Run the official one-video smoke test.

    Without --live this is free: it only prints the generation plan, cost
    estimate, and the guarded command sequence.
    """
    from obify.core.quality import default_quality_report_path
    from obify.core.render_readiness import check_render_readiness
    from obify.generation import (
        check_generation_readiness,
        estimate_plan_cost,
        generate_all_assets,
        plan_generation,
    )

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if not (video_path / "manifest.yaml").exists():
        click.secho(f"error: no manifest.yaml at {video_path / 'manifest.yaml'}", fg="red")
        raise SystemExit(2)

    try:
        plan = plan_generation(video_path)
        estimate = estimate_plan_cost(plan)
    except Exception as exc:
        click.secho(f"smoke plan error: {exc}", fg="red")
        raise SystemExit(1)

    click.secho(f"Smoke test: {video_path}", fg="cyan")
    click.secho("Generation plan:", fg="cyan")
    _print_generation_plan(plan, video_path)
    click.secho("Cost estimate:", fg="cyan")
    _print_generation_cost(estimate)

    if not live:
        click.secho("Dry run only. No provider calls, files, or renders were created.", fg="yellow")
        click.echo("Live command:")
        click.echo(f"obify smoke run {video_path} --live --force --max-cost {max_cost_usd:g}")
        click.echo("Equivalent manual sequence:")
        click.echo(f"obify generate readiness {video_path}")
        click.echo(f"obify generate cost {video_path}")
        click.echo(f"obify generate all {video_path} --force --max-cost {max_cost_usd:g}")
        click.echo(f"obify render readiness {video_path}")
        click.echo(f"obify build {video_path} --force")
        click.echo(f"obify qa {video_path}")
        return

    try:
        providers = _generation_provider_registry(settings)
        readiness = check_generation_readiness(
            video_path,
            settings=settings,
            providers=providers,
            force=force,
        )
        _print_generation_readiness(readiness, video_path)
        if not readiness.ok:
            raise RuntimeError(_readiness_error_summary(readiness))

        with _GenerationLoader("running smoke generation") as loader:
            generation = generate_all_assets(
                video_path,
                force=force,
                providers=providers,
                max_cost_usd=max_cost_usd,
                retry_policy=_generation_retry_policy(settings),
                progress_callback=loader.update,
            )
        if generation.failed:
            raise RuntimeError("one or more smoke generation jobs failed")

        render_report = check_render_readiness(video_path, settings=settings)
        _print_render_readiness(render_report, video_path)
        if not render_report.ok:
            raise RuntimeError("smoke render readiness failed")

        renderer_name = renderer or settings.renderer.default
        renderer_kwargs = {
            "ffmpeg_exe": settings.ffmpeg.exe,
            "ffmpeg_temp_dir": settings.ffmpeg.temp_dir,
        }
        selected_renderer = _select_renderer(renderer_name, **renderer_kwargs)
        result = run_videos(
            [video_path],
            renderer=selected_renderer,
            force=force,
            settings=settings,
        )[0]
        if result.outcome != JobOutcome.RENDERED:
            raise RuntimeError(result.error or f"smoke render outcome: {result.outcome.value}")
    except Exception as exc:
        click.secho(f"smoke error: {exc}", fg="red")
        raise SystemExit(1)

    click.secho(f"smoke rendered: {result.output_path}", fg="green")
    click.secho(f"qa report: {default_quality_report_path(video_path)}", fg="cyan")


@cli.group(name="render")
def render_cmd() -> None:
    """Inspect render readiness before building final MP4s."""


@render_cmd.command(name="readiness")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--renderer",
    type=_RENDERER_CHOICE,
    default=None,
    help="Include renderer-specific readiness checks.",
)
@click.pass_context
def render_readiness_cmd(ctx: click.Context, video_path: Path, renderer: str | None) -> None:
    """Check whether a video can be rendered safely."""
    from obify.services.rendering import inspect_render_readiness

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    result = inspect_render_readiness(video_path, settings=settings, renderer=renderer)
    report = result.report
    _print_render_readiness(report, video_path)
    if not report.ok:
        raise SystemExit(1)


@generate_cmd.command(name="voiceover")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--dry-run",
    is_flag=True,
    default=False,
    help="Preview voiceover generation jobs without writing cache metadata.",
)
@click.option("--force", is_flag=True, help="Regenerate even if voiceover outputs exist.")
@click.option(
    "--provider",
    "provider_override",
    type=_GEN_PROVIDER_CHOICE,
    default=None,
    help="Execute voiceover generation with a provider override.",
)
@click.option("--retry-attempts", type=int, default=None, help="Override provider retry attempts.")
@click.option("--retry-delay", type=float, default=None, help="Override initial retry delay in seconds.")
@click.option("--retry-backoff", type=float, default=None, help="Override retry backoff factor.")
@click.option(
    "--allow-unapproved-plan",
    is_flag=True,
    help="Run voiceover generation even when manifest.yaml lacks current approved-plan provenance.",
)
@click.pass_context
def generate_voiceover_cmd(
    ctx: click.Context,
    video_path: Path,
    dry_run: bool,
    force: bool,
    provider_override: str | None,
    retry_attempts: int | None,
    retry_delay: float | None,
    retry_backoff: float | None,
    allow_unapproved_plan: bool,
) -> None:
    """Generate declared voiceover assets."""
    from obify.generation.voiceover import build_voiceovers

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if not (video_path / "manifest.yaml").exists():
        click.secho(f"error: no manifest.yaml at {video_path / 'manifest.yaml'}", fg="red")
        raise SystemExit(2)

    try:
        _require_current_plan_for_generation(
            video_path,
            allow_unapproved_plan=allow_unapproved_plan,
            dry_run=dry_run,
        )
        _validate_retry_options(retry_attempts, retry_delay, retry_backoff)
        providers = _generation_provider_registry(settings, provider_override=provider_override)
        retry_policy = _generation_retry_policy(
            settings,
            max_attempts=retry_attempts,
            initial_delay_sec=retry_delay,
            backoff_factor=retry_backoff,
        )
        with _GenerationLoader("generating voiceovers") as loader:
            result = build_voiceovers(
                video_path,
                force=force,
                dry_run=dry_run,
                providers=providers,
                provider_override=provider_override,
                retry_policy=retry_policy,
                progress_callback=loader.update,
            )
    except Exception as exc:
        click.secho(f"voiceover generation error: {exc}", fg="red")
        raise SystemExit(1)

    label = "Voiceover generation dry run" if dry_run else "Voiceover generation"
    click.secho(f"{label}: {video_path.name}", fg="cyan")
    if not result.run.results:
        click.echo("No generated voiceovers declared.")
        return
    for item in result.run.results:
        rel_output = _relative_to_video(item.job.output_path, video_path)
        click.echo(f"- {item.status.value:<9} {item.job.scene_id:<12} {rel_output}")
        if item.error:
            click.echo(f"  error: {item.error}")
    if result.run.failed:
        raise SystemExit(1)


@generate_cmd.command(name="stills")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--dry-run",
    is_flag=True,
    default=False,
    help="Preview still generation jobs without writing cache metadata.",
)
@click.option("--force", is_flag=True, help="Regenerate even if still outputs exist.")
@click.option(
    "--provider",
    "provider_override",
    type=_GEN_PROVIDER_CHOICE,
    default=None,
    help="Execute still generation with a provider override.",
)
@click.option("--retry-attempts", type=int, default=None, help="Override provider retry attempts.")
@click.option("--retry-delay", type=float, default=None, help="Override initial retry delay in seconds.")
@click.option("--retry-backoff", type=float, default=None, help="Override retry backoff factor.")
@click.option(
    "--allow-unapproved-plan",
    is_flag=True,
    help="Run still generation even when manifest.yaml lacks current approved-plan provenance.",
)
@click.pass_context
def generate_stills_cmd(
    ctx: click.Context,
    video_path: Path,
    dry_run: bool,
    force: bool,
    provider_override: str | None,
    retry_attempts: int | None,
    retry_delay: float | None,
    retry_backoff: float | None,
    allow_unapproved_plan: bool,
) -> None:
    """Generate declared still image assets."""
    from obify.generation.stills import build_stills

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if not (video_path / "manifest.yaml").exists():
        click.secho(f"error: no manifest.yaml at {video_path / 'manifest.yaml'}", fg="red")
        raise SystemExit(2)

    try:
        _require_current_plan_for_generation(
            video_path,
            allow_unapproved_plan=allow_unapproved_plan,
            dry_run=dry_run,
        )
        _validate_retry_options(retry_attempts, retry_delay, retry_backoff)
        providers = _generation_provider_registry(settings, provider_override=provider_override)
        retry_policy = _generation_retry_policy(
            settings,
            max_attempts=retry_attempts,
            initial_delay_sec=retry_delay,
            backoff_factor=retry_backoff,
        )
        with _GenerationLoader("generating stills") as loader:
            result = build_stills(
                video_path,
                force=force,
                dry_run=dry_run,
                providers=providers,
                provider_override=provider_override,
                retry_policy=retry_policy,
                progress_callback=loader.update,
            )
    except Exception as exc:
        click.secho(f"still generation error: {exc}", fg="red")
        raise SystemExit(1)

    label = "Still generation dry run" if dry_run else "Still generation"
    click.secho(f"{label}: {video_path.name}", fg="cyan")
    if not result.run.results:
        click.echo("No generated stills declared.")
        return
    for item in result.run.results:
        rel_output = _relative_to_video(item.job.output_path, video_path)
        click.echo(f"- {item.status.value:<9} {item.job.scene_id:<12} {rel_output}")
        if item.error:
            click.echo(f"  error: {item.error}")
    if result.run.failed:
        raise SystemExit(1)


@generate_cmd.command(name="motion")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--dry-run",
    is_flag=True,
    default=False,
    help="Preview motion generation jobs without writing cache metadata.",
)
@click.option("--force", is_flag=True, help="Regenerate even if motion outputs exist.")
@click.option(
    "--provider",
    "provider_override",
    type=_GEN_PROVIDER_CHOICE,
    default=None,
    help="Execute motion generation with a provider override.",
)
@click.option("--retry-attempts", type=int, default=None, help="Override provider retry attempts.")
@click.option("--retry-delay", type=float, default=None, help="Override initial retry delay in seconds.")
@click.option("--retry-backoff", type=float, default=None, help="Override retry backoff factor.")
@click.option(
    "--allow-unapproved-plan",
    is_flag=True,
    help="Run motion generation even when manifest.yaml lacks current approved-plan provenance.",
)
@click.pass_context
def generate_motion_cmd(
    ctx: click.Context,
    video_path: Path,
    dry_run: bool,
    force: bool,
    provider_override: str | None,
    retry_attempts: int | None,
    retry_delay: float | None,
    retry_backoff: float | None,
    allow_unapproved_plan: bool,
) -> None:
    """Generate declared motion video assets."""
    from obify.generation.motion import build_motion

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if not (video_path / "manifest.yaml").exists():
        click.secho(f"error: no manifest.yaml at {video_path / 'manifest.yaml'}", fg="red")
        raise SystemExit(2)

    try:
        _require_current_plan_for_generation(
            video_path,
            allow_unapproved_plan=allow_unapproved_plan,
            dry_run=dry_run,
        )
        _validate_retry_options(retry_attempts, retry_delay, retry_backoff)
        providers = _generation_provider_registry(settings, provider_override=provider_override)
        retry_policy = _generation_retry_policy(
            settings,
            max_attempts=retry_attempts,
            initial_delay_sec=retry_delay,
            backoff_factor=retry_backoff,
        )
        with _GenerationLoader("generating motion") as loader:
            result = build_motion(
                video_path,
                force=force,
                dry_run=dry_run,
                providers=providers,
                provider_override=provider_override,
                retry_policy=retry_policy,
                progress_callback=loader.update,
            )
    except Exception as exc:
        click.secho(f"motion generation error: {exc}", fg="red")
        raise SystemExit(1)

    label = "Motion generation dry run" if dry_run else "Motion generation"
    click.secho(f"{label}: {video_path.name}", fg="cyan")
    if not result.run.results:
        click.echo("No generated motion declared.")
        return
    for item in result.run.results:
        rel_output = _relative_to_video(item.job.output_path, video_path)
        click.echo(f"- {item.status.value:<9} {item.job.scene_id:<12} {rel_output}")
        if item.error:
            click.echo(f"  error: {item.error}")
    if result.run.failed:
        raise SystemExit(1)


@generate_cmd.command(name="video")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--dry-run",
    is_flag=True,
    default=False,
    help="Preview video generation jobs without writing cache metadata.",
)
@click.option("--force", is_flag=True, help="Regenerate even if video outputs exist.")
@click.option(
    "--provider",
    "provider_override",
    type=_GEN_PROVIDER_CHOICE,
    default=None,
    help="Execute video generation with a provider override.",
)
@click.option("--retry-attempts", type=int, default=None, help="Override provider retry attempts.")
@click.option("--retry-delay", type=float, default=None, help="Override initial retry delay in seconds.")
@click.option("--retry-backoff", type=float, default=None, help="Override retry backoff factor.")
@click.option(
    "--allow-unapproved-plan",
    is_flag=True,
    help="Run video generation even when manifest.yaml lacks current approved-plan provenance.",
)
@click.pass_context
def generate_video_cmd(
    ctx: click.Context,
    video_path: Path,
    dry_run: bool,
    force: bool,
    provider_override: str | None,
    retry_attempts: int | None,
    retry_delay: float | None,
    retry_backoff: float | None,
    allow_unapproved_plan: bool,
) -> None:
    """Generate declared video assets."""
    from obify.generation.video import build_video

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if not (video_path / "manifest.yaml").exists():
        click.secho(f"error: no manifest.yaml at {video_path / 'manifest.yaml'}", fg="red")
        raise SystemExit(2)

    try:
        _require_current_plan_for_generation(
            video_path,
            allow_unapproved_plan=allow_unapproved_plan,
            dry_run=dry_run,
        )
        _validate_retry_options(retry_attempts, retry_delay, retry_backoff)
        providers = _generation_provider_registry(settings, provider_override=provider_override)
        retry_policy = _generation_retry_policy(
            settings,
            max_attempts=retry_attempts,
            initial_delay_sec=retry_delay,
            backoff_factor=retry_backoff,
        )
        with _GenerationLoader("generating video") as loader:
            result = build_video(
                video_path,
                force=force,
                dry_run=dry_run,
                providers=providers,
                provider_override=provider_override,
                retry_policy=retry_policy,
                progress_callback=loader.update,
            )
    except Exception as exc:
        click.secho(f"video generation error: {exc}", fg="red")
        raise SystemExit(1)

    label = "Video generation dry run" if dry_run else "Video generation"
    click.secho(f"{label}: {video_path.name}", fg="cyan")
    if not result.run.results:
        click.echo("No generated video declared.")
        return
    for item in result.run.results:
        rel_output = _relative_to_video(item.job.output_path, video_path)
        click.echo(f"- {item.status.value:<9} {item.job.scene_id:<12} {rel_output}")
        if item.error:
            click.echo(f"  error: {item.error}")
    if result.run.failed:
        raise SystemExit(1)


@generate_cmd.command(name="music")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--dry-run",
    is_flag=True,
    default=False,
    help="Preview music generation jobs without writing cache metadata.",
)
@click.option("--force", is_flag=True, help="Regenerate even if music outputs exist.")
@click.option(
    "--provider",
    "provider_override",
    type=_GEN_PROVIDER_CHOICE,
    default=None,
    help="Execute music generation with a provider override.",
)
@click.option("--retry-attempts", type=int, default=None, help="Override provider retry attempts.")
@click.option("--retry-delay", type=float, default=None, help="Override initial retry delay in seconds.")
@click.option("--retry-backoff", type=float, default=None, help="Override retry backoff factor.")
@click.option(
    "--allow-unapproved-plan",
    is_flag=True,
    help="Run music generation even when manifest.yaml lacks current approved-plan provenance.",
)
@click.pass_context
def generate_music_cmd(
    ctx: click.Context,
    video_path: Path,
    dry_run: bool,
    force: bool,
    provider_override: str | None,
    retry_attempts: int | None,
    retry_delay: float | None,
    retry_backoff: float | None,
    allow_unapproved_plan: bool,
) -> None:
    """Generate declared music assets."""
    from obify.generation.music import build_music

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if not (video_path / "manifest.yaml").exists():
        click.secho(f"error: no manifest.yaml at {video_path / 'manifest.yaml'}", fg="red")
        raise SystemExit(2)

    try:
        _require_current_plan_for_generation(
            video_path,
            allow_unapproved_plan=allow_unapproved_plan,
            dry_run=dry_run,
        )
        _validate_retry_options(retry_attempts, retry_delay, retry_backoff)
        providers = _generation_provider_registry(settings, provider_override=provider_override)
        retry_policy = _generation_retry_policy(
            settings,
            max_attempts=retry_attempts,
            initial_delay_sec=retry_delay,
            backoff_factor=retry_backoff,
        )
        with _GenerationLoader("generating music") as loader:
            result = build_music(
                video_path,
                force=force,
                dry_run=dry_run,
                providers=providers,
                provider_override=provider_override,
                retry_policy=retry_policy,
                progress_callback=loader.update,
            )
    except Exception as exc:
        click.secho(f"music generation error: {exc}", fg="red")
        raise SystemExit(1)

    label = "Music generation dry run" if dry_run else "Music generation"
    click.secho(f"{label}: {video_path.name}", fg="cyan")
    if not result.run.results:
        click.echo("No generated music declared.")
        return
    for item in result.run.results:
        rel_output = _relative_to_video(item.job.output_path, video_path)
        click.echo(f"- {item.status.value:<9} {item.job.scene_id:<12} {rel_output}")
        if item.error:
            click.echo(f"  error: {item.error}")
    if result.run.failed:
        raise SystemExit(1)


@generate_cmd.command(name="sfx")
@click.argument("video_path", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--dry-run",
    is_flag=True,
    default=False,
    help="Preview sound effect generation jobs without writing cache metadata.",
)
@click.option("--force", is_flag=True, help="Regenerate even if sound effect outputs exist.")
@click.option(
    "--provider",
    "provider_override",
    type=_GEN_PROVIDER_CHOICE,
    default=None,
    help="Execute sound effect generation with a provider override.",
)
@click.option("--retry-attempts", type=int, default=None, help="Override provider retry attempts.")
@click.option("--retry-delay", type=float, default=None, help="Override initial retry delay in seconds.")
@click.option("--retry-backoff", type=float, default=None, help="Override retry backoff factor.")
@click.option(
    "--allow-unapproved-plan",
    is_flag=True,
    help="Run sound effect generation even when manifest.yaml lacks current approved-plan provenance.",
)
@click.pass_context
def generate_sfx_cmd(
    ctx: click.Context,
    video_path: Path,
    dry_run: bool,
    force: bool,
    provider_override: str | None,
    retry_attempts: int | None,
    retry_delay: float | None,
    retry_backoff: float | None,
    allow_unapproved_plan: bool,
) -> None:
    """Generate declared sound effect assets."""
    from obify.generation.sfx import build_sound_effects

    settings: Settings = ctx.obj["settings"]
    video_path = _resolve_video_path(video_path, settings)
    if not (video_path / "manifest.yaml").exists():
        click.secho(f"error: no manifest.yaml at {video_path / 'manifest.yaml'}", fg="red")
        raise SystemExit(2)

    try:
        _require_current_plan_for_generation(
            video_path,
            allow_unapproved_plan=allow_unapproved_plan,
            dry_run=dry_run,
        )
        _validate_retry_options(retry_attempts, retry_delay, retry_backoff)
        providers = _generation_provider_registry(settings, provider_override=provider_override)
        retry_policy = _generation_retry_policy(
            settings,
            max_attempts=retry_attempts,
            initial_delay_sec=retry_delay,
            backoff_factor=retry_backoff,
        )
        with _GenerationLoader("generating sound effects") as loader:
            result = build_sound_effects(
                video_path,
                force=force,
                dry_run=dry_run,
                providers=providers,
                provider_override=provider_override,
                retry_policy=retry_policy,
                progress_callback=loader.update,
            )
    except Exception as exc:
        click.secho(f"sound effect generation error: {exc}", fg="red")
        raise SystemExit(1)

    label = "Sound effect generation dry run" if dry_run else "Sound effect generation"
    click.secho(f"{label}: {video_path.name}", fg="cyan")
    if not result.run.results:
        click.echo("No generated sound effects declared.")
        return
    for item in result.run.results:
        rel_output = _relative_to_video(item.job.output_path, video_path)
        click.echo(f"- {item.status.value:<9} {item.job.scene_id:<12} {rel_output}")
        if item.error:
            click.echo(f"  error: {item.error}")
    if result.run.failed:
        raise SystemExit(1)


def _relative_to_video(path: Path, video_dir: Path) -> str:
    try:
        return path.resolve().relative_to(video_dir.resolve()).as_posix()
    except ValueError:
        return str(path)


def _print_generation_readiness(report, video_dir: Path) -> None:
    color = "green" if report.ok else "red"
    click.secho(f"Generation readiness: {video_dir.name}", fg=color)
    if not report.plan.jobs:
        click.echo("No generated assets declared.")
        return
    click.echo(
        "Assets: "
        + ", ".join(f"{kind}={count}" for kind, count in report.asset_counts.items())
    )
    click.echo(
        "Statuses: "
        + ", ".join(f"{status}={count}" for status, count in report.status_counts.items())
    )
    if report.issues:
        click.echo("Issues:")
        for issue in report.issues:
            fg = "red" if issue.level == "error" else "yellow"
            prefix = issue.level.upper()
            scope = ""
            if issue.asset_type and issue.scene_id:
                scope = f" {issue.asset_type.value}/{issue.scene_id}:"
            click.secho(f"- {prefix}{scope} {issue.message}", fg=fg)
    if report.ok:
        click.secho("OK: generation is ready", fg="green")


def _readiness_error_summary(report) -> str:
    first = report.errors[0].message if report.errors else "unknown readiness error"
    count = len(report.errors)
    suffix = "" if count == 1 else f" and {count - 1} more error(s)"
    return f"generation readiness failed: {first}{suffix}. Run `obify generate readiness`."


def _print_render_readiness(report, video_dir: Path) -> None:
    color = "green" if report.ok else "red"
    click.secho(f"Render readiness: {video_dir.name}", fg=color)
    if report.scene_list is None:
        click.echo("Scenes: 0")
    else:
        click.echo(
            f"Scenes: {len(report.scene_list.scenes)}, "
            f"duration={report.scene_list.total_duration_sec:.2f}s"
        )
        if report.output_path is not None:
            click.echo(f"Output: {_relative_to_video(report.output_path, video_dir)}")
    if report.issues:
        click.echo("Issues:")
        for issue in report.issues:
            fg = "red" if issue.level == "error" else "yellow"
            scope = f" {issue.scene_id}:" if issue.scene_id else ""
            click.secho(f"- {issue.level.upper()}{scope} {issue.message}", fg=fg)
    if report.ok:
        click.secho("OK: render is ready", fg="green")


def _select_renderer(
    name: str,
    *,
    ffmpeg_exe: str | None = None,
    ffmpeg_temp_dir: Path | None = None,
    after_effects_app_exe: str | None = None,
    after_effects_aerender_exe: str | None = None,
    after_effects_templates_dir: Path | None = None,
    after_effects_content_root: Path | None = None,
    after_effects_template: str | None = None,
    after_effects_render_mode: str | None = None,
    after_effects_allow_title_fallback: bool = True,
    after_effects_optional_overlay_passes: bool = False,
    after_effects_ffmpeg_exe: str | None = None,
    after_effects_ffmpeg_temp_dir: Path | None = None,
    after_effects_require_smoke_render: bool = False,
):
    normalized = name.lower()
    if normalized == "fake":
        return FakeRenderer()
    if normalized == "ffmpeg":
        from obify.renderers.ffmpeg.renderer import FFmpegRenderer
        return FFmpegRenderer(ffmpeg_exe=ffmpeg_exe, temp_dir=ffmpeg_temp_dir)
    if normalized == "after_effects":
        from obify.renderers.after_effects.renderer import AfterEffectsRenderer

        return AfterEffectsRenderer(
            app_exe=after_effects_app_exe,
            aerender_exe=after_effects_aerender_exe,
            templates_dir=after_effects_templates_dir,
            content_root=after_effects_content_root,
            template=after_effects_template,
            render_mode=after_effects_render_mode,
            allow_title_fallback=after_effects_allow_title_fallback,
            optional_overlay_passes=after_effects_optional_overlay_passes,
            ffmpeg_exe=after_effects_ffmpeg_exe,
            ffmpeg_temp_dir=after_effects_ffmpeg_temp_dir,
            require_smoke_render=after_effects_require_smoke_render,
        )
    raise click.UsageError(f"unknown renderer: {name!r}")


_KEN_BURNS_QUALITY_CHOICE = click.Choice(["standard", "premium"], case_sensitive=False)


def _ensure_slug(value: str, *, label: str) -> str:
    import re
    if not re.match(r"^[a-z0-9][a-z0-9-]*$", value):
        raise click.UsageError(f"{label} must be lowercase-kebab-case, got {value!r}")
    return value


def _title_from_slug(slug: str) -> str:
    return " ".join(part.capitalize() for part in slug.split("-") if part)


def _write_yaml_new(path: Path, data: dict) -> None:
    if path.exists():
        raise click.ClickException(f"already exists: {path}")
    path.write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )

