from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from obify.mcp.context import load_tool_settings
from obify.mcp.responses import error, ok, to_jsonable
from obify.services.configuration import init_user_config
from obify.services import (
    approve_character_reference as approve_character_reference_service,
    build_plan,
    build_video as build_video_service,
    character_registry_path,
    compile_manifest,
    create_channel as create_channel_service,
    create_episode as create_episode_service,
    develop_script as develop_script_service,
    estimate_generation_cost as estimate_generation_cost_service,
    generate_assets as generate_assets_service,
    generate_character_references as generate_character_references_service,
    generation_result_summary,
    inspect_channel as inspect_channel_service,
    inspect_characters,
    inspect_final_production_status,
    inspect_generation_readiness,
    inspect_render_readiness,
    list_character_references as list_character_references_service,
    list_channels as list_channels_service,
    list_episodes as list_episodes_service,
    plan_characters as plan_characters_service,
    plan_generation_assets as plan_generation_assets_service,
    rename_channel as rename_channel_service,
    rename_episode as rename_episode_service,
    resolve_story_path,
    resolve_video_path,
    render_readiness_summary,
    run_quality_check,
    update_channel_metadata as update_channel_metadata_service,
    update_episode_metadata as update_episode_metadata_service,
    validate_project_script,
    write_story as write_story_service,
    write_final_production_report,
)


