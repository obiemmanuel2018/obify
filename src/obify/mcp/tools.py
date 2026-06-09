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
    plan_generation_assets as plan_generation_assets_service,
    rename_channel as rename_channel_service,
    rename_episode as rename_episode_service,
    resolve_story_path,
    resolve_video_path,
    render_readiness_summary,
    run_quality_check,
    sync_characters as sync_characters_service,
    update_channel_metadata as update_channel_metadata_service,
    update_episode_metadata as update_episode_metadata_service,
    validate_project_script,
    write_story as write_story_service,
    write_final_production_report,
    build_project_shorts,
    compile_project_shorts,
    package_project_shorts,
    plan_project_shorts,
    qa_project_shorts,
)


def initialize_config(
    *,
    config_dir: str | None = None,
    content_root: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Create Obify user configuration for first-run setup.

    Use when Obify has not been configured yet or the user asks to initialize
    local settings. This writes a settings.yaml and .env template, but does not
    fill provider keys. Pass force=True only when the user wants existing config
    files overwritten.
    """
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
    """Resolve an Obify project identifier to its video directory.

    Call before operating on an existing project. The project may be a path or
    channel/episode-style project identifier understood by Obify settings. Use
    the returned exists flag to decide whether to inspect, create, or ask the
    user for a different project.
    """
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
    """Inspect whether core project artifacts exist.

    Use after resolve_project and before deciding the next workflow step. This
    is read-only and reports story, script, production plan, and manifest
    presence without inventing project state.
    """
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
    """List available Obify channels under the configured content root.

    Use when the user is starting from nothing, does not specify a channel, or
    when choosing where to create a new episode. Do not invent channel names if
    this list shows multiple possible targets.
    """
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
    """Inspect one Obify channel and its metadata.

    Use when the user names a channel and you need to verify its folder,
    display name, episodes, or configuration before creating, renaming, or
    updating metadata.
    """
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        return ok(channel=inspect_channel_service(channel, settings))
    except Exception as exc:
        return error(exc)


def create_channel(
    channel_slug: str,
    *,
    name: str | None = None,
    ken_burns_quality: str = "premium",
    content_mode: str = "documentary",
    format_profile: str = "long_form_narrative",
    channel_mode: str | None = None,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    """Create a new Obify channel folder and channel config.

    Use only after list_channels when the target channel does not already
    exist or the user clearly wants a new channel. channel_slug is the folder
    slug; name is the human-readable display name. content_mode and
    format_profile set the channel's default editorial profile. story.md can
    override them per episode.
    """
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        result = create_channel_service(
            channel_slug,
            settings=settings,
            name=name,
            ken_burns_quality=ken_burns_quality,
            content_mode=content_mode,
            format_profile=format_profile,
            channel_mode=channel_mode,
        )
        return ok(
            channel_dir=result.channel_dir,
            channel_config_path=result.channel_config_path,
            command_guide_path=result.command_guide_path,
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
    """Rename a channel folder slug, optionally updating its display name.

    Use only when the user wants the actual folder slug changed. For display
    name changes, prefer update_channel_metadata. Pass force=True only after
    the user approves renaming a channel that may contain production artifacts.
    """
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
    """Update channel display metadata without changing the folder slug.

    Use when the user wants to change a channel name/title as shown in Obify,
    while keeping the existing folder path stable. This is safer than
    rename_channel for ordinary display-name edits.
    """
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
    """List episodes in a channel.

    Use before creating a new episode in an existing channel, or when the user
    asks what projects already exist. This is read-only and helps avoid
    duplicate episode slugs.
    """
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
    """Create a new episode project inside a channel.

    Use after the channel is known and, for existing channels, after
    list_episodes. title is the human-readable episode title. episode_slug is
    the optional folder slug. story may contain the approved starting story; if
    the story is still rough, develop it with the user before passing it here.
    """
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
    """Rename an episode project folder slug, optionally updating its title.

    Use only when the user wants the actual episode folder slug changed. For
    title-only edits, prefer update_episode_metadata. Pass force=True only
    after the user approves renaming an episode that may contain production
    artifacts.
    """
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
    """Update episode display metadata without changing the folder slug.

    Use when the user wants to change the episode title while keeping the
    project path stable. This is safer than rename_episode for title changes.
    """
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
    """Write the approved story.md for an Obify project.

    Use only after the story has been developed enough for production or the
    user explicitly wants to preserve the supplied text. content is the full
    story markdown, not a file path. If story.md already exists, pass
    force=True only after the user approves replacement in the current
    conversation.
    """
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
    """Read the current story.md for an Obify project.

    Use before rewriting, scripting, planning, or discussing the existing story.
    This is read-only and returns the story content plus its resolved path.
    """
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
    """Read the current script.md for an Obify project.

    Use before validating, revising, or explaining an existing script. This is
    read-only and returns the script content plus its resolved path.
    """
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
    """Develop a production script from a story file.

    Use after story.md exists and the story is clear enough for cinematic
    scripting. The story argument is a story file path, not raw story text and
    not a project slug. mode currently supports only "intelligent"; agent
    failures are returned as errors. Use dry_run=True to preview rendered output
    without writing script.md.
    """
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
            motion_cues=_motion_cue_count(result.document.scenes),
            music_cues=sum(1 for scene in result.document.scenes if scene.music),
            sfx_cues=sum(1 for scene in result.document.scenes if scene.sfx),
            warnings=[to_jsonable(issue) for issue in result.issues if issue.level == "warning"],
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
    """Validate an Obify project's script.md for production planning.

    Use after develop_script or before plan_production. This is read-only and
    reports scene count, title, and script issues the agent should fix before
    planning.
    """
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
    """Build a scene-level production plan from the project script.

    Use after validate_script succeeds or after script issues have been handled.
    The plan defines scenes and required asset types for later manifest
    compilation and generation. Use dry_run=True to inspect the plan without
    writing it.
    """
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
            for clip in scene.visual_clips:
                asset_counts[clip.asset.kind] += 1
                if clip.source_asset is not None:
                    asset_counts[clip.source_asset.kind] += 1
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


def _motion_cue_count(scenes) -> int:
    total = 0
    for scene in scenes:
        if scene.motion:
            total += 1
        total += sum(
            1 for clip in getattr(scene, "visual_clips", ()) if clip.type.strip().lower() == "motion"
        )
    return total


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
    """Compile the project manifest from the production plan.

    Use after plan_production succeeds. The manifest is the render/generation
    contract for the project. Pass force=True when intentionally replacing an
    existing generated manifest after a fresh plan. Use dry_run=True to preview
    without writing.
    """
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
    """Inspect character registry and reference readiness for a project.

    Use after sync_characters or before asset generation when character
    continuity matters. This is read-only and identifies characters that still
    need approved references.
    """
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


def sync_characters(
    project: str,
    *,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    """Sync reusable character identities for the project.

    This fallback/repair tool derives registry entries from script.md or
    plan.json character usage. The primary creative character design path is
    develop_script, which can write characters.yaml directly.
    """
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        registry = sync_characters_service(Path(project), settings=settings)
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
    """List generated character references and approval state.

    Use after generate_character_references, or when checking which reference
    image defines a character. This is read-only.
    """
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
    """Generate approved reference images for registered characters.

    Use after sync_characters and character_status show missing references.
    This may call paid providers unless dry_run=True or provider_override="fake".
    Never pass confirm_paid_generation=True until the user has approved the
    paid character-reference generation in the current conversation.
    """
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
    """Approve one legacy character reference candidate for continuity.

    Use only for older candidate.png outputs. character_id identifies the planned character.
    candidate_path can select a specific generated candidate; omit it only when
    the service can infer the intended candidate. Use force=True only when the
    user approves replacing an existing approved reference.
    """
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
    """Check whether a project is ready for media asset generation.

    Use before estimating cost or generating assets. This is read-only and
    reports missing manifests, unapproved plans, character issues, existing
    assets, provider readiness, and other blockers. provider_override can test
    readiness for a specific provider such as "fake".
    """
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
    """Estimate the cost of generating pending project assets.

    Use after generation_readiness and before asking the user to approve paid
    generation. This is read-only. Show total_usd and relevant estimate details
    to the user before any live provider call.
    """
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
    """Plan concrete asset-generation jobs for a project.

    Use after generation_readiness and cost estimation to show pending job
    count, skipped jobs, providers/models, and total estimated cost. This helps
    the user approve a scoped generation run.
    """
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
    """Generate pending media assets for an Obify project.

    Use only after readiness, estimated cost, and pending jobs have been shown
    to the user. This may call paid providers unless dry_run=True or
    provider_override="fake". stage selects which assets to generate, usually
    "all". max_cost_usd is the user-approved hard spend cap. Never pass
    confirm_paid_generation=True until the user approves paid generation in the
    current conversation.
    """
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
    renderer: str | None = None,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    """Check whether a project is ready to render into a video.

    Use after asset generation and before build_video. This is read-only and
    reports missing assets, manifest issues, stale plans, or other render
    blockers that must be fixed first.
    """
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        result = inspect_render_readiness(
            Path(project),
            settings=settings,
            renderer=renderer,  # type: ignore[arg-type]
        )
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
    """Render the project into a final video file.

    Use only after render_readiness reports the project is ready. renderer can
    select a supported renderer when the user or config requires it. force=True
    overwrites/rebuilds an existing render. allow_unapproved_plan=True is only
    for legacy or intentionally hand-authored manifests.
    """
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


def plan_shorts(
    project: str,
    *,
    count: int = 3,
    max_duration_sec: float = 58.0,
    strategy: str = "deterministic",
    force: bool = False,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    """Plan YouTube Shorts candidates from an existing Obify episode manifest.

    Use strategy='deterministic' for cheap local scoring, or strategy='ai' to
    run a provider-backed editorial ranking and hook/title pass.
    """
    try:
        if strategy not in {"deterministic", "ai"}:
            raise ValueError("strategy must be deterministic or ai")
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        result = plan_project_shorts(
            Path(project),
            settings=settings,
            count=count,
            max_duration_sec=max_duration_sec,
            strategy=strategy,  # type: ignore[arg-type]
            force=force,
        )
        return ok(
            video_dir=result.plan.video_dir,
            json_path=result.json_path,
            markdown_path=result.markdown_path,
            candidates=[candidate.to_dict() for candidate in result.plan.candidates],
        )
    except Exception as exc:
        return error(exc)


def compile_shorts(
    project: str,
    *,
    selected: list[str] | None = None,
    force: bool = False,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    """Create vertical renderable manifests for selected Shorts candidates."""
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        video_dir = resolve_video_path(Path(project), settings)
        result = compile_project_shorts(
            video_dir,
            settings=settings,
            selected=selected,
            force=force,
        )
        return ok(
            video_dir=result.video_dir,
            outputs=[
                {
                    "short_id": item.candidate.id,
                    "short_dir": item.short_dir,
                    "manifest_path": item.manifest_path,
                    "copied_asset_count": len(item.copied_assets),
                }
                for item in result.outputs
            ],
        )
    except Exception as exc:
        return error(exc)


def build_shorts(
    project: str,
    *,
    selected: list[str] | None = None,
    renderer: str | None = None,
    force: bool = False,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    """Render compiled Shorts using the normal Obify renderer pipeline."""
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        result = build_project_shorts(
            Path(project),
            settings=settings,
            selected=selected,
            renderer=renderer,  # type: ignore[arg-type]
            force=force,
        )
        return ok(
            video_dir=result.video_dir,
            results=[
                {
                    "short_dir": job.video_dir,
                    "outcome": job.outcome.value,
                    "output_path": job.output_path,
                    "error": job.error,
                }
                for job in result.results
            ],
        )
    except Exception as exc:
        return error(exc)


def qa_shorts(
    project: str,
    *,
    selected: list[str] | None = None,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    """Run Shorts-specific QA checks after rendering compiled Shorts."""
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        result = qa_project_shorts(
            Path(project),
            settings=settings,
            selected=selected,
        )
        return ok(
            video_dir=result.video_dir,
            ready=result.ok,
            report_path=result.report_path,
            errors=result.errors,
            issues=result.issues,
        )
    except Exception as exc:
        return error(exc)


def package_shorts(
    project: str,
    *,
    selected: list[str] | None = None,
    force: bool = False,
    settings_path: str | None = None,
    content_root: str | None = None,
) -> dict[str, Any]:
    """Write YouTube Shorts title, description, hashtags, and upload checklist files."""
    try:
        settings = load_tool_settings(settings_path=settings_path, content_root=content_root)
        video_dir = resolve_video_path(Path(project), settings)
        result = package_project_shorts(
            video_dir,
            settings=settings,
            selected=selected,
            force=force,
        )
        return ok(
            video_dir=result.video_dir,
            packages=[
                {
                    "short_id": package.short_id,
                    "package_json_path": package.package_json_path,
                    "package_markdown_path": package.package_markdown_path,
                }
                for package in result.packages
            ],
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
    """Run final quality checks on a rendered Obify video.

    Use after build_video and before claiming the production is complete.
    allow_stale_render=True should be used only when the user accepts checking
    a render that may not reflect the latest source artifacts.
    """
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
    """Inspect final production readiness for delivery.

    Use after quality_check or whenever the user asks if the video is ready.
    Do not claim the production is complete unless the returned status reports
    ok: true and includes the expected final output artifacts.
    """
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
    """Write a final production report for an Obify project.

    Use when the user asks for a persisted readiness/delivery report, or after
    quality_check and production_status confirm final status. output_path can
    override the default report path.
    """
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