def initialize_config(
    *,
    config_dir: str | None = None,
    content_root: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Create user-level settings.yaml and .env template for first-run setup."""
    try:
        result = init_user_config(
            config_dir=Path(config_dir) if config_dir else None,
            content_root=Path(content_root) if content_root else None,
            force=force,
        )
        return ok(
            config_dir=result.config_dir,
            settings_path=result.settings_path,
            env_path=result.env_path,
            content_root=result.content_root,
            created=result.created,
            skipped=result.skipped,
            next_steps=[
                "Fill in provider keys in .env locally.",
                "Restart Codex or the MCP client so the Obify server reloads configuration.",
                "Run generation_readiness before paid generation.",
            ],
        )
    except Exception as exc:
        return error(exc)


def resolve_project(
    project: str,
    *,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        video_dir = resolve_video_path(Path(project), settings)
        return ok(project=project, video_dir=video_dir, exists=video_dir.exists())
    except Exception as exc:
        return error(exc)


def project_status(
    project: str,
    *,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        video_dir = resolve_video_path(Path(project), settings)
        plan_path = video_dir / "cache" / "planning" / "plan.json"
        manifest_path = video_dir / "manifest.yaml"
        status: dict[str, Any] = {
            "project": project,
            "video_dir": video_dir,
            "exists": video_dir.exists(),
            "story_exists": (video_dir / "story.md").exists(),
            "script_exists": (video_dir / "script.md").exists(),
            "plan_exists": plan_path.exists(),
            "manifest_exists": manifest_path.exists(),
            "plan_path": plan_path,
            "manifest_path": manifest_path,
        }
        return ok(status=status)
    except Exception as exc:
        return error(exc)


def list_channels(
    *,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        channels = list_channels_service(settings)
        return ok(
            content_root=settings.content_root,
            channels=channels,
            channel_count=len(channels),
        )
    except Exception as exc:
        return error(exc)


def channel_status(
    channel: str,
    *,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        return ok(channel=inspect_channel_service(channel, settings))
    except Exception as exc:
        return error(exc)


def create_channel(
    channel_slug: str,
    *,
    name: str | None = None,
    ken_burns_quality: str = "standard",
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        result = create_channel_service(
            channel_slug,
            settings=settings,
            name=name,
            ken_burns_quality=ken_burns_quality,
        )
        return ok(
            channel_dir=result.channel_dir,
            channel_config_path=result.channel_config_path,
            created_dirs=result.created_dirs,
            next_tools=["create_episode", "list_episodes"],
        )
    except Exception as exc:
        return error(exc)


def rename_channel(
    channel: str,
    new_slug: str,
    *,
    new_name: str | None = None,
    force: bool = False,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        result = rename_channel_service(
            channel,
            new_slug,
            settings=settings,
            new_name=new_name,
            force=force,
        )
        return ok(
            old_path=result.old_path,
            new_path=result.new_path,
            config_path=result.config_path,
            warnings=result.warnings,
        )
    except Exception as exc:
        return error(exc)


def update_channel_metadata(
    channel: str,
    *,
    name: str | None = None,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        result = update_channel_metadata_service(channel, settings=settings, name=name)
        return ok(path=result.path, config_path=result.config_path, updated=result.updated)
    except Exception as exc:
        return error(exc)


def list_episodes(
    channel: str,
    *,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        episodes = list_episodes_service(channel, settings)
        return ok(channel=channel, episodes=episodes, episode_count=len(episodes))
    except Exception as exc:
        return error(exc)


def create_episode(
    channel: str,
    title: str,
    *,
    episode_slug: str | None = None,
    story: str | None = None,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        result = create_episode_service(
            channel,
            title=title,
            episode_slug=episode_slug,
            story=story,
            settings=settings,
        )
        return ok(
            video_dir=result.video_dir,
            story_path=result.story_path,
            config_path=result.config_path,
            created_dirs=result.created_dirs,
            wrote_story=result.wrote_story,
            next_tools=["read_story", "develop_script", "project_status"],
        )
    except Exception as exc:
        return error(exc)


def rename_episode(
    project: str,
    new_slug: str,
    *,
    new_title: str | None = None,
    force: bool = False,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        result = rename_episode_service(
            project,
            new_slug,
            settings=settings,
            new_title=new_title,
            force=force,
        )
        return ok(
            old_path=result.old_path,
            new_path=result.new_path,
            config_path=result.config_path,
            warnings=result.warnings,
        )
    except Exception as exc:
        return error(exc)


def update_episode_metadata(
    project: str,
    *,
    title: str | None = None,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        result = update_episode_metadata_service(project, settings=settings, title=title)
        return ok(path=result.path, config_path=result.config_path, updated=result.updated)
    except Exception as exc:
        return error(exc)


def write_story(
    project: str,
    content: str,
    *,
    force: bool = False,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        result = write_story_service(project, content=content, settings=settings, force=force)
        return ok(
            video_dir=result.video_dir,
            story_path=result.story_path,
            wrote=result.wrote,
            replaced_existing=result.existed,
            next_tools=["read_story", "develop_script", "project_status"],
        )
    except Exception as exc:
        return error(exc)


def read_story(
    project: str,
    *,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        story_path = resolve_story_path(Path(project), settings)
        if not story_path.exists():
            raise FileNotFoundError(f"story not found: {story_path}")
        return ok(path=story_path, content=story_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return error(exc)


def read_script(
    project: str,
    *,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        video_dir = resolve_video_path(Path(project), settings)
        script_path = video_dir / "script.md"
        if not script_path.exists():
            raise FileNotFoundError(f"script not found: {script_path}")
        return ok(path=script_path, content=script_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return error(exc)


def develop_script(
    story: str,
    *,
    mode: str = "intelligent",
    output_path: str | None = None,
    dry_run: bool = False,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        result = develop_script_service(
            Path(story),
            settings=settings,
            mode=mode,
            output_path=Path(output_path) if output_path else None,
            dry_run=dry_run,
        )
        return ok(
            story_path=result.story_path,
            output_path=result.output_path,
            wrote=result.wrote,
            title=result.document.title or result.developed.title,
            scene_count=len(result.document.scenes),
            motion_cues=sum(1 for scene in result.document.scenes if scene.motion),
            music_cues=sum(1 for scene in result.document.scenes if scene.music),
            sfx_cues=sum(1 for scene in result.document.scenes if scene.sfx),
            warnings=[to_jsonable(issue) for issue in result.issues if issue.level == "warning"],
            fallback_message=result.fallback_message,
            rendered=result.rendered if dry_run else None,
        )
    except Exception as exc:
        return error(exc)


def validate_script(
    project: str,
    *,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        result = validate_project_script(Path(project), settings=settings)
        return ok(
            video_dir=result.video_dir,
            script_path=result.script_path,
            valid=result.ok,
            title=result.document.title,
            scene_count=len(result.document.scenes),
            issues=result.issues,
        )
    except Exception as exc:
        return error(exc)


def plan_production(
    project: str,
    *,
    output_path: str | None = None,
    dry_run: bool = False,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        result = build_plan(
            Path(project),
            settings=settings,
            output_path=Path(output_path) if output_path else None,
            dry_run=dry_run,
        )
        asset_counts = Counter()
        for scene in result.plan.scenes:
            for asset_name in ("voiceover", "still", "motion", "music", "sfx"):
                if getattr(scene, asset_name):
                    asset_counts[asset_name] += 1
        return ok(
            video_dir=result.video_dir,
            output_path=result.output_path,
            wrote=result.wrote,
            title=result.plan.title,
            slug=result.plan.slug,
            scene_count=len(result.plan.scenes),
            asset_counts=dict(asset_counts),
            plan=result.plan.to_dict() if dry_run else None,
        )
    except Exception as exc:
        return error(exc)


def compile_project_manifest(
    project: str,
    *,
    plan_path: str | None = None,
    output_path: str | None = None,
    force: bool = False,
    dry_run: bool = False,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        result = compile_manifest(
            Path(project),
            settings=settings,
            plan_path=Path(plan_path) if plan_path else None,
            output_path=Path(output_path) if output_path else None,
            force=force,
            dry_run=dry_run,
        )
        return ok(
            video_dir=result.video_dir,
            plan_path=result.plan_path,
            output_path=result.output_path,
            wrote=result.wrote,
            title=result.manifest.title,
            slug=result.manifest.slug,
            scene_count=len(result.manifest.scenes),
            manifest=result.manifest if dry_run else None,
        )
    except Exception as exc:
        return error(exc)


def character_status(
    project: str,
    *,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        report = inspect_characters(Path(project), settings=settings)
        return ok(
            video_dir=report.video_dir,
            registry_path=report.registry_path,
            ready=report.ready,
            characters=report.characters,
        )
    except Exception as exc:
        return error(exc)


def plan_characters(
    project: str,
    *,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        registry = plan_characters_service(Path(project), settings=settings)
        return ok(
            registry_path=character_registry_path(Path(project), settings=settings),
            character_count=len(registry.characters),
            characters=registry.characters,
        )
    except Exception as exc:
        return error(exc)


def list_character_references(
    project: str,
    *,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        video_dir = resolve_video_path(Path(project), settings)
        references = list_character_references_service(Path(project), settings=settings)
        return ok(video_dir=video_dir, references=references)
    except Exception as exc:
        return error(exc)


def generate_character_references(
    project: str,
    *,
    provider_override: str | None = "fal",
    force: bool = False,
    dry_run: bool = False,
    confirm_paid_generation: bool = False,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        result = generate_character_references_service(
            Path(project),
            settings=settings,
            provider_override=provider_override,
            force=force,
            dry_run=dry_run,
            confirm_paid_generation=confirm_paid_generation,
        )
        return ok(
            video_dir=result.video_dir,
            dry_run=dry_run,
            jobs=result.result.plan.jobs,
            results=result.result.run.results,
            failed=result.result.run.failed,
        )
    except Exception as exc:
        return error(exc)


def approve_character_reference(
    project: str,
    character_id: str,
    *,
    candidate_path: str | None = None,
    force: bool = False,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        video_dir = resolve_video_path(Path(project), settings)
        character = approve_character_reference_service(
            Path(project),
            character_id,
            settings=settings,
            candidate_path=Path(candidate_path) if candidate_path else None,
            force=force,
        )
        return ok(video_dir=video_dir, character=character)
    except Exception as exc:
        return error(exc)


def generation_readiness(
    project: str,
    *,
    force: bool = False,
    provider_override: str | None = None,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        result = inspect_generation_readiness(
            Path(project),
            settings=settings,
            force=force,
            provider_override=provider_override,
        )
        report = result.report
        return ok(
            video_dir=report.video_dir,
            ready=report.ok,
            asset_counts=report.asset_counts,
            status_counts=report.status_counts,
            issues=report.issues,
        )
    except Exception as exc:
        return error(exc)


def estimate_generation_cost(
    project: str,
    *,
    force: bool = False,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        result = estimate_generation_cost_service(Path(project), settings=settings, force=force)
        return ok(
            video_dir=result.video_dir,
            estimate=result.estimate,
            total_usd=result.estimate.total_usd,
            timing_mode=result.estimate.timing_mode,
        )
    except Exception as exc:
        return error(exc)


def plan_generation_assets(
    project: str,
    *,
    force: bool = False,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        result = plan_generation_assets_service(Path(project), settings=settings, force=force)
        return ok(
            video_dir=result.video_dir,
            jobs=result.plan.jobs,
            estimate=result.estimate,
            total_usd=result.estimate.total_usd,
            timing_mode=result.estimate.timing_mode,
            pending_jobs=len(result.plan.pending_jobs),
            skipped_jobs=len(result.plan.skipped_jobs),
        )
    except Exception as exc:
        return error(exc)


def generate_assets(
    project: str,
    *,
    stage: str = "all",
    force: bool = False,
    dry_run: bool = False,
    provider_override: str | None = None,
    max_cost_usd: float | None = None,
    retry_attempts: int | None = None,
    retry_delay: float | None = None,
    retry_backoff: float | None = None,
    allow_unapproved_plan: bool = False,
    confirm_paid_generation: bool = False,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        result = generate_assets_service(
            Path(project),
            settings=settings,
            stage=stage,  # type: ignore[arg-type]
            force=force,
            dry_run=dry_run,
            provider_override=provider_override,
            max_cost_usd=max_cost_usd,
            retry_attempts=retry_attempts,
            retry_delay=retry_delay,
            retry_backoff=retry_backoff,
            allow_unapproved_plan=allow_unapproved_plan,
            confirm_paid_generation=confirm_paid_generation,
        )
        return ok(
            video_dir=result.video_dir,
            stage=result.stage,
            dry_run=result.dry_run,
            estimate=result.estimate,
            total_usd=result.estimate.total_usd,
            timing_mode=result.estimate.timing_mode,
            readiness=result.readiness,
            summary=generation_result_summary(result.result),
            results=result.result.results,
            failed=result.result.failed,
        )
    except Exception as exc:
        return error(exc)


def render_readiness(
    project: str,
    *,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        result = inspect_render_readiness(Path(project), settings=settings)
        return ok(
            video_dir=result.video_dir,
            **render_readiness_summary(result.report),
        )
    except Exception as exc:
        return error(exc)


def build_video(
    project: str,
    *,
    renderer: str | None = None,
    force: bool = False,
    allow_unapproved_plan: bool = False,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        result = build_video_service(
            Path(project),
            settings=settings,
            renderer=renderer,  # type: ignore[arg-type]
            force=force,
            allow_unapproved_plan=allow_unapproved_plan,
        )
        job = result.result
        return ok(
            video_dir=result.video_dir,
            renderer=result.renderer,
            outcome=job.outcome.value,
            output_path=job.output_path,
            error=job.error,
        )
    except Exception as exc:
        return error(exc)


def quality_check(
    project: str,
    *,
    allow_stale_render: bool = False,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        result = run_quality_check(
            Path(project),
            settings=settings,
            allow_stale_render=allow_stale_render,
        )
        return ok(
            video_dir=result.video_dir,
            report_path=result.report_path,
            report=result.report.to_dict(),
        )
    except Exception as exc:
        return error(exc)


def production_status(
    project: str,
    *,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        result = inspect_final_production_status(Path(project), settings=settings)
        return ok(video_dir=result.video_dir, status=result.status.to_dict())
    except Exception as exc:
        return error(exc)


def production_report(
    project: str,
    *,
    output_path: str | None = None,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        result = write_final_production_report(
            Path(project),
            settings=settings,
            output_path=Path(output_path) if output_path else None,
        )
        return ok(
            video_dir=result.video_dir,
            report_path=result.report_path,
            status=result.status.to_dict(),
        )
    except Exception as exc:
        return error(exc)
