from __future__ import annotations

import json
import re
from copy import copy
from dataclasses import asdict, replace
from pathlib import Path
from urllib.parse import urlparse

import click
import yaml

from obify.agents import (
    MODEL_BACKED_AGENT_ROLES,
    AgentRegistry,
    CompliantAgent,
    ModelComplianceReviewer,
)
from obify.agents.runtime import DEFAULT_AGENT_TIMEOUT_SEC
from obify.agents.providers import (
    AnthropicMessagesClient,
    ModelRoleAgent,
    OpenAIResponsesClient,
)
from obify.app.production import (
    GenerationPolicyError,
    load_generation_policy,
    load_readiness_policy,
)
from obify.app.creator_review import build_creator_review_actions
from obify.app.research import (
    ResearchDossierImportError,
    ResearchDossierNormalizeError,
    import_research_dossier,
    load_episode_research_dossier,
    normalize_episode_research_dossier,
    persist_research_dossier,
    research_dossier_summary,
)
from obify.app.release_candidate import (
    ReleaseCandidateOptions,
    build_release_candidate_fixture_dry_run,
    build_real_channel_candidate_selection,
    build_release_candidate_runbook,
    write_live_provider_approval,
)
from obify.app.visual_presets import (
    DEFAULT_VISUAL_PRESET,
    DEFAULT_VISUAL_STRENGTH,
    VISUAL_PRESET_IDS,
    VISUAL_STRENGTHS,
    visual_identity_for_preset,
)
from obify.app.cli.root import project_settings
from obify.app.cli.root import cli
from obify.app.projects import load_project_config
from obify.domain import (
    EpisodePlan,
    ReviewFinding,
    SceneBeat,
    ScenePlan,
    TimingCue,
    TimingPlan,
)
from obify.discovery import TavilyDiscoveryError, TavilyTopicDiscoveryProvider
from obify.pipeline import (
    PipelineContext,
    PipelineOrchestrator,
    PipelineRehydrationError,
    PipelineState,
    PipelineStatePersistence,
    ProductionPipelineOptions,
    build_production_stages,
    execute_resume_next_stage,
    execute_resume_until_stop,
    load_resume_snapshot,
    load_state_from_plans,
    plan_resume_dry_run,
    production_stage_by_name,
    resume_option_flags_for_stage,
    run_production_pipeline,
)
from obify.pipeline.progress import create_cli_progress_reporter
from obify.pipeline.stages import (
    AssetDecisionStage,
    EditorialStage,
    UploadPackageStage,
    ImportedImageProvider,
    ImportedVideoProvider,
    PlaceholderAssetProvider,
    ProductionBriefStage,
    ResearchStage,
    ReviewStage,
    RoutedAssetProvider,
    SceneStage,
    ScriptStage,
    MotionQualityStageError,
    TimingAlignmentError,
    VisualRepairError,
    VisualQualityError,
    VisualStage,
)
from obify.generation.providers import (
    ElevenLabsAudioProvider,
    ElevenLabsHttpAudioClient,
    ElevenLabsVoiceoverProvider,
    FalImageProvider,
    FalSdkImageClient,
    OpenAIResponsesVisionClient,
    OpenAIVisionQualityReviewer,
)
from obify.generation.providers.elevenlabs import (
    ElevenLabsAudioProviderError,
    ElevenLabsHttpVoiceClient,
    ElevenLabsProviderError,
)
from obify.generation.providers.fal import FalImageProviderError
from obify.generation.providers.fal.storage import load_upload_cache
from obify.generation.providers.openai_vision import OpenAIVisionReviewError
from obify.motion import (
    MotionProviderRegistryError,
    motion_provider_capabilities_from_config,
)
from obify.motion.providers import FalMotionProvider, FalSdkMotionClient
from obify.quality.acceptance import build_production_acceptance_matrix
from obify.quality.approval import build_publish_readiness_report, write_human_approval
from obify.quality.fixtures import create_publish_profile_fixtures
from obify.quality.plan_cost import build_plan_cost_report_from_artifacts, write_plan_cost_report
from obify.quality.preproduction import (
    CHECKPOINT_ARTIFACT,
    CHECKPOINT_PLAN,
    PreProductionApprovalError,
    apply_preproduction_decision,
    build_preproduction_checkpoint,
)
from obify.quality.production_cost import FORECAST_ARTIFACT, FORECAST_PLAN
from obify.quality.proof import evaluate_proof_video_gate
from obify.quality.source_grounding import build_source_grounding_report
from obify.research import (
    GPTResearcherError,
    GPTResearcherProvider,
    TavilyResearchError,
    TavilyResearchProvider,
)


v2_group = cli


class _DefaultEpisodeReviewGroup(click.Group):
    """Let `obify review <episode>` coexist with review subcommands."""

    def parse_args(self, ctx: click.Context, args: list[str]) -> list[str]:
        if args and args[0] not in self.commands and not args[0].startswith("-"):
            args.insert(0, "summary")
        return super().parse_args(ctx, args)


@v2_group.group(name="init")
def v2_init_group() -> None:
    """Create professional Obify channel and episode workspaces."""


@v2_init_group.command(name="channel")
@click.argument("channel_id")
@click.option(
    "--name", default=None, help="Human-readable channel name. Defaults to the channel id."
)
@click.option(
    "--visual-preset",
    type=click.Choice(VISUAL_PRESET_IDS),
    default=DEFAULT_VISUAL_PRESET,
    show_default=True,
    help="Starting faceless YouTube visual format for this channel.",
)
@click.option(
    "--visual-strength",
    type=click.Choice(VISUAL_STRENGTHS),
    default=DEFAULT_VISUAL_STRENGTH,
    show_default=True,
    help="How strongly Obify should lock the channel visual style.",
)
@click.option("--force", is_flag=True, help="Overwrite scaffold files that already exist.")
@click.pass_context
def v2_init_channel_cmd(
    ctx: click.Context,
    channel_id: str,
    name: str | None,
    visual_preset: str,
    visual_strength: str,
    force: bool,
) -> None:
    """Create a creator-friendly channel workspace."""

    channel_slug = _clean_workspace_slug(channel_id, label="channel id")
    settings = project_settings(ctx)
    channel = settings.content_root / "channels" / channel_slug
    display_name = name or _title_from_slug(channel_slug)
    _create_channel_workspace(
        channel,
        channel_id=channel_slug,
        name=display_name,
        force=force,
        visual_preset=visual_preset,
        visual_strength=visual_strength,
    )
    click.secho(f"channel ready: {channel_slug}", fg="green")
    click.echo(f"path: {channel}")
    click.echo(f"guide: {channel / 'README.md'}")
    click.echo(f"next: obify init episode {channel_slug} <episode-id>")

@v2_init_group.command(name="episode")
@click.argument("channel_id")
@click.argument("episode_id")
@click.option("--title", default=None, help="Episode title. Defaults to the episode id.")
@click.option("--prompt", default=None, help="Optional starting idea, story, or brief.")
@click.option(
    "--production-mode",
    type=click.Choice(("ffmpeg",)),
    default="ffmpeg",
    show_default=True,
    help="Default renderer policy for this episode.",
)
@click.option("--force", is_flag=True, help="Overwrite scaffold files that already exist.")
@click.pass_context
def v2_init_episode_cmd(
    ctx: click.Context,
    channel_id: str,
    episode_id: str,
    title: str | None,
    prompt: str | None,
    production_mode: str,
    force: bool,
) -> None:
    """Create a ready-to-produce episode workspace inside a channel."""

    channel_slug = _clean_workspace_slug(channel_id, label="channel id")
    episode_slug = _clean_workspace_slug(episode_id, label="episode id")
    settings = project_settings(ctx)
    channel = settings.content_root / "channels" / channel_slug
    if not channel.exists():
        raise click.ClickException(
            f"channel does not exist: {channel}. Run: obify init channel {channel_slug}"
        )
    episode = channel / "videos" / episode_slug
    episode_title = title or _title_from_slug(episode_slug)
    _create_episode_workspace(
        episode,
        channel_id=channel_slug,
        episode_id=episode_slug,
        title=episode_title,
        prompt=prompt,
        production_mode=production_mode,
        force=force,
    )
    click.secho(f"episode ready: {episode_slug}", fg="green")
    click.echo(f"path: {episode}")
    click.echo(f"config: {episode / 'obify.yaml'}")
    click.echo(f"input: {episode / 'input.md'}")
    click.echo(f"guide: {episode / 'README.md'}")
    click.echo("next:")
    click.echo(f"  1. Edit {episode / 'input.md'}")
    click.echo(f"  2. Run: obify plan {episode}")


@v2_group.group(name="discover")
def v2_discover_group() -> None:
    """Find topic ideas before creating an episode."""


@v2_group.group(name="media")
def v2_media_group() -> None:
    """Inspect creator media inputs."""


@v2_group.group(name="acceptance")
def v2_acceptance_group() -> None:
    """Run isolated provider acceptance checks."""


@v2_group.group(name="pilot")
def v2_pilot_group() -> None:
    """Run production-style pilot checks for real channel episodes."""


@v2_group.group(name="proof")
def v2_proof_group() -> None:
    """Validate milestone proof-video readiness."""


@v2_group.group(name="review", cls=_DefaultEpisodeReviewGroup)
def v2_review_group() -> None:
    """Creator-facing draft review actions."""


@v2_group.group(name="preproduction")
def v2_preproduction_group() -> None:
    """Review and approve a completed plan before media production."""


@v2_group.group(name="research")
def v2_research_group() -> None:
    """Import and inspect source-grounding dossiers."""


@v2_acceptance_group.command(name="clean")
@click.argument("channel", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--episode-id",
    default="episode-004",
    show_default=True,
    help="Acceptance fixture episode directory.",
)
@click.option(
    "--approve", is_flag=True, help="Record approve_with_notes after a zero-warning review."
)
@click.option(
    "--note",
    default="Clean publish-ready provider acceptance.",
    show_default=True,
    help="Human approval note used with --approve.",
)
def v2_acceptance_clean_cmd(channel: Path, episode_id: str, approve: bool, note: str) -> None:
    """Run, inspect, and optionally approve the clean provider acceptance fixture."""

    episode = channel / "videos" / episode_id
    if not episode.exists():
        raise click.ClickException(f"acceptance fixture is missing: {episode}")
    click.secho(f"acceptance clean: {episode}", fg="green")
    _run_pipeline_or_exit(episode, require_zero_warning_review=True, failure_label="acceptance")
    _print_acceptance_inspect_summary(episode, include_publish_gate=not approve)
    if approve:
        context = PipelineContext(
            project_root=episode, episode_id=episode.name, settings=_v2_project_settings(episode)
        )
        try:
            state = load_state_from_plans(context)
            path = write_human_approval(
                context,
                state,
                decision="approve_with_notes",
                note=note,
                policy=load_readiness_policy(context.settings),
            )
        except (PipelineRehydrationError, ValueError) as exc:
            raise click.ClickException(str(exc)) from exc
        click.echo(f"approval: {context.project.relative_path(path)}")
        _print_publish_gate_summary(context)


@v2_acceptance_group.command(name="fal-upload")
@click.argument("reference_image", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.pass_context
def v2_acceptance_fal_upload_cmd(ctx: click.Context, reference_image: Path) -> None:
    """Verify Fal can upload reference images before a long proof run."""

    settings = project_settings(ctx)
    api_key = settings.providers.fal.api_key
    if not api_key:
        raise click.ClickException("missing providers.fal.api_key in settings.yaml")
    client = FalSdkImageClient(api_key=api_key)
    try:
        uploaded = client.check_reference_upload(reference_image.as_posix())
    except FalImageProviderError as exc:
        raise click.ClickException(
            f"fal upload readiness failed with key length={len(api_key)} last4={api_key[-4:]}: {exc}"
        ) from exc
    click.secho("fal upload readiness: ready", fg="green")
    click.echo(f"key: length={len(api_key)} last4={api_key[-4:]}")
    click.echo(f"reference: {reference_image}")
    click.echo(f"uploaded_reference: {_safe_provider_reference(uploaded)}")


@v2_acceptance_group.command(name="agents")
@click.option(
    "--provider",
    type=click.Choice(("openai", "anthropic", "claude")),
    default="openai",
    show_default=True,
)
@click.option(
    "--model",
    required=True,
    help="Provider model for producer, story editor, scene writer, and visual director acceptance.",
)
@click.option("--temperature", type=float, default=0.2, show_default=True)
@click.option(
    "--scope",
    type=click.Choice(("full", "visual")),
    default="full",
    show_default=True,
    help="Acceptance scope. Use visual for a fast Visual Director structured-output probe.",
)
@click.option(
    "--topic",
    default="A historical documentary opening about Elijah by the dry brook.",
    show_default=True,
    help="Short acceptance topic used for producer, story editor, scene writer, and visual director probes.",
)
@click.option(
    "--with-research",
    is_flag=True,
    help="Inject a small source-grounding dossier into the agent probe.",
)
@click.option(
    "--dry-run", is_flag=True, help="Validate configuration without calling the provider SDK."
)
@click.pass_context
def v2_acceptance_agents_cmd(
    ctx: click.Context,
    provider: str,
    model: str,
    temperature: float,
    scope: str,
    topic: str,
    with_research: bool,
    dry_run: bool,
) -> None:
    """Verify configured model-backed agents can satisfy Obify's first creative contracts."""

    agents_config = {
        "provider": provider,
        "model": model,
        "temperature": temperature,
        "roles": (
            {"visual_director": True}
            if scope == "visual"
            else {
                "producer": True,
                "story_editor": True,
                "scene_writer": True,
                "visual_director": True,
            }
        ),
    }
    click.echo(f"agent acceptance: provider={provider} model={model} scope={scope}")
    if dry_run:
        suffix = " with research-backed source-grounding dossier" if with_research else ""
        roles = (
            "visual_director role"
            if scope == "visual"
            else "producer, story_editor, scene_writer, and visual_director roles"
        )
        click.secho(f"dry-run: configured {roles}{suffix}", fg="yellow")
        return
    registry = _v2_agent_registry_for_settings({"agents": agents_config}, project_settings(ctx))
    if registry is None:
        raise click.ClickException("agent acceptance could not build an AgentRegistry")
    if scope == "visual":
        report = _run_visual_director_acceptance_probe(
            registry=registry,
            topic=topic,
            project_root=Path.cwd() / ".obify-agent-acceptance",
        )
    else:
        report = _run_agent_acceptance_probe(
            registry=registry,
            topic=topic,
            project_root=Path.cwd() / ".obify-agent-acceptance",
            with_research=with_research,
        )
    for line in report:
        click.echo(line)


@v2_acceptance_group.command(name="matrix")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--target-release-bar",
    type=click.Choice(("draft", "pilot", "publish")),
    default="publish",
    show_default=True,
    help="Release bar verdict to print after the matrix.",
)
def v2_acceptance_matrix_cmd(episode: Path, target_release_bar: str) -> None:
    """Evaluate draft/pilot/publish acceptance for the FFmpeg production path."""

    if not episode.exists():
        raise click.ClickException(f"acceptance episode is missing: {episode}")
    context = PipelineContext(
        project_root=episode, episode_id=episode.name, settings=_v2_project_settings(episode)
    )
    try:
        state = load_state_from_plans(context)
    except PipelineRehydrationError as exc:
        raise click.ClickException(f"acceptance matrix needs persisted plans: {exc}") from exc
    matrix = build_production_acceptance_matrix(
        context,
        state,
    )
    path = context.cache.review_artifact("production-acceptance-matrix")
    context.manifests.write_json(path, matrix)
    click.secho(
        f"acceptance matrix: cases={matrix['case_count']} passed={matrix['passed_count']} failed={matrix['failed_count']}",
        fg="green" if matrix["status"] == "passed" else "yellow",
    )
    click.echo(f"report: {context.project.relative_path(path)}")
    release_bar = matrix["release_bars"][target_release_bar]
    click.secho(
        "release bar: "
        f"target={release_bar['target']} status={release_bar['status']} "
        f"required={release_bar['required_case_count']} failed={release_bar['failed_required_case_count']}",
        fg="green" if release_bar["status"] == "passed" else "red",
    )
    click.echo(f"release summary: {release_bar['summary']}")
    if release_bar["next_action"]:
        click.echo(f"release next: {release_bar['next_action']}")
    for failed_case in list(release_bar["failed_required_cases"])[:3]:
        click.echo(
            "release failed: "
            f"{failed_case['profile']}/{failed_case['production_mode']} "
            f"status={failed_case['status']} failed={failed_case['failed_check_count']}"
        )
        for check in list(failed_case["failed_checks"])[:2]:
            click.echo(f"  failed: {check['label']} ({check['detail']})")
    for case in matrix["cases"]:
        click.echo(
            "- "
            f"{case['profile']}/{case['production_mode']}: {case['status']} "
            f"renderer={','.join(case['available_renderers']) or '-'} "
            f"readiness={case['readiness_status']} "
            f"failed={case['failed_check_count']}"
        )
        for check in list(case["failed_checks"])[:2]:
            click.echo(f"  failed: {check['label']} ({check['detail']})")


@v2_acceptance_group.command(name="fixtures")
@click.argument("output_dir", type=click.Path(exists=False, file_okay=False, path_type=Path))
def v2_acceptance_fixtures_cmd(output_dir: Path) -> None:
    """Create deterministic draft/pilot/publish acceptance fixture projects."""

    fixtures = create_publish_profile_fixtures(output_dir)
    click.secho(f"acceptance fixtures: {len(fixtures)} project(s)", fg="green")
    for fixture in fixtures:
        click.echo(
            f"- {fixture.name}: profile={fixture.profile} "
            f"expected={fixture.expected_status} path={fixture.path}"
        )


@v2_acceptance_group.command(name="release-candidate-dry-run")
@click.argument("output_dir", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--fixture-name",
    type=click.Choice(("draft-ready", "pilot-ready", "publish-ready", "publish-failing")),
    default="publish-ready",
    show_default=True,
    help="Deterministic fixture to evaluate.",
)
@click.option(
    "--production-mode",
    type=click.Choice(("ffmpeg",)),
    default="ffmpeg",
    show_default=True,
    help="Renderer policy mode to include in the planned release-candidate path.",
)
@click.option(
    "--target-release-bar",
    type=click.Choice(("draft", "pilot", "publish")),
    default="publish",
    show_default=True,
    help="Release bar the dry run must satisfy.",
)
def v2_acceptance_release_candidate_dry_run_cmd(
    output_dir: Path,
    fixture_name: str,
    production_mode: str,
    target_release_bar: str,
) -> None:
    """Rehearse the release-candidate path on a deterministic fixture."""

    report = build_release_candidate_fixture_dry_run(
        output_dir,
        fixture_name=fixture_name,  # type: ignore[arg-type]
        options=ReleaseCandidateOptions(
            production_mode=production_mode,  # type: ignore[arg-type]
            target_release_bar=target_release_bar,  # type: ignore[arg-type]
            min_duration_sec=1.0,
            max_duration_sec=30.0,
        ),
    )
    release_bar = report["release_bar"]
    fixture = report["fixture"]
    click.secho(
        "release candidate dry-run: "
        f"status={report['status']} fixture={fixture['name']} target={report['target_release_bar']}",
        fg="green" if report["status"] == "passed" else "red",
    )
    click.echo(f"fixture: {fixture['path']}")
    click.echo(f"report: {report['report_path']}")
    click.echo(
        "release bar: "
        f"status={release_bar['status']} required={release_bar['required_case_count']} "
        f"failed={release_bar['failed_required_case_count']}"
    )
    for failed_case in list(release_bar["failed_required_cases"])[:3]:
        click.echo(
            "release failed: "
            f"{failed_case['profile']}/{failed_case['production_mode']} "
            f"status={failed_case['status']} failed={failed_case['failed_check_count']}"
        )
    click.echo(f"next: {report['next_action']}")


@v2_pilot_group.command(name="run")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--production-mode",
    type=click.Choice(("ffmpeg",)),
    default="ffmpeg",
    show_default=True,
    help="Renderer policy mode for the pilot run.",
)
@click.option(
    "--require-media-ready",
    is_flag=True,
    help="Run media preflight and stop if configured media sources are missing or unsupported.",
)
@click.option(
    "--allow-warnings",
    is_flag=True,
    help="Allow a passed automated review with warnings. Approval remains disabled in this mode.",
)
@click.option(
    "--approve", is_flag=True, help="Record approve_with_notes after a zero-warning pilot review."
)
@click.option(
    "--research-backed",
    is_flag=True,
    help="Require a normalized source-grounded research dossier before running the pilot.",
)
@click.option(
    "--note",
    default="Production channel pilot approved.",
    show_default=True,
    help="Human approval note used with --approve.",
)
def v2_pilot_run_cmd(
    episode: Path,
    production_mode: str,
    require_media_ready: bool,
    allow_warnings: bool,
    approve: bool,
    research_backed: bool,
    note: str,
) -> None:
    """Run, inspect, and optionally approve a real production-style episode pilot."""

    if not episode.exists():
        raise click.ClickException(f"pilot episode is missing: {episode}")
    if approve and allow_warnings:
        raise click.UsageError("--approve requires the default zero-warning pilot gate")
    click.secho(f"pilot: {episode}", fg="green")
    _run_pipeline_or_exit(
        episode,
        require_zero_warning_review=not allow_warnings,
        failure_label="pilot",
        production_mode=production_mode,
        require_media_ready=require_media_ready,
        require_source_grounding=research_backed,
    )
    _print_acceptance_inspect_summary(episode, include_publish_gate=not approve)
    if approve:
        context = PipelineContext(
            project_root=episode,
            episode_id=episode.name,
            settings=_v2_project_settings(episode, production_mode=production_mode),
        )
        try:
            state = load_state_from_plans(context)
            path = write_human_approval(
                context,
                state,
                decision="approve_with_notes",
                note=note,
                policy=load_readiness_policy(context.settings),
            )
        except (PipelineRehydrationError, ValueError) as exc:
            raise click.ClickException(str(exc)) from exc
        click.echo(f"approval: {context.project.relative_path(path)}")
        _print_publish_gate_summary(context)


@v2_pilot_group.command(name="release-candidate")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--production-mode",
    type=click.Choice(("ffmpeg",)),
    default="ffmpeg",
    show_default=True,
    help="Renderer policy mode to use for the real release candidate.",
)
@click.option(
    "--target-release-bar",
    type=click.Choice(("draft", "pilot", "publish")),
    default="publish",
    show_default=True,
    help="Release bar the candidate must satisfy after creator approval.",
)
@click.option(
    "--min-duration-sec",
    default=360.0,
    show_default=True,
    type=click.FloatRange(min=1.0),
    help="Minimum proof-video duration for this release candidate.",
)
@click.option(
    "--max-duration-sec",
    default=600.0,
    show_default=True,
    type=click.FloatRange(min=1.0),
    help="Maximum proof-video duration for this release candidate.",
)
def v2_pilot_release_candidate_cmd(
    episode: Path,
    production_mode: str,
    target_release_bar: str,
    min_duration_sec: float,
    max_duration_sec: float,
) -> None:
    """Print the exact real-channel release candidate command path."""

    if min_duration_sec > max_duration_sec:
        raise click.UsageError("--min-duration-sec cannot be greater than --max-duration-sec")
    runbook = build_release_candidate_runbook(
        episode,
        options=ReleaseCandidateOptions(
            production_mode=production_mode,  # type: ignore[arg-type]
            target_release_bar=target_release_bar,  # type: ignore[arg-type]
            min_duration_sec=min_duration_sec,
            max_duration_sec=max_duration_sec,
        ),
    )
    click.secho(f"release candidate: {episode}", fg="green")
    click.echo(
        f"settings: mode={runbook['production_mode']} target={runbook['target_release_bar']}"
    )
    readiness = runbook["recommended_readiness"]
    click.echo(f"recommended readiness: profile={readiness['profile']} - {readiness['reason']}")
    click.echo("commands:")
    for item in runbook["commands"]:
        click.echo(f"- {item['step']}: {item['command']}")
        click.echo(f"  purpose: {item['purpose']}")
    click.echo("stop conditions:")
    for condition in runbook["stop_conditions"]:
        click.echo(f"- {condition}")
    click.echo(f"success: {runbook['success_condition']}")


@v2_pilot_group.command(name="select-candidate")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--production-mode",
    type=click.Choice(("ffmpeg",)),
    default="ffmpeg",
    show_default=True,
    help="Renderer policy mode planned for the real release candidate.",
)
@click.option(
    "--target-release-bar",
    type=click.Choice(("draft", "pilot", "publish")),
    default="publish",
    show_default=True,
    help="Release bar the candidate should satisfy.",
)
@click.option(
    "--strict", is_flag=True, help="Exit non-zero if required candidate-selection checks fail."
)
def v2_pilot_select_candidate_cmd(
    episode: Path,
    production_mode: str,
    target_release_bar: str,
    strict: bool,
) -> None:
    """Inspect a real episode before approving a live-provider release-candidate run."""

    report = build_real_channel_candidate_selection(
        episode,
        options=ReleaseCandidateOptions(
            production_mode=production_mode,  # type: ignore[arg-type]
            target_release_bar=target_release_bar,  # type: ignore[arg-type]
        ),
    )
    click.secho(
        "candidate selection: "
        f"status={report['status']} target={report['target_release_bar']} mode={report['production_mode']}",
        fg="green" if report["status"] == "selected" else "red",
    )
    click.echo(f"episode: {report['episode']}")
    if report.get("channel"):
        click.echo(f"channel: {report['channel']}")
    click.echo(f"title: {report['title']}")
    click.echo(f"readiness: profile={report['readiness'].get('profile', 'unknown')}")
    click.echo(f"media: {report['media']['summary']}")
    click.echo(f"generation image: {report['generation']['image']['summary']}")
    click.echo(f"generation voice: {report['generation']['voice']['summary']}")
    for check in report["checks"]:
        prefix = "required" if check["required"] else "advisory"
        click.echo(f"- {prefix} {check['id']}: {check['status']} ({check['detail']})")
    click.echo(f"next: {report['next_action']}")
    if report["ready_for_live_provider_approval"]:
        matrix_command = next(
            item["command"] for item in report["runbook"]["commands"] if item["step"] == "matrix"
        )
        run_command = next(
            item["command"] for item in report["runbook"]["commands"] if item["step"] == "run"
        )
        click.echo(f"planned run: {run_command}")
        click.echo(f"planned release bar: {matrix_command}")
    if strict and report["status"] != "selected":
        raise SystemExit(1)


@v2_pilot_group.command(name="approve-live")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--production-mode",
    type=click.Choice(("ffmpeg",)),
    default="ffmpeg",
    show_default=True,
    help="Renderer policy mode approved for the live run.",
)
@click.option(
    "--target-release-bar",
    type=click.Choice(("draft", "pilot", "publish")),
    default="publish",
    show_default=True,
    help="Release bar approved for the live run.",
)
@click.option(
    "--approved-by",
    default="creator",
    show_default=True,
    help="Who approved the live provider run.",
)
@click.option(
    "--note", required=True, help="Required approval note explaining the live-provider run."
)
@click.option(
    "--confirm-spend",
    is_flag=True,
    help="Required acknowledgement that this may call paid providers or renderers.",
)
def v2_pilot_approve_live_cmd(
    episode: Path,
    production_mode: str,
    target_release_bar: str,
    approved_by: str,
    note: str,
    confirm_spend: bool,
) -> None:
    """Approve live provider generation/render execution for a selected candidate."""

    if not confirm_spend:
        raise click.UsageError("--confirm-spend is required to approve a live provider run")
    try:
        path = write_live_provider_approval(
            episode,
            options=ReleaseCandidateOptions(
                production_mode=production_mode,  # type: ignore[arg-type]
                target_release_bar=target_release_bar,  # type: ignore[arg-type]
            ),
            note=note,
            approved_by=approved_by,
        )
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    payload = _read_json(path)
    context = PipelineContext(project_root=episode, episode_id=episode.name)
    click.secho("live provider approval: recorded", fg="green")
    click.echo(f"approval: {context.project.relative_path(path)}")
    click.echo(f"scope: {payload['approval_scope']}")
    click.echo(f"not publish approval: {str(bool(payload['not_publish_approval'])).lower()}")
    click.echo(f"planned run: {payload['planned_run_command']}")
    click.echo(f"planned release bar: {payload['planned_release_bar_command']}")


@v2_proof_group.command(name="video")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--min-duration-sec",
    default=360.0,
    show_default=True,
    type=click.FloatRange(min=1.0),
    help="Minimum proof timeline duration.",
)
@click.option(
    "--max-duration-sec",
    default=600.0,
    show_default=True,
    type=click.FloatRange(min=1.0),
    help="Maximum proof timeline duration.",
)
@click.option(
    "--run-pilot",
    is_flag=True,
    help="Run the zero-warning pilot command before validating proof readiness.",
)
def v2_proof_video_cmd(
    episode: Path,
    min_duration_sec: float,
    max_duration_sec: float,
    run_pilot: bool,
) -> None:
    """Validate that an episode satisfies the Gate 10 proof-video contract."""

    if min_duration_sec > max_duration_sec:
        raise click.UsageError("--min-duration-sec cannot be greater than --max-duration-sec")
    if not episode.exists():
        raise click.ClickException(f"proof episode is missing: {episode}")
    if run_pilot:
        _run_pipeline_or_exit(episode, require_zero_warning_review=True, failure_label="proof")
    context = PipelineContext(
        project_root=episode, episode_id=episode.name, settings=_v2_project_settings(episode)
    )
    report = evaluate_proof_video_gate(
        context,
        min_duration_sec=min_duration_sec,
        max_duration_sec=max_duration_sec,
    )
    click.secho(f"proof video: {episode.name}", fg="green" if report.passed else "red")
    click.echo(f"status: {report.status}")
    click.echo(
        f"duration: {report.duration_sec:.1f}s"
        if report.duration_sec is not None
        else "duration: -"
    )
    click.echo(f"final: {report.final_output_path or '-'}")
    click.echo(
        f"voiceover: {_proof_metadata_status(report.metadata.get('voiceover'), key='source')}"
    )
    click.echo(f"visual media: {_proof_visual_media_status(report.metadata.get('media'))}")
    click.echo(f"visual quality: {_proof_metadata_status(report.metadata.get('visual_quality'))}")
    click.echo(f"audio mix: {_proof_metadata_status(report.metadata.get('audio_mix'))}")
    click.echo(
        f"source grounding: {_proof_metadata_status(report.metadata.get('source_grounding'))}"
    )
    click.echo(f"errors: {report.metadata.get('error_count', 0)}")
    report_path = context.manifests.write_json(
        context.cache.review_artifact("proof-video"), _proof_report_payload(report)
    )
    click.echo(f"proof report: {context.project.relative_path(report_path)}")
    for finding in report.findings:
        artifact = f" artifact={finding.artifact}" if finding.artifact else ""
        click.echo(f"- {finding.severity}: {finding.message}{artifact}")
        if finding.fix_hint:
            click.echo(f"  fix: {finding.fix_hint}")
    if not report.passed:
        raise SystemExit(1)


@v2_proof_group.command(name="assembly-dry-run")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--production-mode",
    type=click.Choice(("ffmpeg",)),
    default="ffmpeg",
    show_default=True,
    help="Renderer policy mode planned for the real proof run.",
)
@click.option(
    "--stop-after",
    type=click.Choice(("asset_decisions", "assets", "visual_quality")),
    default="assets",
    show_default=True,
    help="Last planning stage to execute during the no-spend dry run.",
)
@click.option(
    "--inherit-media/--no-inherit-media",
    default=True,
    show_default=True,
    help="Scan episode/channel media folders before generation.",
)
@click.option(
    "--strict", is_flag=True, help="Exit non-zero if media/planning readiness is blocked."
)
def v2_proof_assembly_dry_run_cmd(
    episode: Path,
    production_mode: str,
    stop_after: str,
    inherit_media: bool,
    strict: bool,
) -> None:
    """Run a no-spend proof dry run through media selection and asset import."""

    if not episode.exists():
        raise click.ClickException(f"proof episode is missing: {episode}")
    settings = _v2_project_settings(episode, production_mode=production_mode)
    if inherit_media:
        inputs = dict(settings.get("inputs") or {})
        inputs["inherit_channel_existing_assets"] = True
        settings["inputs"] = inputs
    context = PipelineContext(project_root=episode, episode_id=episode.name, settings=settings)
    options = ProductionPipelineOptions(
        production_mode=production_mode,  # type: ignore[arg-type]
        include_review=False,
        asset_provider=PlaceholderAssetProvider(image_provider=ImportedImageProvider()),
        continuity_quality_enabled=_v2_continuity_quality_enabled(settings),
        enforce_continuity_quality=_v2_continuity_quality_enforced(settings),
        continuity_repair_max_attempts=_v2_continuity_shot_repair_attempts(settings),
        agents=_v2_agent_registry_for_settings(
            settings, project_settings(click.get_current_context())
        ),
    )
    try:
        state = _run_production_until(context, options=options, stop_after=stop_after)
    except (
        TimingAlignmentError,
        VisualQualityError,
        VisualRepairError,
        MotionQualityStageError,
    ) as exc:
        raise click.ClickException(str(exc)) from exc

    report = _proof_assembly_dry_run_payload(
        context=context,
        state=state,
        stop_after=stop_after,
        production_mode=production_mode,
        inherit_media=inherit_media,
    )
    report_path = context.manifests.write_json(
        context.cache.review_artifact("proof-assembly-dry-run"), report
    )
    click.secho(
        f"proof assembly dry-run: {report['status']}",
        fg="green" if report["status"] == "ready_for_provider_render" else "red",
    )
    click.echo(f"stopped after: {stop_after}")
    click.echo(
        "visual media: "
        f"real={report['media']['real_visual_asset_count']} "
        f"placeholder={report['media']['placeholder_visual_asset_count']} "
        f"imported={report['media']['imported_visual_asset_count']} "
        f"cached={report['media']['cached_visual_asset_count']}"
    )
    decisions = report["asset_decisions"]
    click.echo(
        "asset decisions: "
        f"import={decisions['import_count']} generate={decisions['generate_count']} "
        f"cache={decisions['cache_count']} blocked={decisions['blocked_count']}"
    )
    click.echo(f"expected full-proof blockers: {len(report['expected_full_proof_blockers'])}")
    click.echo(f"report: {context.project.relative_path(report_path)}")
    for issue in report["blocking_issues"]:
        click.echo(f"- blocker: {issue}")
    if strict and report["status"] != "ready_for_provider_render":
        raise SystemExit(1)


def _proof_report_payload(report) -> dict:
    return {
        "kind": "obify.v2.proof_video_report",
        "status": report.status,
        "duration_sec": report.duration_sec,
        "final_output_path": report.final_output_path,
        "metadata": report.metadata,
        "findings": tuple(asdict(finding) for finding in report.findings),
    }


def _proof_metadata_status(value, *, key: str = "status") -> str:
    if not isinstance(value, dict):
        return "-"
    if key in value:
        status = value.get(key)
    elif "ready" in value:
        status = "ready" if value.get("ready") else "blocked"
    elif "present" in value:
        status = "present" if value.get("present") else "missing"
    else:
        status = "-"
    return str(status)


def _proof_visual_media_status(value) -> str:
    if not isinstance(value, dict):
        return "-"
    return (
        f"real={value.get('real_visual_asset_count', 0)} "
        f"placeholder={value.get('placeholder_visual_asset_count', 0)} "
        f"imported={value.get('imported_visual_asset_count', 0)} "
        f"cached={value.get('cached_visual_asset_count', 0)}"
    )


def _proof_assembly_dry_run_payload(
    *,
    context: PipelineContext,
    state: PipelineState,
    stop_after: str,
    production_mode: str,
    inherit_media: bool,
) -> dict:
    proof_report = evaluate_proof_video_gate(context)
    media = _dry_run_media_summary(state)
    decisions = _dry_run_asset_decision_summary(state)
    blocking_issues = list(_dry_run_blocking_issues(media, decisions))
    status = "ready_for_provider_render" if not blocking_issues else "blocked"
    return {
        "kind": "obify.v2.proof_assembly_dry_run",
        "status": status,
        "episode": context.episode_id,
        "production_mode": production_mode,
        "stop_after": stop_after,
        "inherit_channel_existing_assets": inherit_media,
        "media": media,
        "asset_decisions": decisions,
        "source_paths": tuple(_dry_run_source_paths(state)),
        "blocking_issues": tuple(blocking_issues),
        "expected_full_proof_blockers": tuple(
            {
                "message": finding.message,
                "artifact": finding.artifact,
                "fix_hint": finding.fix_hint,
            }
            for finding in proof_report.findings
        ),
        "next_action": (
            "Run the real provider-backed proof/produce command."
            if status == "ready_for_provider_render"
            else "Fix dry-run blockers, then rerun proof assembly-dry-run."
        ),
    }


def _dry_run_media_summary(state: PipelineState) -> dict:
    visual_assets = tuple(
        asset
        for asset in (state.assets.assets if state.assets is not None else ())
        if asset.kind in {"image", "video"} and asset.metadata.get("publish_thumbnail") is not True
    )
    imported_count = sum(1 for asset in visual_assets if asset.metadata.get("imported") is True)
    cached_count = sum(1 for asset in visual_assets if asset.metadata.get("cached") is True)
    placeholder_count = sum(
        1 for asset in visual_assets if asset.metadata.get("placeholder") is True
    )
    return {
        "visual_asset_count": len(visual_assets),
        "real_visual_asset_count": len(visual_assets) - placeholder_count,
        "placeholder_visual_asset_count": placeholder_count,
        "imported_visual_asset_count": imported_count,
        "cached_visual_asset_count": cached_count,
    }


def _dry_run_asset_decision_summary(state: PipelineState) -> dict:
    all_decisions = state.asset_decisions.decisions if state.asset_decisions is not None else ()
    decisions = tuple(
        decision
        for decision in all_decisions
        if decision.asset_kind in {"image", "video"}
        and decision.metadata.get("publish_thumbnail") is not True
    )
    return {
        "total_decision_count": len(all_decisions),
        "decision_count": len(decisions),
        "import_count": sum(1 for decision in decisions if decision.kind == "import"),
        "generate_count": sum(1 for decision in decisions if decision.kind == "generate"),
        "cache_count": sum(1 for decision in decisions if decision.kind == "cache"),
        "blocked_count": sum(1 for decision in decisions if decision.kind == "blocked"),
        "repair_count": sum(1 for decision in decisions if decision.kind == "repair"),
    }


def _dry_run_source_paths(state: PipelineState) -> tuple[str, ...]:
    paths: list[str] = []
    if state.asset_decisions is not None:
        paths.extend(
            decision.source_path
            for decision in state.asset_decisions.decisions
            if decision.kind == "import" and decision.source_path
        )
    if state.assets is not None:
        paths.extend(
            str(asset.metadata.get("source_path"))
            for asset in state.assets.assets
            if asset.metadata.get("source_path")
        )
    return tuple(dict.fromkeys(paths))


def _dry_run_blocking_issues(media: dict, decisions: dict) -> tuple[str, ...]:
    issues: list[str] = []
    if decisions["blocked_count"]:
        issues.append(f"{decisions['blocked_count']} asset decision(s) are blocked.")
    if not decisions["import_count"]:
        issues.append("No external or existing visual media was selected before generation.")
    if media["visual_asset_count"] == 0:
        issues.append("No visual image/video asset was imported during the dry run.")
    if media["placeholder_visual_asset_count"]:
        issues.append(
            f"{media['placeholder_visual_asset_count']} placeholder visual asset(s) remain."
        )
    return tuple(issues)


@v2_group.command(name="package")
@click.argument("episode", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.pass_context
def v2_package_cmd(ctx: click.Context, episode: Path) -> None:
    """Regenerate packaging and three thumbnail finalists without rendering the video."""

    episode = _resolve_plan_episode_path(
        episode,
        content_root=project_settings(ctx).content_root,
    )
    context, options = _guided_pipeline_context_and_options(
        ctx,
        episode,
        title=None,
        prompt=None,
        prompt_file=None,
        production_mode=None,
        execute_render=False,
        require_rendered_assembly=False,
        include_review=False,
        stop_after="upload_package",
    )
    try:
        state = load_state_from_plans(context)
    except PipelineRehydrationError as exc:
        raise click.ClickException(
            f"package needs a persisted plan; run obify plan first: {exc}"
        ) from exc
    state = UploadPackageStage(agents=options.agents).run(context, state)
    if state.publish_package is None:
        raise click.ClickException("package could not build a publish package from persisted state")
    from obify.quality.thumbnails import generate_thumbnail_candidates
    from obify.quality.publisher import write_publish_package
    from obify.quality.packaging import review_rendered_packaging

    package = generate_thumbnail_candidates(
        context,
        state.publish_package,
        provider=options.asset_provider,
    )
    package = review_rendered_packaging(context, package, agents=options.agents)
    state = state.with_publish_package(package)
    PipelineStatePersistence().persist(context, state, stage_name="assets")
    write_publish_package(context, state)
    click.secho("packaging: generated and ranked 3 title-thumbnail finalists", fg="green")
    click.echo(f"selected title: {package.title}")
    click.echo(f"selected thumbnail: {package.selected_thumbnail_path}")
    click.echo(f"handoff: {context.project.dist_dir / 'upload' / 'publish.md'}")

@v2_group.command(name="plan")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--title", default=None, help="Episode title. Defaults to the episode directory name."
)
@click.option("--prompt", default=None, help="Source/editorial prompt for the episode.")
@click.option(
    "--prompt-file",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="Read the source/editorial prompt from a text file.",
)
@click.option(
    "--production-mode",
    type=click.Choice(("ffmpeg",)),
    default=None,
    help="Renderer policy mode. Defaults to episode/channel config, then ffmpeg.",
)
@click.pass_context
def v2_plan_cmd(
    ctx: click.Context,
    episode: Path,
    title: str | None,
    prompt: str | None,
    prompt_file: Path | None,
    production_mode: str | None,
) -> None:
    """Plan the video: research, brief, script, and scenes."""

    run_guided_plan_entrypoint(
        ctx,
        episode,
        title=title,
        prompt=prompt,
        prompt_file=prompt_file,
        production_mode=production_mode,
    )


def _resolve_plan_episode_path(
    episode: Path,
    *,
    content_root: Path,
    allow_uninitialized: bool = False,
) -> Path:
    requested = episode.expanduser()
    direct = requested.resolve()
    if (direct / "obify.yaml").is_file():
        return direct

    root = content_root.expanduser().resolve()
    candidates: list[Path] = []
    if not requested.is_absolute():
        candidates.append((root / requested).resolve())
    channels_root = root / "channels"
    if channels_root.is_dir():
        candidates.extend(
            path.resolve() for path in sorted(channels_root.glob(f"*/videos/{requested.name}"))
        )
    initialized = tuple(
        dict.fromkeys(path for path in candidates if (path / "obify.yaml").is_file())
    )
    if len(initialized) == 1:
        return initialized[0]
    if len(initialized) > 1:
        choices = "\n".join(f"- {path}" for path in initialized)
        raise click.ClickException(
            f"Episode name {requested.name!r} exists in multiple channels. "
            f"Use one complete episode path:\n{choices}"
        )
    if allow_uninitialized:
        return direct
    raise click.ClickException(
        f"Not an initialized Obify episode: {direct}. "
        "Use the complete episode path shown by `obify next-video`, or provide --prompt "
        "when intentionally planning a new standalone directory."
    )


def run_guided_plan_entrypoint(
    ctx: click.Context,
    episode: Path,
    *,
    title: str | None = None,
    prompt: str | None = None,
    prompt_file: Path | None = None,
    production_mode: str | None = None,
) -> None:
    """Run the shared guided planning workflow for creator-facing commands."""

    direct_episode = episode.expanduser().resolve()
    episode = _resolve_plan_episode_path(
        episode,
        content_root=project_settings(ctx).content_root,
        allow_uninitialized=prompt is not None or prompt_file is not None,
    )
    if episode != direct_episode:
        click.secho(f"Resolved episode: {episode}", fg="cyan")

    context, options = _guided_pipeline_context_and_options(
        ctx,
        episode,
        title=title,
        prompt=prompt,
        prompt_file=prompt_file,
        production_mode=production_mode,
        execute_render=False,
        require_rendered_assembly=False,
        include_review=False,
        stop_after="preproduction_checkpoint",
    )
    try:
        result = _run_guided_until(
            context, options=options, stop_after="preproduction_checkpoint", label="plan"
        )
    except Exception:
        _write_partial_plan_cost_report(context)
        _print_plan_cost_command_summary(context)
        raise
    plan_quality = result.artifacts.get("plan_quality", {})
    plan_cost = result.artifacts.get("plan_cost", {})
    _print_command_result_header("planned")
    click.echo(f"script: {len(result.script.segments) if result.script else 0} segment(s)")
    click.echo(f"scenes: {len(result.scenes)}")
    _print_plan_quality_command_summary(plan_quality)
    _print_plan_cost_command_summary(context, plan_cost if isinstance(plan_cost, dict) else None)
    _print_agent_latency_command_summary(context)
    _print_upload_package_summary(context, result.publish_package)
    checkpoint = result.artifacts.get(CHECKPOINT_ARTIFACT, {})
    _print_preproduction_checkpoint_summary(
        context,
        checkpoint if isinstance(checkpoint, dict) else None,
        include_next=False,
    )
    if plan_quality.get("status") == "approved" and isinstance(checkpoint, dict):
        click.echo(f"next: {checkpoint.get('next_action') or f'obify prepare {episode}'}")
    else:
        click.echo(
            f"next: inspect {context.cache.plan_artifact('plan-quality')}, then rerun obify plan {episode}"
        )


@v2_preproduction_group.command(name="summary")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
def v2_preproduction_summary_cmd(episode: Path) -> None:
    """Show the creator decision contract before media production."""

    context, state = _preproduction_context_and_state(episode)
    checkpoint = build_preproduction_checkpoint(context, state)
    forecast = checkpoint["cost"]["forecast"]
    updated = state.with_artifact(FORECAST_ARTIFACT, forecast).with_artifact(
        CHECKPOINT_ARTIFACT, checkpoint
    )
    context.manifests.write_json(context.cache.plan_artifact(FORECAST_PLAN), forecast)
    context.manifests.write_json(context.cache.plan_artifact(CHECKPOINT_PLAN), checkpoint)
    PipelineStatePersistence().persist(
        context,
        updated,
        stage_name="preproduction_checkpoint",
        prune_missing_plans=False,
    )
    _print_preproduction_checkpoint_summary(context, checkpoint)


@v2_preproduction_group.command(name="approve")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--note", required=True, help="Why this plan is approved for production.")
@click.option("--reviewer", default="creator", show_default=True)
def v2_preproduction_approve_cmd(episode: Path, note: str, reviewer: str) -> None:
    """Approve the current fingerprinted plan for media production."""

    context, state = _preproduction_context_and_state(episode)
    try:
        updated = apply_preproduction_decision(
            context,
            state,
            decision="approved",
            note=note,
            reviewer=reviewer,
        )
    except (PreProductionApprovalError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    PipelineStatePersistence().persist(
        context,
        updated,
        stage_name="preproduction_approval",
        prune_missing_plans=False,
    )
    click.secho(f"pre-production approved: {episode.name}", fg="green")
    _print_preproduction_checkpoint_summary(
        context,
        updated.artifacts[CHECKPOINT_ARTIFACT],
    )


@v2_preproduction_group.command(name="request-revision")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--note", required=True, help="What must change before production.")
@click.option("--reviewer", default="creator", show_default=True)
def v2_preproduction_request_revision_cmd(
    episode: Path,
    note: str,
    reviewer: str,
) -> None:
    """Reject the current plan and record the requested revision."""

    context, state = _preproduction_context_and_state(episode)
    updated = apply_preproduction_decision(
        context,
        state,
        decision="revision_requested",
        note=note,
        reviewer=reviewer,
    )
    PipelineStatePersistence().persist(
        context,
        updated,
        stage_name="preproduction_approval",
        prune_missing_plans=False,
    )
    click.secho(f"pre-production revision requested: {episode.name}", fg="yellow")
    _print_preproduction_checkpoint_summary(
        context,
        updated.artifacts[CHECKPOINT_ARTIFACT],
    )


def _preproduction_context_and_state(
    episode: Path,
) -> tuple[PipelineContext, PipelineState]:
    settings = _v2_project_settings(episode)
    context = PipelineContext(
        project_root=episode,
        episode_id=episode.name,
        settings=settings,
    )
    state = _load_required_pipeline_state(
        context,
        command="preproduction",
        episode=episode,
    )
    return context, state


@v2_group.command(name="prepare")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--production-mode",
    type=click.Choice(("ffmpeg",)),
    default=None,
    help="Renderer policy mode. Defaults to episode/channel config, then ffmpeg.",
)
@click.pass_context
def v2_prepare_cmd(ctx: click.Context, episode: Path, production_mode: str | None) -> None:
    """Prepare production: voice timing, visuals, sound, and assets."""

    context, options = _guided_pipeline_context_and_options(
        ctx,
        episode,
        production_mode=production_mode,
        execute_render=False,
        require_rendered_assembly=False,
        include_review=False,
        stop_after="motion",
    )
    initial_state = _load_required_pipeline_state(context, command="prepare", episode=episode)
    initial_state = _approve_preproduction_when_preparing(context, initial_state)
    result = _run_guided_until(
        context,
        options=options,
        stop_after="motion",
        label="prepare",
        initial_state=initial_state,
        start_after="upload_package",
    )
    asset_count = len(result.assets.assets) if result.assets else 0
    _print_command_result_header("prepared")
    click.echo(
        f"voiceover: {result.timing.voiceover.provider if result.timing and result.timing.voiceover else '-'}"
    )
    click.echo(f"duration: {result.timing.duration_sec:.1f}s" if result.timing else "duration: -")
    click.echo(f"assets: {asset_count}")
    _print_visual_output_command_summary(result)
    _print_upload_package_summary(context, result.publish_package)
    _print_motion_prepare_command_summary(result)
    _print_command_next("render", episode)


def _approve_preproduction_when_preparing(
    context: PipelineContext,
    state: PipelineState,
) -> PipelineState:
    """Treat an explicit prepare command as creator approval for a ready checkpoint."""

    checkpoint = build_preproduction_checkpoint(context, state)
    if checkpoint.get("approval_required") is not True:
        return state
    if checkpoint.get("approval_status") == "approved":
        return state
    if not checkpoint.get("ready"):
        return state
    updated = apply_preproduction_decision(
        context,
        state,
        decision="approved",
        note="Creator proceeded to prepare; approved for production.",
        reviewer="creator",
    )
    PipelineStatePersistence().persist(
        context,
        updated,
        stage_name="preproduction_approval",
        prune_missing_plans=False,
    )
    approved_checkpoint = updated.artifacts.get(CHECKPOINT_ARTIFACT, {})
    if isinstance(approved_checkpoint, dict):
        click.secho(
            "pre-production approved: recorded from prepare command",
            fg="green",
        )
        click.echo(
            f"pre-production approval: required=true status={approved_checkpoint.get('approval_status', 'approved')}"
        )
    return updated


@v2_group.command(name="render")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--production-mode",
    type=click.Choice(("ffmpeg",)),
    default=None,
    help="Renderer policy mode. Defaults to episode/channel config, then ffmpeg.",
)
@click.pass_context
def v2_render_cmd(ctx: click.Context, episode: Path, production_mode: str | None) -> None:
    """Render the video: render jobs, assembly, audio mix, and captions."""

    context, options = _guided_pipeline_context_and_options(
        ctx,
        episode,
        production_mode=production_mode,
        execute_render=True,
        require_rendered_assembly=True,
        include_review=False,
        stop_after="subtitles",
    )
    initial_state = _load_required_pipeline_state(context, command="render", episode=episode)
    result = _run_guided_until(
        context,
        options=options,
        stop_after="subtitles",
        label="render",
        initial_state=initial_state,
        start_after="visual_repair",
    )
    final_output = result.assembly.output_path if result.assembly else None
    failed_render_jobs = tuple(
        job for job in (result.render.jobs if result.render else ()) if job.status == "failed"
    )
    final_status = result.assembly.metadata.get("final_output_status") if result.assembly else None
    render_status = (
        "rendered" if not failed_render_jobs and final_status in {None, "assembled"} else "failed"
    )
    final_output_path = context.project.resolve(str(final_output)) if final_output else None
    _print_command_result_header(render_status)
    click.echo(f"final: {final_output or '-'}")
    if final_output_path is not None:
        click.echo(f"path: {final_output_path}")
    click.echo(f"segments: {len(result.assembly.segment_paths) if result.assembly else 0}")
    _print_visual_output_command_summary(result)
    _print_motion_render_command_summary(result)
    _print_final_video_command_summary(result)
    click.echo(
        f"audio mix: {result.assembly.metadata.get('audio_mix_status', '-') if result.assembly else '-'}"
    )
    click.echo(
        f"captions: {result.assembly.metadata.get('subtitle_status', '-') if result.assembly else '-'}"
    )
    if failed_render_jobs:
        click.echo(f"failed render jobs: {len(failed_render_jobs)}")
        for job in failed_render_jobs[:3]:
            click.echo(
                f"  - {job.job_id}: {job.metadata.get('error') or job.metadata.get('renderer_message') or 'render failed'}"
            )
    if final_status and final_status != "assembled":
        click.echo(f"final output status: {final_status}")
        error = result.assembly.metadata.get("final_output_error") if result.assembly else None
        if error:
            click.echo(f"final output error: {error}")
    if render_status == "rendered":
        _print_command_next("review", episode)
    else:
        click.echo("next: inspect cache/plans/render-plan.json and cache/renders")
    if render_status != "rendered":
        raise SystemExit(1)


def _print_command_start(
    command: str, episode: Path, *, production_mode: str | None = None
) -> None:
    click.secho(f"{_command_present_participle(command)}: {episode.name}", fg="green")
    if production_mode:
        click.echo(f"mode: {production_mode}")


def _print_command_result_header(status: str) -> None:
    click.secho(
        f"done: {status}",
        fg="green" if status in {"planned", "prepared", "rendered", "passed"} else "yellow",
    )


def _print_command_next(command: str, episode: Path) -> None:
    click.echo(f"next: obify {command} {episode}")


def _print_motion_prepare_command_summary(state: PipelineState) -> None:
    motion = state.motion
    if motion is None:
        click.echo("motion: disabled")
        return
    planned = len(motion.requests)
    skipped = motion.metadata.get("skipped_clip_count", 0)
    click.echo(
        "motion: "
        f"provider={motion.provider} engine={_motion_provider_engine(motion.provider)} "
        f"planned={planned} skipped={skipped}"
    )


def _print_visual_output_command_summary(state: PipelineState) -> None:
    assets = state.assets
    if assets is None:
        return
    metadata = assets.metadata
    same_aspect_reused = int(metadata.get("output_same_aspect_reused_asset_count") or 0)
    aspect_changed = int(metadata.get("output_aspect_stale_asset_count") or 0)
    if same_aspect_reused <= 0 and aspect_changed <= 0:
        return
    click.echo(
        f"visual output: reusing same-aspect assets={same_aspect_reused}; "
        f"aspect changed, regenerating visuals={aspect_changed}"
    )


def _print_final_video_command_summary(state: PipelineState) -> None:
    assembly = state.assembly
    if assembly is None:
        return
    metadata = assembly.metadata
    target = metadata.get("final_output_target")
    normalization = metadata.get("final_output_normalization")
    if not isinstance(target, dict) and not isinstance(normalization, dict):
        return
    width = target.get("width") if isinstance(target, dict) else None
    height = target.get("height") if isinstance(target, dict) else None
    fps = target.get("fps") if isinstance(target, dict) else None
    source = target.get("source") if isinstance(target, dict) else None
    status = normalization.get("status") if isinstance(normalization, dict) else "native"
    mode = normalization.get("mode") if isinstance(normalization, dict) else "native"
    reason = normalization.get("reason") if isinstance(normalization, dict) else "native_match"
    normalization_label = mode if status == "normalized" else status
    size = f"{width}x{height}@{fps}" if width and height and fps else "native"
    click.echo(
        f"final video: target={size} source={source or '-'} "
        f"normalization={normalization_label} reason={reason}"
    )


def _print_motion_render_command_summary(state: PipelineState) -> None:
    motion = state.motion
    if motion is None:
        click.echo("motion render: disabled")
        return
    metadata = motion.metadata
    total = len(motion.requests)
    reused = int(metadata.get("motion_render_reused_count") or 0)
    rendered = int(metadata.get("motion_render_new_count") or 0)
    failed = int(metadata.get("motion_render_failed_count") or 0)
    quality = motion.quality.status if motion.quality is not None else "skipped"
    click.echo(
        "motion render: "
        f"provider={motion.provider} engine={_motion_provider_engine(motion.provider)} "
        f"clips={total} reused={reused} rendered={rendered} failed={failed} quality={quality}"
    )
    if _motion_uses_output_contract(motion):
        click.echo("motion cache: quality changes reuse same-aspect clips; aspect changes rerender")


def _motion_uses_output_contract(motion) -> bool:
    if isinstance(motion.metadata.get("output_spec"), dict):
        return True
    return any(
        isinstance(getattr(request, "metadata", None), dict)
        and isinstance(request.metadata.get("output_spec"), dict)
        for request in motion.requests
    )


def _motion_provider_engine(provider: object) -> str:
    value = str(provider or "").strip().lower()
    if value == "depthflow":
        return "local"
    if value == "fal":
        return "cloud"
    return "custom" if value else "-"


def _command_present_participle(command: str) -> str:
    labels = {
        "plan": "Planning",
        "prepare": "Preparing",
        "render": "Rendering",
        "review": "Reviewing",
        "produce": "Producing",
    }
    return labels.get(command, "Running")


def _float_or_none(value: object) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


@v2_group.command(name="produce")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--title", default=None, help="Episode title. Defaults to the episode directory name."
)
@click.option("--prompt", default=None, help="Source/editorial prompt for the episode.")
@click.option(
    "--prompt-file",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="Read the source/editorial prompt from a text file.",
)
@click.option(
    "--production-mode",
    type=click.Choice(("ffmpeg",)),
    default=None,
    help="Renderer policy mode. Defaults to episode/channel config, then ffmpeg.",
)
@click.option(
    "--repair-attempts",
    type=click.IntRange(1, 5),
    default=None,
    help="Maximum automatic visual repair attempts. Defaults to at least 2 for produce.",
)
@click.pass_context
def v2_produce_cmd(
    ctx: click.Context,
    episode: Path,
    title: str | None,
    prompt: str | None,
    prompt_file: Path | None,
    production_mode: str | None,
    repair_attempts: int | None,
) -> None:
    """Produce a creator-review draft from an idea, story, script, or episode config."""

    settings = _v2_project_settings(
        episode,
        title=title,
        prompt=prompt,
        prompt_file=prompt_file,
        production_mode=production_mode,
    )
    selected_mode = settings["production_mode"]
    click.secho(f"Producing: {episode.name}", fg="green")
    click.echo(f"production mode: {selected_mode}")
    context = PipelineContext(project_root=episode, episode_id=episode.name, settings=settings)
    system_settings = project_settings(ctx)
    readiness_policy = load_readiness_policy(settings)
    media_ready_required = (
        _requires_media_ready(settings, cli_required=False) or readiness_policy.require_media_ready
    )
    if media_ready_required:
        media_context, _sources, payload, report_path = _inspect_media_sources(
            episode, settings=settings
        )
        _print_media_source_report_summary(media_context, report_path=report_path)
        if payload["issue_count"]:
            click.secho("produce failed: configured media sources are not ready.", fg="red")
            click.echo(f"media issues: {payload['issue_count']}")
            click.echo(f"media report: {media_context.project.relative_path(report_path)}")
            raise SystemExit(1)
    options = ProductionPipelineOptions(
        production_mode=selected_mode,
        execute_render=True,
        require_rendered_assembly=True,
        include_review=True,
        research_provider=_v2_research_provider_for_settings(settings, system_settings),
        asset_provider=_v2_asset_provider_for_settings(settings, system_settings, context=context),
        voiceover_provider=_v2_voiceover_provider_for_settings(settings, system_settings),
        motion_providers=_v2_motion_providers_for_settings(
            system_settings, episode, context=context
        ),
        visual_quality_reviewer=_v2_visual_quality_reviewer_for_settings(
            settings, system_settings, episode
        ),
        visual_quality_enabled=_v2_visual_quality_enabled(settings),
        continuity_quality_enabled=_v2_continuity_quality_enabled(settings),
        enforce_continuity_quality=_v2_continuity_quality_enforced(settings),
        continuity_repair_max_attempts=_v2_continuity_shot_repair_attempts(settings),
        require_visual_quality_review=_v2_visual_quality_enforced(settings)
        or readiness_policy.require_visual_quality_review,
        enforce_quality_reviewer=readiness_policy.enforce_quality_reviewer,
        readiness_policy=readiness_policy,
        visual_repair_max_attempts=repair_attempts
        or max(2, _v2_visual_repair_max_attempts(settings)),
        agents=_v2_agent_registry_for_settings(settings, system_settings),
        renderers=_v2_renderers_for_cli(ctx),
        progress=create_cli_progress_reporter(label="produce", settings=settings),
        progress_label="produce",
    )
    try:
        result = run_production_pipeline(context, options=options)
    except PreProductionApprovalError as exc:
        click.secho(f"produce blocked by pre-production approval: {exc}", fg="red")
        click.echo(f"checkpoint: {context.cache.plan_artifact(CHECKPOINT_PLAN)}")
        raise SystemExit(1) from exc
    except MotionQualityStageError as exc:
        click.secho(f"produce blocked by motion quality: {exc}", fg="red")
        click.echo(
            "Inspect cache/plans/motion-quality.json and rerun render after motion outputs are fixed."
        )
        raise SystemExit(1) from exc
    except (VisualQualityError, VisualRepairError) as exc:
        click.secho(f"produce blocked by visual quality: {exc}", fg="red")
        click.echo(
            "Obify could not complete the automatic visual repair loop. Inspect visual-quality-plan.json."
        )
        raise SystemExit(1) from exc
    except TimingAlignmentError as exc:
        click.secho(f"produce blocked by voiceover timing: {exc}", fg="red")
        click.echo(
            "Voiceover timing must be aligned before render. Inspect voiceover-alignment.json."
        )
        raise SystemExit(1) from exc
    except (
        ElevenLabsProviderError,
        ElevenLabsAudioProviderError,
        FalImageProviderError,
        OpenAIVisionReviewError,
    ) as exc:
        click.secho(f"produce failed by provider: {exc}", fg="red")
        click.echo("Retry after the provider recovers, or resume from the latest persisted stage.")
        raise SystemExit(1) from exc

    summary_path = _write_produce_summary(context, result, production_mode=selected_mode)
    summary = _read_json(summary_path)
    click.echo(f"status: {summary['status']}")
    click.echo(f"final video: {summary.get('final_output_path') or '-'}")
    click.echo(f"review: {summary['review']['status']} - {summary['review']['summary']}")
    repairs = summary["auto_repair"]
    click.echo(
        "auto repairs: "
        f"visual_attempts={repairs['visual_attempt_count']} "
        f"selected_visual_repairs={repairs['selected_visual_repair_count']} "
        f"audio_mix={repairs['audio_mix_status']}"
    )
    click.echo(f"unresolved issues: {summary['unresolved_issue_count']}")
    for issue in list(summary["unresolved_issues"])[:3]:
        click.echo(f"- {issue['severity']} {issue['category']}: {issue['message']}")
    click.echo(f"summary: {context.project.relative_path(summary_path)}")
    click.echo(f"next: {summary['next_action']}")


@v2_review_group.command(name="summary", hidden=True)
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.pass_context
def v2_review_summary_cmd(ctx: click.Context, episode: Path) -> None:
    """Review the latest rendered draft and show creator actions."""

    settings = _v2_project_settings(episode)
    context = PipelineContext(project_root=episode, episode_id=episode.name, settings=settings)
    _print_command_start("review", episode)
    try:
        state = load_state_from_plans(context)
    except PipelineRehydrationError as exc:
        raise click.ClickException(
            f"review requires existing plans. Run `obify render {episode}` first. {exc}"
        ) from exc
    readiness_policy = load_readiness_policy(settings)
    result = PipelineOrchestrator(
        [
            ReviewStage(
                agents=_v2_agent_registry_for_settings(settings, project_settings(ctx)),
                enforce_quality_reviewer=readiness_policy.enforce_quality_reviewer,
            )
        ],
        progress=create_cli_progress_reporter(label="review", settings=settings),
        progress_label="review",
    ).run(context, state)
    review = result.review
    _print_command_result_header("passed" if review and review.passed else "needs_attention")
    click.echo(f"review: {review.summary if review else '-'}")
    actions_payload = build_creator_review_actions(episode)
    click.echo(f"final: {actions_payload.get('final_output_path') or '-'}")
    _print_upload_package_summary(context, result.publish_package)
    click.echo(f"unresolved issues: {actions_payload['unresolved_issue_count']}")
    click.echo("actions:")
    for action in actions_payload["actions"]:
        marker = "ready" if action["enabled"] else "not now"
        click.echo(f"- {action['id']}: {marker}")
        if action["enabled"]:
            click.echo(f"  command: {action['command']}")
    click.echo(f"next: {actions_payload['next_action']}")


@v2_review_group.command(name="actions")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
def v2_review_actions_cmd(episode: Path) -> None:
    """Show simple creator actions for the latest produced draft."""

    actions_payload = build_creator_review_actions(episode)
    click.secho(f"creator review: {episode.name}", fg="green")
    click.echo(f"status: {actions_payload['status']}")
    click.echo(f"final video: {actions_payload.get('final_output_path') or '-'}")
    context = PipelineContext(
        project_root=episode, episode_id=episode.name, settings=_v2_project_settings(episode)
    )
    _print_upload_package_summary(context)
    click.echo(f"unresolved issues: {actions_payload['unresolved_issue_count']}")
    click.echo("actions:")
    for action in actions_payload["actions"]:
        marker = "ready" if action["enabled"] else "not now"
        click.echo(f"- {action['id']}: {marker}")
        click.echo(f"  {action['label']}: {action['reason']}")
        if action["enabled"]:
            click.echo(f"  command: {action['command']}")
    click.echo(f"next: {actions_payload['next_action']}")


@v2_review_group.command(name="approve")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--note",
    required=True,
    help="Short creator approval note after watching the final video.",
)
def v2_review_approve_cmd(episode: Path, note: str) -> None:
    """Approve a produced draft after creator review."""

    _write_creator_review_decision(episode, decision="approve_with_notes", note=note)


@v2_review_group.command(name="request-revision")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--note",
    required=True,
    help="Short description of what should change before publishing.",
)
def v2_review_request_revision_cmd(episode: Path, note: str) -> None:
    """Record a creator revision request for a produced draft."""

    _write_creator_review_decision(episode, decision="revision_requested", note=note)


@v2_research_group.command(name="import")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.argument("source_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
def v2_research_import_cmd(episode: Path, source_file: Path) -> None:
    """Import a manual YAML/JSON ResearchDossier into an episode."""

    try:
        summary = import_research_dossier(episode, source_file)
    except ResearchDossierImportError as exc:
        raise click.ClickException(str(exc)) from exc
    click.secho(f"research imported: {episode.name}", fg="green")
    _print_research_summary(summary)
    click.echo(f"path: {summary['path']}")
    if summary["ready_for_source_grounding"]:
        click.echo("next: obify produce <episode>")
    else:
        click.echo("next: add sources/claims, then import again")


@v2_research_group.command(name="inspect")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
def v2_research_inspect_cmd(episode: Path) -> None:
    """Inspect the persisted ResearchDossier for an episode."""

    summary = research_dossier_summary(load_episode_research_dossier(episode))
    click.secho(
        f"research: {episode.name}",
        fg="green" if summary["ready_for_source_grounding"] else "yellow",
    )
    _print_research_summary(summary)
    if summary["ready_for_source_grounding"]:
        click.echo("next: obify produce <episode>")
    elif summary["status"] in {"needs_synthesis", "needs_normalization"}:
        click.echo("next: obify research normalize <episode>")
    else:
        click.echo("next: obify research import <episode> <source-file>")


@v2_research_group.command(name="discover")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--query", default=None, help="Override the research search query.")
@click.option("--max-results", type=click.IntRange(1, 20), default=8, show_default=True)
@click.option(
    "--search-depth",
    type=click.Choice(("basic", "advanced")),
    default="advanced",
    show_default=True,
)
@click.pass_context
def v2_research_discover_cmd(
    ctx: click.Context,
    episode: Path,
    query: str | None,
    max_results: int,
    search_depth: str,
) -> None:
    """Discover source candidates with Tavily before deep research."""

    system_settings = project_settings(ctx)
    settings = _v2_project_settings(episode)
    provider = TavilyResearchProvider(
        api_key=system_settings.providers.tavily.api_key,
        query=query,
        max_results=max_results,
        search_depth=search_depth,
    )
    context = PipelineContext(project_root=episode, episode_id=episode.name, settings=settings)
    try:
        dossier = provider.research(context, PipelineState())
    except TavilyResearchError as exc:
        raise click.ClickException(str(exc)) from exc
    if dossier is None:
        raise click.ClickException("Tavily research discovery did not return a dossier.")
    summary = persist_research_dossier(episode, dossier)
    click.secho(f"research discovered: {episode.name}", fg="green")
    _print_research_summary(summary)
    click.echo(f"path: {summary['path']}")
    if summary["ready_for_source_grounding"]:
        click.echo("next: obify produce <episode>")
    else:
        click.echo("next: obify research deep <episode>")


@v2_research_group.command(name="normalize")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
def v2_research_normalize_cmd(episode: Path) -> None:
    """Normalize cached research into Obify's publish-ready ResearchDossier contract."""

    try:
        summary = normalize_episode_research_dossier(episode)
    except ResearchDossierNormalizeError as exc:
        raise click.ClickException(str(exc)) from exc
    click.secho(
        f"research normalized: {episode.name}",
        fg="green" if summary["ready_for_source_grounding"] else "yellow",
    )
    _print_research_summary(summary)
    click.echo(f"path: {summary['path']}")
    if summary["ready_for_source_grounding"]:
        click.echo("next: obify produce <episode>")
    else:
        click.echo(
            "next: add stronger source notes/claims, then run obify research normalize <episode> again"
        )


@v2_research_group.command(name="deep")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--query", default=None, help="Override the deep research query.")
@click.option("--report-type", default="deep", show_default=True)
@click.option("--tone", default=None, help="Optional GPT Researcher report tone.")
@click.option(
    "--timeout-sec",
    type=click.IntRange(30, 3600),
    default=None,
    help="Optional deep research timeout.",
)
@click.option(
    "--deep-research-breadth",
    type=click.IntRange(1, 12),
    default=None,
    help="Override GPT Researcher deep research breadth.",
)
@click.option(
    "--deep-research-depth",
    type=click.IntRange(1, 5),
    default=None,
    help="Override GPT Researcher deep research depth.",
)
@click.option(
    "--deep-research-concurrency",
    type=click.IntRange(1, 8),
    default=None,
    help="Override GPT Researcher deep research concurrency.",
)
@click.option(
    "--total-words",
    type=click.IntRange(500, 10000),
    default=None,
    help="Override GPT Researcher target report length.",
)
@click.option(
    "--complement-source-urls/--only-source-urls",
    default=True,
    show_default=True,
    help="When cached discovery URLs exist, also run broader web research instead of only summarizing those URLs.",
)
@click.pass_context
def v2_research_deep_cmd(
    ctx: click.Context,
    episode: Path,
    query: str | None,
    report_type: str,
    tone: str | None,
    timeout_sec: int | None,
    deep_research_breadth: int | None,
    deep_research_depth: int | None,
    deep_research_concurrency: int | None,
    total_words: int | None,
    complement_source_urls: bool,
) -> None:
    """Run GPT Researcher and persist a deep-research intermediate dossier."""

    system_settings = project_settings(ctx)
    settings = _v2_project_settings(episode)
    research_settings = (
        settings.get("research") if isinstance(settings.get("research"), dict) else {}
    )
    model_settings = _model_policy_settings(settings)
    model_research_settings = _model_research_settings(model_settings)
    research_sources = (
        research_settings.get("sources")
        if isinstance(research_settings.get("sources"), dict)
        else {}
    )
    research_limits = (
        research_settings.get("limits") if isinstance(research_settings.get("limits"), dict) else {}
    )
    configured_tone = _string_or_none(research_settings.get("tone"))
    configured_custom_prompt = _string_or_none(research_settings.get("custom_prompt"))
    configured_timeout = _bounded_int_setting(
        research_limits, "timeout_sec", minimum=30, maximum=3600
    ) or _bounded_int_setting(research_settings, "timeout_sec", minimum=30, maximum=3600)
    configured_complement = _bool_or_none(research_sources.get("complement_seed_urls"))
    if configured_complement is None:
        configured_complement = _bool_or_none(research_settings.get("complement_source_urls"))
    provider = GPTResearcherProvider(
        query=query,
        report_type=report_type,
        tone=tone or configured_tone,
        source_urls=_string_tuple(
            research_sources.get("seed_urls") or research_settings.get("source_urls")
        ),
        document_urls=_string_tuple(
            research_sources.get("documents") or research_settings.get("document_urls")
        ),
        query_domains=_string_tuple(
            research_sources.get("trusted_domains") or research_settings.get("query_domains")
        ),
        complement_source_urls=False
        if complement_source_urls is False
        else (configured_complement if configured_complement is not None else True),
        custom_prompt=configured_custom_prompt,
        profile=_string_or_none(research_settings.get("profile")),
        freshness=_string_or_none(research_settings.get("freshness")),
        timeout_sec=timeout_sec or configured_timeout,
        deep_research_breadth=deep_research_breadth
        or _bounded_int_setting(research_settings, "deep_research_breadth", minimum=1, maximum=12),
        deep_research_depth=deep_research_depth
        or _bounded_int_setting(research_settings, "deep_research_depth", minimum=1, maximum=5),
        deep_research_concurrency=deep_research_concurrency
        or _bounded_int_setting(
            research_settings, "deep_research_concurrency", minimum=1, maximum=8
        ),
        total_words=total_words
        or _bounded_int_setting(research_settings, "total_words", minimum=500, maximum=10000),
        max_iterations=_bounded_int_setting(
            research_limits, "max_iterations", minimum=1, maximum=20
        ),
        max_results_per_query=_bounded_int_setting(
            research_limits, "max_results_per_query", minimum=1, maximum=25
        ),
        scanner_model=_configured_model_name(
            model_settings, model_research_settings, "scanner", legacy_key="scanner_model"
        ),
        reasoning_model=_configured_model_name(
            model_settings, model_research_settings, "reasoning", legacy_key="reasoning_model"
        ),
        synthesis_model=_configured_model_name(
            model_settings, model_research_settings, "synthesis", legacy_key="synthesis_model"
        ),
        embedding_model=_configured_model_name(
            model_settings, model_research_settings, "embedding", legacy_key="embedding_model"
        ),
        report_format=_string_or_none(research_settings.get("report_format")),
        openai_api_key=system_settings.providers.openai.api_key,
        anthropic_api_key=system_settings.providers.anthropic.api_key,
        tavily_api_key=system_settings.providers.tavily.api_key,
    )
    context = PipelineContext(project_root=episode, episode_id=episode.name, settings=settings)
    existing = load_episode_research_dossier(episode)
    state = PipelineState().with_research(existing) if existing is not None else PipelineState()
    try:
        dossier = provider.research(context, state)
    except GPTResearcherError as exc:
        raise click.ClickException(str(exc)) from exc
    if dossier is None:
        raise click.ClickException("GPT Researcher did not return a dossier.")
    summary = persist_research_dossier(episode, dossier)
    click.secho(f"research deep artifact: {episode.name}", fg="green")
    _print_research_summary(summary)
    click.echo(f"path: {summary['path']}")
    click.echo("next: normalize this deep research into a publish-ready ResearchDossier")


@v2_discover_group.command(name="web-ideas")
@click.argument("channel_id")
@click.option("--prompt", required=True, help="What kind of video ideas should Obify search for?")
@click.option(
    "--max-results",
    type=click.IntRange(1, 20),
    default=None,
    help="Override discovery.max_results.",
)
@click.option(
    "--search-depth",
    type=click.Choice(("basic", "advanced")),
    default=None,
    help="Override discovery.search_depth.",
)
@click.pass_context
def v2_discover_web_ideas_cmd(
    ctx: click.Context,
    channel_id: str,
    prompt: str,
    max_results: int | None,
    search_depth: str | None,
) -> None:
    """Discover candidate episode ideas for a channel."""

    if ctx.info_name == "ideas":
        click.echo("warning: discover ideas is deprecated; use discover web-ideas")

    channel_slug = _clean_workspace_slug(channel_id, label="channel id")
    channel = project_settings(ctx).content_root / "channels" / channel_slug
    if not channel.exists():
        raise click.ClickException(
            f"channel does not exist: {channel}. Run: obify init channel {channel_slug}"
        )
    channel_config = load_project_config(channel / "videos" / "__discovery__").channel_config
    discovery = (
        channel_config.get("discovery") if isinstance(channel_config.get("discovery"), dict) else {}
    )
    provider_name = _string_or_none(discovery.get("provider")) or "tavily"
    if provider_name != "tavily":
        raise click.ClickException(f"unsupported discovery.provider: {provider_name}")
    configured_max = discovery.get("max_results")
    configured_depth = _string_or_none(discovery.get("search_depth"))
    provider = TavilyTopicDiscoveryProvider(
        api_key=project_settings(ctx).providers.tavily.api_key,
        search_depth=search_depth or configured_depth or "advanced",
    )
    try:
        search_query = _build_discovery_search_query(
            prompt=prompt, channel_config=channel_config, discovery=discovery
        )
        result = provider.discover(
            channel_id=channel_slug,
            prompt=prompt,
            max_results=max_results or (configured_max if isinstance(configured_max, int) else 8),
            search_query=search_query,
        )
    except TavilyDiscoveryError as exc:
        raise click.ClickException(str(exc)) from exc
    path = _write_discovery_ideas(channel, result)
    click.secho(f"ideas discovered: {channel_slug}", fg="green")
    click.echo(f"prompt: {prompt}")
    click.echo(f"search query: {result.metadata.get('search_query', prompt)}")
    for index, idea in enumerate(result.ideas, start=1):
        click.echo(f"{index}. {idea.title}")
        if idea.angle:
            click.echo(f"   angle: {idea.angle}")
    click.echo(f"path: {path}")
    click.echo(f"next: obify discover use {channel_slug} 1 --episode <episode-id>")


_v2_discover_ideas_alias = copy(v2_discover_web_ideas_cmd)
_v2_discover_ideas_alias.name = "ideas"
_v2_discover_ideas_alias.hidden = True
v2_discover_group.add_command(_v2_discover_ideas_alias)


@v2_discover_group.command(name="use")
@click.argument("channel_id")
@click.argument("idea_number", type=click.IntRange(1, 20))
@click.option(
    "--episode", "episode_id", required=True, help="Episode id to create from the selected idea."
)
@click.option("--force", is_flag=True, help="Overwrite episode scaffold files that already exist.")
@click.pass_context
def v2_discover_use_cmd(
    ctx: click.Context, channel_id: str, idea_number: int, episode_id: str, force: bool
) -> None:
    """Create an episode from a previously discovered idea."""

    channel_slug = _clean_workspace_slug(channel_id, label="channel id")
    episode_slug = _clean_workspace_slug(episode_id, label="episode id")
    channel = project_settings(ctx).content_root / "channels" / channel_slug
    if not channel.exists():
        raise click.ClickException(
            f"channel does not exist: {channel}. Run: obify init channel {channel_slug}"
        )
    ideas = _read_discovery_ideas(channel)
    if idea_number > len(ideas):
        raise click.ClickException(
            f"idea {idea_number} is not available; run `obify discover web-ideas {channel_slug}` first"
        )
    idea = ideas[idea_number - 1]
    episode = channel / "videos" / episode_slug
    _create_episode_workspace(
        episode,
        channel_id=channel_slug,
        episode_id=episode_slug,
        title=idea["title"],
        prompt=_input_text_from_discovery_idea(idea),
        production_mode="ffmpeg",
        force=force,
    )
    click.secho(f"episode ready from idea: {episode_slug}", fg="green")
    click.echo(f"path: {episode}")
    click.echo(f"input: {episode / 'input.md'}")
    click.echo(f'next: obify plan "{episode.resolve()}"')


@v2_group.command(name="approve")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--decision",
    type=click.Choice(("approve", "approve_with_notes", "revision_requested")),
    required=True,
)
@click.option(
    "--note", default=None, help="Required for approval with notes or a revision request."
)
def v2_approve_cmd(episode: Path, decision: str, note: str | None) -> None:
    """Record the human publishability decision for an assembled episode."""
    context = PipelineContext(
        project_root=episode, episode_id=episode.name, settings=_v2_project_settings(episode)
    )
    try:
        state = load_state_from_plans(context)
        path = write_human_approval(
            context,
            state,
            decision=decision,
            note=note,
            policy=load_readiness_policy(context.settings),
        )  # type: ignore[arg-type]
    except (PipelineRehydrationError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.secho(f"approval recorded: {decision}", fg="green")
    click.echo(f"approval: {context.project.relative_path(path)}")
    payload = _read_json(path)
    gate = payload.get("publish_gate") if isinstance(payload.get("publish_gate"), dict) else {}
    click.echo(
        "publish gate: "
        f"status={gate.get('status', 'unknown')} "
        f"final={gate.get('final_status', 'unknown')} "
        f"technical={str(bool(gate.get('technical_passed'))).lower()} "
        f"creative={str(bool(gate.get('creative_approved'))).lower()} "
        f"publishable={str(bool(gate.get('publishable'))).lower()}"
    )


@v2_media_group.command(name="inspect")
@click.argument("project", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--strict", is_flag=True, help="Fail when configured media sources have issues.")
def v2_media_inspect_cmd(project: Path, strict: bool) -> None:
    """Inspect configured media sources before running production."""

    settings = _v2_project_settings(project)
    if strict:
        settings["media_policy"] = "strict"
        settings["media_policy_source"] = "cli"
        settings["require_media_ready"] = True
    context, sources, payload, report_path = _inspect_media_sources(project, settings=settings)
    click.secho(f"media: {project.name}", fg="green")
    click.echo(f"media config: {len(sources)} source(s)")
    click.echo(f"issues: {payload['issue_count']}")
    click.echo(
        "policy: "
        f"{payload.get('media_policy', 'advisory')} "
        f"source={payload.get('media_policy_source', 'default')} "
        f"required={str(bool(payload.get('media_required'))).lower()}"
    )
    click.echo(f"report: {context.project.relative_path(report_path)}")
    for report in payload["sources"]:
        click.echo(
            f"- {report['label']}: {report['status']} kind={report['kind']} "
            f"path={report['path']} exists={report['exists']} supported={report['supported']}"
        )
    if strict and payload["issue_count"]:
        click.secho("media preflight failed: configured media has issues.", fg="red")
        raise SystemExit(1)


@v2_group.command(name="run")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--title", default=None, help="Episode title. Defaults to the episode directory name."
)
@click.option("--prompt", default=None, help="Source/editorial prompt for the episode.")
@click.option(
    "--prompt-file",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="Read the source/editorial prompt from a text file.",
)
@click.option(
    "--execute-render", is_flag=True, help="Execute render jobs using the default FFmpeg renderer."
)
@click.option(
    "--production-mode",
    type=click.Choice(("ffmpeg",)),
    default="ffmpeg",
    show_default=True,
    help="Renderer policy mode for render planning.",
)
@click.option(
    "--require-rendered-assembly",
    is_flag=True,
    help="Only include rendered segment jobs in the assembly plan.",
)
@click.option("--skip-review", is_flag=True, help="Skip the review stage.")
@click.option(
    "--require-media-ready",
    is_flag=True,
    help="Run media preflight and stop if configured media sources are missing or unsupported.",
)
@click.option(
    "--media-policy",
    type=click.Choice(("advisory", "strict")),
    default=None,
    help="Override media readiness policy for this run.",
)
@click.option(
    "--stop-after",
    type=click.Choice(
        (
            "production_brief",
            "retention",
            "editorial",
            "script",
            "script_quality",
            "scene",
            "evidence_binder",
            "plan_quality",
            "upload_package",
            "voiceover",
            "timing",
            "clip_planning",
            "visual",
            "character_reference",
            "continuity",
            "sound",
            "asset_decisions",
            "assets",
            "visual_quality",
            "visual_repair",
            "render",
            "assembly",
            "audio_mix",
            "review",
        )
    ),
    default=None,
    help="Stop after one stage and persist the checkpoint.",
)
@click.pass_context
def v2_run_cmd(
    ctx: click.Context,
    episode: Path,
    title: str | None,
    prompt: str | None,
    prompt_file: Path | None,
    execute_render: bool,
    production_mode: str,
    require_rendered_assembly: bool,
    skip_review: bool,
    require_media_ready: bool,
    media_policy: str | None,
    stop_after: str | None,
) -> None:
    """Run Obify for one episode directory."""

    settings = _v2_project_settings(
        episode,
        title=title,
        prompt=prompt,
        prompt_file=prompt_file,
        production_mode=production_mode,
    )
    if media_policy is not None:
        settings["media_policy"] = media_policy
        settings["media_policy_source"] = "cli"
    production_mode = settings["production_mode"]
    if _requires_media_ready(settings, cli_required=require_media_ready):
        if require_media_ready:
            settings["require_media_ready"] = True
            settings["media_policy_source"] = "cli"
        context, _sources, payload, report_path = _inspect_media_sources(episode, settings=settings)
        _print_media_source_report_summary(context, report_path=report_path)
        if payload["issue_count"]:
            click.secho("run failed: configured media sources are not ready.", fg="red")
            click.echo(f"media issues: {payload['issue_count']}")
            click.echo(f"media report: {context.project.relative_path(report_path)}")
            raise SystemExit(1)
    context = PipelineContext(project_root=episode, episode_id=episode.name, settings=settings)
    system_settings = project_settings(ctx)
    options = ProductionPipelineOptions(
        production_mode=production_mode,
        execute_render=execute_render,
        require_rendered_assembly=require_rendered_assembly,
        include_review=not skip_review,
        asset_provider=_v2_asset_provider_for_settings(settings, system_settings, context=context),
        voiceover_provider=_v2_voiceover_provider_for_settings(
            settings,
            system_settings,
            require_configured=_stop_after_reaches_stage(stop_after, "voiceover"),
        ),
        motion_providers=_v2_motion_providers_for_settings(
            system_settings, episode, context=context
        ),
        visual_quality_reviewer=_v2_visual_quality_reviewer_for_settings(
            settings, system_settings, episode
        ),
        visual_quality_enabled=_v2_visual_quality_enabled(settings),
        continuity_quality_enabled=_v2_continuity_quality_enabled(settings),
        enforce_continuity_quality=_v2_continuity_quality_enforced(settings),
        continuity_repair_max_attempts=_v2_continuity_shot_repair_attempts(settings),
        require_visual_quality_review=_v2_visual_quality_enforced(settings),
        visual_repair_max_attempts=_v2_visual_repair_max_attempts(settings),
        agents=_v2_agent_registry_for_settings(settings, system_settings),
        renderers=_v2_renderers_for_cli(ctx),
    )
    try:
        if stop_after is None:
            result = run_production_pipeline(context, options=options)
        else:
            result = _run_production_until(context, options=options, stop_after=stop_after)
    except PreProductionApprovalError as exc:
        click.secho(f"run blocked by pre-production approval: {exc}", fg="red")
        raise SystemExit(1) from exc
    except (VisualQualityError, VisualRepairError, MotionQualityStageError) as exc:
        click.secho(f"run blocked by visual quality: {exc}", fg="red")
        click.echo(
            "resume after the reviewer is available, or inspect cache/plans/visual-quality-plan.json."
        )
        raise SystemExit(1) from exc
    except TimingAlignmentError as exc:
        click.secho(f"run blocked by voiceover timing: {exc}", fg="red")
        click.echo(
            "inspect cache/plans/voiceover-alignment.json and cache/plans/timing-plan.json before rendering."
        )
        raise SystemExit(1) from exc
    except (
        ElevenLabsProviderError,
        ElevenLabsAudioProviderError,
        FalImageProviderError,
        OpenAIVisionReviewError,
    ) as exc:
        click.secho(f"run failed by provider: {exc}", fg="red")
        click.echo(
            "retry the run after the provider recovers, or inspect the latest cache/pipeline stage."
        )
        raise SystemExit(1) from exc

    click.secho(f"Obify complete: {episode.name}", fg="green")
    click.echo(
        "pipeline: research -> production_brief -> retention -> editorial -> script -> scene -> voiceover_direction -> voiceover -> timing -> clip_planning -> visual -> character_reference -> continuity -> sound "
        "-> asset_decisions -> assets -> visual_quality -> visual_repair -> render -> assembly -> audio_mix -> review"
    )
    click.echo(f"production mode: {production_mode}")
    if stop_after is not None:
        click.echo(f"stopped after: {stop_after}")
    if result.assembly is not None:
        click.echo(f"assembly: {result.assembly.output_path}")
        click.echo(f"segments: {len(result.assembly.segment_paths)}")
        manifest_path = result.assembly.metadata.get("assembly_manifest_path")
        if manifest_path:
            click.echo(f"assembly manifest: {manifest_path}")
        final_status = result.assembly.metadata.get("final_output_status")
        if final_status:
            click.echo(f"final output status: {final_status}")
    if result.render is not None:
        click.echo(
            f"render jobs: {len(result.render.jobs)} ({result.render.metadata.get('execution', 'unknown')})"
        )
    if result.review is not None:
        status = "passed" if result.review.passed else "failed"
        click.echo(f"review: {status} - {result.review.summary}")


def _prompt_text(*, prompt: str | None, prompt_file: Path | None) -> str | None:
    if prompt is not None:
        return prompt
    if prompt_file is not None:
        return prompt_file.read_text(encoding="utf-8").strip()
    return None


def _clean_workspace_slug(value: str, *, label: str) -> str:
    slug = value.strip()
    if not slug:
        raise click.BadParameter(f"{label} cannot be empty")
    if slug in {".", ".."} or "/" in slug or "\\" in slug:
        raise click.BadParameter(f"{label} must be a simple folder name")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", slug):
        raise click.BadParameter(
            f"{label} can contain letters, numbers, dots, underscores, and hyphens"
        )
    return slug


def _title_from_slug(slug: str) -> str:
    return " ".join(part for part in re.split(r"[-_.]+", slug) if part).title() or slug


def _create_channel_workspace(
    channel: Path,
    *,
    channel_id: str,
    name: str,
    force: bool,
    visual_preset: str | None = None,
    visual_strength: str | None = None,
) -> None:
    _ensure_directories(
        channel,
        channel / "assets" / "stills",
        channel / "assets" / "video",
        channel / "assets" / "music",
        channel / "assets" / "sfx",
        channel / "videos",
        channel / "strategy",
    )
    _write_channel_yaml_if_missing(
        channel / "channel.yaml",
        _channel_config(
            channel_id=channel_id,
            name=name,
            visual_preset=visual_preset,
            visual_strength=visual_strength,
        ),
        force=force,
    )
    _write_text_if_missing(
        channel / "strategy" / "README.md",
        _strategy_readme(channel_id),
        force=force,
    )
    _write_text_if_missing(
        channel / "strategy" / "channel-strategy.yaml",
        _channel_strategy_template(channel_id, name),
        force=force,
    )
    _write_text_if_missing(
        channel / "strategy" / "market-profile.yaml",
        _market_profile_template(channel_id),
        force=force,
    )
    _write_text_if_missing(
        channel / "README.md", _channel_readme(channel_id=channel_id, name=name), force=force
    )
    _write_text_if_missing(
        channel / "assets" / "README.md", _assets_readme(scope="channel"), force=force
    )
    _write_text_if_missing(
        channel / "videos" / "README.md", _videos_readme(channel_id=channel_id), force=force
    )


def _create_episode_workspace(
    episode: Path,
    *,
    channel_id: str,
    episode_id: str,
    title: str,
    prompt: str | None,
    production_mode: str,
    selected_opportunity_id: str | None = None,
    force: bool,
) -> None:
    _ensure_directories(
        episode,
        episode / "assets" / "stills",
        episode / "assets" / "video",
        episode / "assets" / "music",
        episode / "assets" / "sfx",
        episode / "cache",
        episode / "dist",
    )
    _write_episode_yaml_if_missing(
        episode / "obify.yaml",
        _episode_config(
            channel_id=channel_id,
            episode_id=episode_id,
            title=title,
            production_mode=production_mode,
            selected_opportunity_id=selected_opportunity_id,
        ),
        force=force,
    )
    _write_text_if_missing(
        episode / "input.md", _episode_input_markdown(title=title, source_text=prompt), force=force
    )
    _write_text_if_missing(
        episode / "README.md",
        _episode_readme(channel_id=channel_id, episode_id=episode_id, title=title),
        force=force,
    )
    _write_text_if_missing(
        episode / "assets" / "README.md", _assets_readme(scope="episode"), force=force
    )


def _ensure_directories(*paths: Path) -> None:
    for path in paths:
        path.mkdir(parents=True, exist_ok=True)


def _write_yaml_if_missing(path: Path, data: dict, *, force: bool) -> None:
    if path.exists() and not force:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")


def _write_channel_yaml_if_missing(path: Path, data: dict, *, force: bool) -> None:
    if path.exists() and not force:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_channel_yaml_template(data).rstrip() + "\n", encoding="utf-8")


def _write_episode_yaml_if_missing(path: Path, data: dict, *, force: bool) -> None:
    if path.exists() and not force:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_episode_yaml_template(data).rstrip() + "\n", encoding="utf-8")


def _channel_yaml_template(data: dict) -> str:
    models = data.get("models") if isinstance(data.get("models"), dict) else {}
    creative = models.get("creative") if isinstance(models.get("creative"), dict) else {}
    creative_planning = (
        creative.get("planning") if isinstance(creative.get("planning"), dict) else {}
    )
    creative_writing = creative.get("writing") if isinstance(creative.get("writing"), dict) else {}
    creative_review = creative.get("review") if isinstance(creative.get("review"), dict) else {}
    research_models = models.get("research") if isinstance(models.get("research"), dict) else {}
    discovery = data.get("discovery") if isinstance(data.get("discovery"), dict) else {}
    research = data.get("research") if isinstance(data.get("research"), dict) else {}
    research_sources = research.get("sources") if isinstance(research.get("sources"), dict) else {}
    research_limits = research.get("limits") if isinstance(research.get("limits"), dict) else {}
    inputs = data.get("inputs") if isinstance(data.get("inputs"), dict) else {}
    media_library = data.get("media_library") if isinstance(data.get("media_library"), dict) else {}
    clip_planning = data.get("clip_planning") if isinstance(data.get("clip_planning"), dict) else {}
    motion = data.get("motion") if isinstance(data.get("motion"), dict) else {}
    depthflow_motion = motion.get("depthflow") if isinstance(motion.get("depthflow"), dict) else {}
    fal_motion = motion.get("fal") if isinstance(motion.get("fal"), dict) else {}
    captions = data.get("captions") if isinstance(data.get("captions"), dict) else {}
    caption_highlight = (
        captions.get("highlight") if isinstance(captions.get("highlight"), dict) else {}
    )
    publish = data.get("publish") if isinstance(data.get("publish"), dict) else {}
    publish_thumbnail = (
        publish.get("thumbnail") if isinstance(publish.get("thumbnail"), dict) else {}
    )
    publish_title_style = (
        publish.get("title_style") if isinstance(publish.get("title_style"), dict) else {}
    )
    publish_thumbnail_style = (
        publish.get("thumbnail_style") if isinstance(publish.get("thumbnail_style"), dict) else {}
    )
    publish_description = (
        publish.get("description_template")
        if isinstance(publish.get("description_template"), dict)
        else {}
    )
    publish_pinned_comment = (
        publish.get("pinned_comment_style")
        if isinstance(publish.get("pinned_comment_style"), dict)
        else {}
    )
    voiceover = data.get("voiceover") if isinstance(data.get("voiceover"), dict) else {}
    voiceover_chunking = (
        voiceover.get("chunking") if isinstance(voiceover.get("chunking"), dict) else {}
    )
    voiceover_assembly = (
        voiceover.get("assembly") if isinstance(voiceover.get("assembly"), dict) else {}
    )
    audio_mix = data.get("audio_mix") if isinstance(data.get("audio_mix"), dict) else {}
    audio_ducking = audio_mix.get("ducking") if isinstance(audio_mix.get("ducking"), dict) else {}
    agents = data.get("agents") if isinstance(data.get("agents"), dict) else {}
    roles = agents.get("roles") if isinstance(agents.get("roles"), dict) else {}
    generation = data.get("generation") if isinstance(data.get("generation"), dict) else {}
    image = generation.get("image") if isinstance(generation.get("image"), dict) else {}
    image_arguments = image.get("arguments") if isinstance(image.get("arguments"), dict) else {}
    voice = generation.get("voice") if isinstance(generation.get("voice"), dict) else {}
    music = generation.get("music") if isinstance(generation.get("music"), dict) else {}
    sfx = generation.get("sfx") if isinstance(generation.get("sfx"), dict) else {}
    quality = data.get("quality") if isinstance(data.get("quality"), dict) else {}
    visual_quality = quality.get("visual") if isinstance(quality.get("visual"), dict) else {}
    continuity_quality = (
        quality.get("continuity")
        if isinstance(quality.get("continuity"), dict)
        else {}
    )
    preproduction_quality = (
        quality.get("preproduction") if isinstance(quality.get("preproduction"), dict) else {}
    )
    cost_forecast = (
        preproduction_quality.get("cost_forecast")
        if isinstance(preproduction_quality.get("cost_forecast"), dict)
        else {}
    )
    forecast_pricing = (
        cost_forecast.get("pricing") if isinstance(cost_forecast.get("pricing"), dict) else {}
    )
    voice_pricing = (
        forecast_pricing.get("voice") if isinstance(forecast_pricing.get("voice"), dict) else {}
    )
    image_pricing = (
        forecast_pricing.get("image") if isinstance(forecast_pricing.get("image"), dict) else {}
    )
    motion_pricing = (
        forecast_pricing.get("motion") if isinstance(forecast_pricing.get("motion"), dict) else {}
    )
    music_pricing = (
        forecast_pricing.get("music") if isinstance(forecast_pricing.get("music"), dict) else {}
    )
    sfx_pricing = (
        forecast_pricing.get("sfx") if isinstance(forecast_pricing.get("sfx"), dict) else {}
    )
    review_pricing = (
        forecast_pricing.get("review") if isinstance(forecast_pricing.get("review"), dict) else {}
    )
    readiness = data.get("readiness") if isinstance(data.get("readiness"), dict) else {}
    stage_cache = data.get("stage_cache") if isinstance(data.get("stage_cache"), dict) else {}
    visual_identity = (
        data.get("visual_identity") if isinstance(data.get("visual_identity"), dict) else {}
    )
    art_direction = (
        visual_identity.get("art_direction")
        if isinstance(visual_identity.get("art_direction"), dict)
        else {}
    )
    channel_rules = (
        visual_identity.get("channel_rules")
        if isinstance(visual_identity.get("channel_rules"), dict)
        else {}
    )
    prompt_overrides = (
        agents.get("prompt_overrides")
        if isinstance(agents.get("prompt_overrides"), dict)
        else {}
    )
    return f"""# ============================================================
# Channel Identity
# ============================================================

channel_id: {_yaml_value(data.get("channel_id"))}
name: {_yaml_value(data.get("name"))}
language: {_yaml_value(data.get("language", "en"))}
audience: {_yaml_value(data.get("audience"))}
tone: {_yaml_value(data.get("tone"))}

visual_identity:
  preset: {_yaml_value(visual_identity.get("preset"))} # stick_figure_lecture | whiteboard_hand_drawn | infographic_explainer | cinematic_documentary_broll | archival_mystery | dark_horror_stills | motion_graphic_minimal | screen_record_tutorial | curiosity_listicle | custom_later
  variant: {_yaml_value(visual_identity.get("variant"))}
  strength: {_yaml_value(visual_identity.get("strength"))} # loose | balanced | strong
  art_direction:
    medium: {_yaml_value(art_direction.get("medium"))}
    character_style: {_yaml_value(art_direction.get("character_style"))}
    linework: {_yaml_value(art_direction.get("linework"))}
    lighting: {_yaml_value(art_direction.get("lighting"))}
    palette: {_yaml_value(art_direction.get("palette"))}
    composition: {_yaml_value(art_direction.get("composition"))}
  channel_rules:
    no_readable_text: {_yaml_value(channel_rules.get("no_readable_text"))}
    use_split_panels: {_yaml_value(channel_rules.get("use_split_panels"))}
    use_symbolic_props: {_yaml_value(channel_rules.get("use_symbolic_props"))}
    avoid: {_yaml_value(channel_rules.get("avoid", []))}

# Characters listed here are available across episodes.
# Obify decides when they should appear.
characters:
  channel: {_yaml_value((data.get("characters") if isinstance(data.get("characters"), dict) else {}).get("channel", {}))}

# ============================================================
# Production
# ============================================================

production_mode: {_yaml_value(data.get("production_mode"))} # ffmpeg

# ============================================================
# Creative Models
# ============================================================

# Model role recommendations: docs/42-agent-role-model-recommendations.md
# Ready-to-use presets: docs/43-agent-preset-snippets.md
# Start with the quality-first and balanced-cost examples.
# Keep true for default model-backed roles; override only roles that need a specialist.
models:
  default_provider: {_yaml_value(models.get("default_provider"))} # openai | anthropic
  creative:
    provider: {_yaml_value(creative.get("provider"))} # openai | anthropic
    planning:
      model: {_yaml_value(creative_planning.get("model"))} # plain model uses creative.provider; provider:model can override
      temperature: {_yaml_value(creative_planning.get("temperature"))}
    writing:
      model: {_yaml_value(creative_writing.get("model"))} # used for scene_writer and voice_director
      temperature: {_yaml_value(creative_writing.get("temperature"))}
    review:
      model: {_yaml_value(creative_review.get("model"))} # used for quality/review roles
      temperature: {_yaml_value(creative_review.get("temperature"))}
    roles: {_yaml_value(creative.get("roles", {}))} # optional per-role model, temperature, and output budget overrides
  research:
    scanner: {_yaml_value(research_models.get("scanner"))}
    reasoning: {_yaml_value(research_models.get("reasoning"))}
    synthesis: {_yaml_value(research_models.get("synthesis"))}
    embedding: {_yaml_value(research_models.get("embedding"))}

# ============================================================
# Discovery And Research
# ============================================================

discovery:
  provider: {_yaml_value(discovery.get("provider"))} # tavily | none
  max_results: {_yaml_value(discovery.get("max_results"))}
  search_depth: {_yaml_value(discovery.get("search_depth"))} # basic | advanced
  idea_prompt_template: {_yaml_value(discovery.get("idea_prompt_template"))}

research:
  engine: {_yaml_value(research.get("engine"))} # gpt_researcher | none
  missing_policy: {_yaml_value(research.get("missing_policy"))} # placeholder | block
  profile: {_yaml_value(research.get("profile"))} # quick | standard | deep
  report_type: {_yaml_value(research.get("report_type"))} # research_report | deep | outline_report
  freshness: {_yaml_value(research.get("freshness"))} # none | recent | breaking
  tone: {_yaml_value(research.get("tone"))} # objective | investigative | explanatory
  custom_prompt: {_yaml_value(research.get("custom_prompt"))}
  sources:
    trusted_domains: {_yaml_value(research_sources.get("trusted_domains", []))}
    seed_urls: {_yaml_value(research_sources.get("seed_urls", []))}
    documents: {_yaml_value(research_sources.get("documents", []))}
    complement_seed_urls: {_yaml_value(research_sources.get("complement_seed_urls"))}
  limits:
    timeout_sec: {_yaml_value(research_limits.get("timeout_sec"))}
    max_iterations: {_yaml_value(research_limits.get("max_iterations"))}
    max_results_per_query: {_yaml_value(research_limits.get("max_results_per_query"))}

# ============================================================
# Agents
# ============================================================

agents:
  enabled: {_yaml_value(agents.get("enabled"))}
  fallback_policy: {_yaml_value(agents.get("fallback_policy"))} # block | warn
  compliance:
    mode: {_yaml_value((agents.get("compliance") if isinstance(agents.get("compliance"), dict) else {}).get("mode", "deterministic"))} # off | deterministic | hybrid
  timeout_sec: {_yaml_value(agents.get("timeout_sec"))} # applies to every agent role
  prompt_cache: {_yaml_value(agents.get("prompt_cache"))} # Anthropic system prompts
  durable_requests: {_yaml_value(agents.get("durable_requests"))} # auto | true | false
  poll_interval_sec: {_yaml_value(agents.get("poll_interval_sec"))} # provider job status interval
  max_concurrent_requests: {_yaml_value(agents.get("max_concurrent_requests"))} # shared provider limit
  # Keys match files in src/obify/agents/prompts without the .md extension.
  # Episode obify.yaml may override individual channel entries.
  prompt_overrides:
    plan_director: {_yaml_value(prompt_overrides.get("plan_director"))}
    scene_writer: {_yaml_value(prompt_overrides.get("scene_writer"))}
    publisher: {_yaml_value(prompt_overrides.get("publisher"))}
    packaging_reviewer: {_yaml_value(prompt_overrides.get("packaging_reviewer"))}
  visual_director:
    max_parallel_scene_batches: {_yaml_value((agents.get("visual_director") if isinstance(agents.get("visual_director"), dict) else {}).get("max_parallel_scene_batches"))}
  motion_director:
    max_parallel_batches: {_yaml_value((agents.get("motion_director") if isinstance(agents.get("motion_director"), dict) else {}).get("max_parallel_batches"))}
  roles:
    plan_director: {_yaml_value(roles.get("plan_director"))}
    niche_strategist: {_yaml_value(roles.get("niche_strategist"))}
    market_researcher: {_yaml_value(roles.get("market_researcher"))}
    opportunity_strategist: {_yaml_value(roles.get("opportunity_strategist"))}

    scene_writer: {_yaml_value(roles.get("scene_writer"))}
    voice_director: {_yaml_value(roles.get("voice_director"))}
    creative_director: {_yaml_value(roles.get("creative_director"))}
    visual_director: {_yaml_value(roles.get("visual_director"))}
    motion_director: {_yaml_value(roles.get("motion_director"))}
    sound_director: {_yaml_value(roles.get("sound_director"))}
    quality_reviewer: {_yaml_value(roles.get("quality_reviewer"))}
    publisher: {_yaml_value(roles.get("publisher"))}
    packaging_reviewer: {_yaml_value(roles.get("packaging_reviewer"))}

    # Advanced fallback roles. Usually leave false when plan_director is enabled.
    producer: {_yaml_value(roles.get("producer"))}
    story_editor: {_yaml_value(roles.get("story_editor"))}
    retention_director: {_yaml_value(roles.get("retention_director"))}
# ============================================================
# Visuals And Media
# ============================================================

inputs:
  inherit_channel_existing_assets: {_yaml_value(inputs.get("inherit_channel_existing_assets"))}

media_library:
  scan: {_yaml_value(media_library.get("scan"))}

clip_planning:
  max_clip_duration_sec: {_yaml_value(clip_planning.get("max_clip_duration_sec"))}
  min_clip_duration_sec: {_yaml_value(clip_planning.get("min_clip_duration_sec"))}

# ============================================================
# Motion
# ============================================================

motion:
  enabled: {_yaml_value(motion.get("enabled"))}
  provider: {_yaml_value(motion.get("provider"))} # depthflow | fal
  depthflow:
    exe: {_yaml_value(depthflow_motion.get("exe"))} # null auto-detects depthflow on PATH or ~/.local/bin/depthflow.exe
    estimator: {_yaml_value(depthflow_motion.get("estimator"))} # default local depth estimator
    model: {_yaml_value(depthflow_motion.get("model"))} # Depth Anything model when estimator is depth_anything_v3
    fps: {_yaml_value(depthflow_motion.get("fps"))}
    ssaa: {_yaml_value(depthflow_motion.get("ssaa"))}
  fal:
    model: {_yaml_value(fal_motion.get("model"))}
    negative_prompt: {_yaml_value(fal_motion.get("negative_prompt"))}

# ============================================================
# Captions
# ============================================================

captions:
  enabled: {_yaml_value(captions.get("enabled"))}
  highlight:
    enabled: {_yaml_value(caption_highlight.get("enabled"))}
    color: {_yaml_value(caption_highlight.get("color"))} # hex color used for active spoken words
    min_duration_sec: {_yaml_value(caption_highlight.get("min_duration_sec"))}
    fade_ms: {_yaml_value(caption_highlight.get("fade_ms"))}
    mode: {_yaml_value(caption_highlight.get("mode"))} # smart | all | none

# ============================================================
# Publishing
# ============================================================

publish:
  platform: {_yaml_value(publish.get("platform"))} # youtube
  packaging:
    mode: {_yaml_value((publish.get("packaging") if isinstance(publish.get("packaging"), dict) else {}).get("mode"))}
  thumbnail:
    candidate_count: {_yaml_value(publish_thumbnail.get("candidate_count"))} # number of candidates to generate
    selected_candidate: {_yaml_value(publish_thumbnail.get("selected_candidate"))} # selected in publish package
    width: {_yaml_value(publish_thumbnail.get("width"))}
    height: {_yaml_value(publish_thumbnail.get("height"))}
  title_style:
    max_length: {_yaml_value(publish_title_style.get("max_length"))}
    pattern: {_yaml_value(publish_title_style.get("pattern"))} # curiosity_with_clear_subject
    avoid: {_yaml_value(publish_title_style.get("avoid", []))}
  thumbnail_style:
    overlay_words: {_yaml_value(publish_thumbnail_style.get("overlay_words"))}
    text_position: {_yaml_value(publish_thumbnail_style.get("text_position"))}
    text_color: {_yaml_value(publish_thumbnail_style.get("text_color"))}
    stroke_color: {_yaml_value(publish_thumbnail_style.get("stroke_color"))}
    font: {_yaml_value(publish_thumbnail_style.get("font"))}
    callout_device: {_yaml_value(publish_thumbnail_style.get("callout_device"))} # auto | none | arrow | circle | underline | custom
    callout_instruction: {_yaml_value(publish_thumbnail_style.get("callout_instruction"))}
    mood: {_yaml_value(publish_thumbnail_style.get("mood"))}
    avoid: {_yaml_value(publish_thumbnail_style.get("avoid", []))}
  description_template:
    opening: {_yaml_value(publish_description.get("opening"))}
    include_chapters: {_yaml_value(publish_description.get("include_chapters"))}
    include_sources: {_yaml_value(publish_description.get("include_sources"))}
    closing: {_yaml_value(publish_description.get("closing"))}
  default_links: {_yaml_value(publish.get("default_links", []))}
  default_hashtags: {_yaml_value(publish.get("default_hashtags", []))}
  pinned_comment_style:
    template: {_yaml_value(publish_pinned_comment.get("template"))}
  recurring_cta: {_yaml_value(publish.get("recurring_cta"))}

# ============================================================
# Voiceover
# ============================================================

voiceover:
  mode: {_yaml_value(voiceover.get("mode"))} # chunked | single
  chunking:
    min_duration_sec: {_yaml_value(voiceover_chunking.get("min_duration_sec"))}
    target_duration_sec: {_yaml_value(voiceover_chunking.get("target_duration_sec"))}
    max_duration_sec: {_yaml_value(voiceover_chunking.get("max_duration_sec"))}
    split_on: {_yaml_value(voiceover_chunking.get("split_on"))} # sequence | scene | beat
    merge_short_scenes: {_yaml_value(voiceover_chunking.get("merge_short_scenes"))}
  assembly:
    stitch_master: {_yaml_value(voiceover_assembly.get("stitch_master"))}
    pause_between_chunks_sec: {_yaml_value(voiceover_assembly.get("pause_between_chunks_sec"))}
    loudness_lufs: {_yaml_value(voiceover_assembly.get("loudness_lufs"))}

# ============================================================
# Audio Mix — narration-first defaults for explainers
# Volume values are gain multipliers: 1.0 = original level,
# 0.5 = half amplitude, and 0.0 = muted.
# ============================================================

audio_mix:
  target_lufs: {_yaml_value(audio_mix.get("target_lufs"))} # Final program loudness; -16 is a strong online-video target.
  target_true_peak_db: {_yaml_value(audio_mix.get("target_true_peak_db"))} # Peak ceiling that prevents clipping after encoding.
  target_lra: {_yaml_value(audio_mix.get("target_lra"))} # Loudness range; lower is steadier, higher is more cinematic.
  voiceover_volume: {_yaml_value(audio_mix.get("voiceover_volume"))} # Narration anchor; normally leave at 1.0.
  music_volume: {_yaml_value(audio_mix.get("music_volume"))} # Background score before ducking; keep below narration.
  ambience_volume: {_yaml_value(audio_mix.get("ambience_volume"))} # Room tone and environmental beds.
  sfx_volume: {_yaml_value(audio_mix.get("sfx_volume"))} # General sound effects that support the explanation.
  sfx_moment_volume: {_yaml_value(audio_mix.get("sfx_moment_volume"))} # Short reveal/impact accents; louder than beds, below voiceover.
  ducking:
    enabled: {_yaml_value(audio_ducking.get("enabled"))} # Reduce beds whose sound plan marks them under voiceover.
    factor: {_yaml_value(audio_ducking.get("factor"))} # Multiplier while ducked; 0.70 keeps 70% of the configured level.

# ============================================================
# Generation Providers
# ============================================================

generation:
  image:
    enabled: {_yaml_value(image.get("enabled"))}
    provider: {_yaml_value(image.get("provider"))} # fal | none
    model: {_yaml_value(image.get("model"))}
    reference_model: {_yaml_value(image.get("reference_model"))}
    reference_argument: {_yaml_value(image.get("reference_argument"))} # image_urls | image_url
    reference_mode: {_yaml_value(image.get("reference_mode"))} # list | single
    arguments:
      image_size: {_yaml_value(image_arguments.get("image_size"))}
      quality: {_yaml_value(image_arguments.get("quality"))} # low | medium | high
      output_format: {_yaml_value(image_arguments.get("output_format"))}
      num_images: {_yaml_value(image_arguments.get("num_images"))}
      num_inference_steps: {_yaml_value(image_arguments.get("num_inference_steps"))}
  voice:
    enabled: {_yaml_value(voice.get("enabled"))}
    provider: {_yaml_value(voice.get("provider"))} # elevenlabs | none
    voice_id: {_yaml_value(voice.get("voice_id"))}
    model: {_yaml_value(voice.get("model"))}
  music:
    enabled: {_yaml_value(music.get("enabled"))}
    provider: {_yaml_value(music.get("provider"))} # elevenlabs | none
  sfx:
    enabled: {_yaml_value(sfx.get("enabled"))}
    provider: {_yaml_value(sfx.get("provider"))} # elevenlabs | none

# ============================================================
# Quality And Cache
# ============================================================

quality:
  preproduction:
    required: {_yaml_value(preproduction_quality.get("required"))} # auto | true | false
    cost_forecast:
      enabled: {_yaml_value(cost_forecast.get("enabled"))}
      contingency_percent: {_yaml_value(cost_forecast.get("contingency_percent"))}
      warning_limit_usd: {_yaml_value(cost_forecast.get("warning_limit_usd"))}
      hard_limit_usd: {_yaml_value(cost_forecast.get("hard_limit_usd"))}
      require_complete_pricing_for_hard_limit: {_yaml_value(cost_forecast.get("require_complete_pricing_for_hard_limit"))}
      pricing:
        voice: {{provider: {_yaml_value(voice_pricing.get("provider"))}, per_1000_characters_usd: {_yaml_value(voice_pricing.get("per_1000_characters_usd"))}}}
        image: {{provider: {_yaml_value(image_pricing.get("provider"))}, per_generation_usd: {_yaml_value(image_pricing.get("per_generation_usd"))}}}
        motion: {{provider: {_yaml_value(motion_pricing.get("provider"))}, per_second_usd: {_yaml_value(motion_pricing.get("per_second_usd"))}}}
        music: {{provider: {_yaml_value(music_pricing.get("provider"))}, per_minute_usd: {_yaml_value(music_pricing.get("per_minute_usd"))}}}
        sfx: {{provider: {_yaml_value(sfx_pricing.get("provider"))}, per_generation_usd: {_yaml_value(sfx_pricing.get("per_generation_usd"))}}}
        review: {{provider: {_yaml_value(review_pricing.get("provider"))}, per_asset_usd: {_yaml_value(review_pricing.get("per_asset_usd"))}}}
  visual:
    enabled: {_yaml_value(visual_quality.get("enabled"))}
    provider: {_yaml_value(visual_quality.get("provider"))} # openai | none
    model: {_yaml_value(visual_quality.get("model"))}
    enforce: {_yaml_value(visual_quality.get("enforce"))}
    max_repair_attempts: {_yaml_value(visual_quality.get("max_repair_attempts"))}
  continuity:
    enabled: {_yaml_value(continuity_quality.get("enabled"))}
    provider: {_yaml_value(continuity_quality.get("provider"))}
    model: {_yaml_value(continuity_quality.get("model"))}
    enforce: {_yaml_value(continuity_quality.get("enforce"))}
    reference_repair_attempts: {_yaml_value(continuity_quality.get("reference_repair_attempts"))}
    shot_repair_attempts: {_yaml_value(continuity_quality.get("shot_repair_attempts"))}
    generated_reference_migration: {_yaml_value(continuity_quality.get("generated_reference_migration"))}
    ensemble_policy: {_yaml_value(continuity_quality.get("ensemble_policy"))}

readiness:
  profile: {_yaml_value(readiness.get("profile"))} # draft | pilot | publish

stage_cache:
  enabled: {_yaml_value(stage_cache.get("enabled"))}
"""


def _episode_yaml_template(data: dict) -> str:
    research = data.get("research") if isinstance(data.get("research"), dict) else {}
    intelligence = data.get("intelligence") if isinstance(data.get("intelligence"), dict) else {}
    selected_opportunity_id = intelligence.get("selected_opportunity_id")
    intelligence_block = (
        f"\nintelligence:\n  selected_opportunity_id: {_yaml_value(selected_opportunity_id)}\n"
        if selected_opportunity_id
        else ""
    )
    return f"""# ============================================================
# Episode Identity
# ============================================================

channel_id: {_yaml_value(data.get("channel_id"))}
episode_id: {_yaml_value(data.get("episode_id"))}
title: {_yaml_value(data.get("title"))}
source_file: {_yaml_value(data.get("source_file"))}

# ============================================================
# Production
# ============================================================

production_mode: {_yaml_value(data.get("production_mode"))} # ffmpeg
target_duration_sec: {_yaml_value(data.get("target_duration_sec"))}
research_need: {_yaml_value(data.get("research_need"))} # auto | always | never
layout_strategy: {_yaml_value(data.get("layout_strategy"))} # inherit | channel-defined strategy

# ============================================================
# Episode Agent Direction
# ============================================================

# null inherits the channel prompt; text replaces that agent's channel prompt for this episode.
agents:
  prompt_overrides:
    plan_director: null
    scene_writer: null
    publisher: null
    packaging_reviewer: null

# ============================================================
# Research Overrides
# ============================================================

research:
  query: {_yaml_value(research.get("query"))}
  missing_policy: {_yaml_value(research.get("missing_policy"))} # inherit | placeholder | block

{intelligence_block}
# Episode files should stay lean. Add more agent, motion, captions, or generation
# overrides, quality, cache, clip_planning, or media_library only when this
# episode needs to override the channel defaults.
"""


def _yaml_value(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, (list, tuple)):
        return json.dumps(list(value), ensure_ascii=False)
    if isinstance(value, dict):
        return yaml.safe_dump(value, default_flow_style=True, allow_unicode=True).strip()
    text = str(value)
    if re.fullmatch(r"[A-Za-z0-9_./-]+", text):
        return text
    return json.dumps(text, ensure_ascii=False)


def _write_text_if_missing(path: Path, text: str, *, force: bool) -> None:
    if path.exists() and not force:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.rstrip() + "\n", encoding="utf-8")


def _write_discovery_ideas(channel: Path, result) -> Path:
    path = channel / "cache" / "discovery" / "ideas.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(asdict(result), indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return path


def _build_discovery_search_query(*, prompt: str, channel_config: dict, discovery: dict) -> str:
    template = _string_or_none(discovery.get("idea_prompt_template"))
    values = {
        "prompt": prompt.strip(),
        "audience": _string_or_none(channel_config.get("audience")) or "general viewers",
        "tone": _string_or_none(channel_config.get("tone")) or "clear and engaging",
        "channel_name": _string_or_none(channel_config.get("name"))
        or _string_or_none(channel_config.get("channel_id"))
        or "this channel",
        "visual_identity": _visual_identity_summary(channel_config.get("visual_identity")),
    }
    if template:
        try:
            return template.format(**values).strip()
        except KeyError as exc:
            raise click.ClickException(
                f"discovery.idea_prompt_template contains unknown field: {exc.args[0]}"
            ) from exc
    return (
        "Find strong YouTube video topic ideas for a channel.\n"
        f"Channel: {values['channel_name']}\n"
        f"Audience: {values['audience']}\n"
        f"Tone: {values['tone']}\n"
        f"Visual identity: {values['visual_identity']}\n"
        f"User prompt: {values['prompt']}\n"
        "Prioritize topics with clear viewer curiosity, source potential, strong visual possibilities, and a specific episode angle."
    ).strip()


def _visual_identity_summary(value: object) -> str:
    if not isinstance(value, dict):
        return ""
    parts: list[str] = []
    for key in ("preset", "variant", "strength"):
        item = _string_or_none(value.get(key))
        if item:
            parts.append(f"{key}: {item}")
    art_direction = value.get("art_direction")
    if isinstance(art_direction, dict):
        for key in ("medium", "character_style", "lighting", "palette", "composition"):
            item = _string_or_none(art_direction.get(key))
            if item:
                parts.append(f"{key}: {item}")
    return "; ".join(parts)


def _read_discovery_ideas(channel: Path) -> list[dict]:
    path = channel / "cache" / "discovery" / "ideas.json"
    if not path.exists():
        raise click.ClickException(
            f"no discovery ideas found at {path}. Run `obify discover web-ideas {channel.name}` first"
        )
    loaded = json.loads(path.read_text(encoding="utf-8"))
    ideas = loaded.get("ideas") if isinstance(loaded, dict) else None
    if not isinstance(ideas, list):
        raise click.ClickException(f"{path}: discovery ideas file is malformed")
    return [idea for idea in ideas if isinstance(idea, dict)]


def _input_text_from_discovery_idea(idea: dict) -> str:
    title = str(idea.get("title") or "Discovered Video Idea").strip()
    summary = str(idea.get("summary") or "").strip()
    angle = str(idea.get("angle") or "").strip()
    source_urls = idea.get("source_urls") if isinstance(idea.get("source_urls"), list) else []
    lines = [
        f"# {title}",
        "",
        summary or f"Create a strong video episode about {title}.",
    ]
    if angle:
        lines.extend(("", f"Suggested angle: {angle}"))
    if source_urls:
        lines.extend(("", "Initial discovery links:"))
        lines.extend(f"- {url}" for url in source_urls if isinstance(url, str) and url.strip())
    lines.extend(
        (
            "",
            "Develop this into a clear, compelling episode. If this is factual, run source-grounded research before final scripting.",
        )
    )
    return "\n".join(lines)


def _channel_config(
    *,
    channel_id: str,
    name: str,
    visual_preset: str | None = None,
    visual_strength: str | None = None,
) -> dict:
    return {
        "channel_id": channel_id,
        "name": name,
        "language": "en",
        "tone": "cinematic documentary",
        "audience": "viewers looking for clear explanations and strong storytelling",
        "visual_identity": visual_identity_for_preset(visual_preset, strength=visual_strength),
        "characters": {"channel": {}},
        "production_mode": "ffmpeg",
        "models": {
            "default_provider": "openai",
            "creative": {
                "provider": "openai",
                "planning": {
                    "model": "gpt-4.1-mini",
                    "temperature": 0.25,
                },
                "writing": {
                    "model": "gpt-4.1",
                    "temperature": 0.35,
                },
                "review": {
                    "model": "gpt-4.1-mini",
                    "temperature": 0.1,
                },
                "roles": {
                    "plan_director": {
                        "model": "gpt-4.1",
                        "temperature": 0.25,
                        "max_output_tokens": 12_288,
                    },
                    "scene_writer": {
                        "max_output_tokens": 12_288,
                    },
                    "visual_director": {
                        "model": "gpt-4.1",
                        "temperature": 0.25,
                        "max_output_tokens": 8_192,
                    },
                    "publisher": {
                        "model": "gpt-4.1",
                        "temperature": 0.2,
                        "max_output_tokens": 4_096,
                    },
                },
            },
            "research": {
                "scanner": "gpt-4.1-mini",
                "reasoning": "gpt-4.1",
                "synthesis": "gpt-4.1",
                "embedding": "text-embedding-3-small",
            },
        },
        "discovery": {
            "provider": "tavily",
            "max_results": 8,
            "search_depth": "advanced",
            "idea_prompt_template": None,
        },
        "research": {
            "engine": "gpt_researcher",
            "missing_policy": "placeholder",
            "profile": "standard",
            "report_type": "deep",
            "freshness": "none",
            "tone": "objective",
            "custom_prompt": None,
            "sources": {
                "trusted_domains": [],
                "seed_urls": [],
                "documents": [],
                "complement_seed_urls": True,
            },
            "limits": {
                "timeout_sec": None,
                "max_iterations": None,
                "max_results_per_query": None,
            },
        },
        "inputs": {
            "inherit_channel_existing_assets": True,
        },
        "media_library": {
            "scan": True,
        },
        "clip_planning": {
            "max_clip_duration_sec": 7.0,
            "min_clip_duration_sec": 2.0,
        },
        "motion": {
            "enabled": True,
            "provider": "depthflow",
            "depthflow": {
                "exe": None,
                "estimator": "depth_anything_v3",
                "model": "depth-anything/DA3MONO-LARGE",
                "fps": 30,
                "ssaa": 1.5,
            },
            "fal": {
                "model": "fal-ai/kling-video/v2.1/master/image-to-video",
                "negative_prompt": "distorted hands, extra fingers, text, watermark",
            },
        },
        "captions": {
            "enabled": True,
            "highlight": {
                "enabled": True,
                "color": "#FFBF5A",
                "min_duration_sec": 0.24,
                "fade_ms": 60,
                "mode": "smart",
            },
        },
        "publish": {
            "platform": "youtube",
            "packaging": {"mode": "automatic"},
            "thumbnail": {
                "candidate_count": 3,
                "selected_candidate": "auto",
                "width": 1280,
                "height": 720,
            },
            "title_style": {
                "max_length": 72,
                "pattern": "curiosity_with_clear_subject",
                "avoid": [
                    "shocking",
                    "you won't believe",
                    "gone wrong",
                ],
            },
            "thumbnail_style": {
                "overlay_words": "2-5",
                "text_position": "left side",
                "text_color": "warm off-white",
                "stroke_color": "dark charcoal",
                "font": "bold condensed sans-serif",
                "callout_device": "auto",
                "callout_instruction": None,
                "mood": "cinematic, high contrast, emotionally clear",
                "avoid": [
                    "tiny text",
                    "busy background",
                    "misleading faces or objects",
                ],
            },
            "description_template": {
                "opening": "{hook}\n\n{summary}",
                "include_chapters": True,
                "include_sources": True,
                "closing": "Subscribe for more cinematic story-driven videos.",
            },
            "default_links": [],
            "default_hashtags": [],
            "pinned_comment_style": {
                "template": "What part of this story stayed with you most?",
            },
            "recurring_cta": "Subscribe for more cinematic documentary stories.",
        },
        "voiceover": {
            "mode": "chunked",
            "chunking": {
                "min_duration_sec": 25,
                "target_duration_sec": 60,
                "max_duration_sec": 90,
                "split_on": "sequence",
                "merge_short_scenes": True,
            },
            "assembly": {
                "stitch_master": True,
                "pause_between_chunks_sec": 0.35,
                "loudness_lufs": -16,
            },
        },
        "audio_mix": {
            "target_lufs": -16.0,
            "target_true_peak_db": -1.5,
            "target_lra": 11.0,
            "voiceover_volume": 1.0,
            "music_volume": 0.18,
            "ambience_volume": 0.08,
            "sfx_volume": 0.15,
            "sfx_moment_volume": 0.40,
            "ducking": {"enabled": True, "factor": 0.70},
        },
        "readiness": {
            "profile": "draft",
        },
        "agents": {
            "enabled": True,
            "fallback_policy": "block",
            "compliance": {"mode": "deterministic"},
            "prompt_cache": True,
            "durable_requests": "auto",
            "poll_interval_sec": 1.0,
            "max_concurrent_requests": 4,
            "timeout_sec": DEFAULT_AGENT_TIMEOUT_SEC,
            "prompt_overrides": {
                "plan_director": None,
                "scene_writer": None,
                "publisher": None,
                "packaging_reviewer": None,
            },
            "visual_director": {
                "max_parallel_scene_batches": 4,
            },
            "motion_director": {
                "max_parallel_batches": 2,
            },
            "roles": {
                "plan_director": True,
                "niche_strategist": True,
                "market_researcher": True,
                "opportunity_strategist": True,
                "scene_writer": True,
                "voice_director": True,
                "creative_director": False,
                "visual_director": True,
                "character_director": True,
                "continuity_reviewer": True,
                "sequence_director": True,
                "sequence_reviewer": True,
                "motion_director": True,
                "sound_director": True,
                "quality_reviewer": False,
                "publisher": True,
                "packaging_reviewer": True,
                "producer": False,
                "story_editor": False,
                "retention_director": False,
            },
        },
        "generation": {
            "image": {
                "enabled": True,
                "provider": "fal",
                "model": "openai/gpt-image-2",
                "reference_model": "openai/gpt-image-2/edit",
                "reference_argument": "image_urls",
                "reference_mode": "list",
                "arguments": {
                    "image_size": {"width": 1920, "height": 1080},
                    "quality": "medium",
                    "output_format": "png",
                    "num_images": 1,
                    "num_inference_steps": 4,
                },
            },
            "sequence_continuity": {
                "enabled": True,
                "mode": "hybrid",
            },
            "voice": {
                "enabled": True,
                "provider": "elevenlabs",
                "voice_id": None,
                "model": "eleven_v3",
            },
            "music": {
                "provider": "elevenlabs",
                "enabled": True,
            },
            "sfx": {
                "provider": "elevenlabs",
                "enabled": True,
            },
        },
        "quality": {
            "preproduction": {
                "required": "auto",
                "cost_forecast": {
                    "enabled": True,
                    "contingency_percent": 20,
                    "warning_limit_usd": None,
                    "hard_limit_usd": None,
                    "require_complete_pricing_for_hard_limit": True,
                    "pricing": {
                        "voice": {"provider": "elevenlabs", "per_1000_characters_usd": None},
                        "image": {"provider": "fal", "per_generation_usd": None},
                        "motion": {"provider": "depthflow", "per_second_usd": 0.0},
                        "music": {"provider": "elevenlabs", "per_minute_usd": None},
                        "sfx": {"provider": "elevenlabs", "per_generation_usd": None},
                        "review": {"provider": "openai", "per_asset_usd": None},
                    },
                },
            },
            "visual": {
                "enabled": False,
                "provider": "openai",
                "model": "gpt-4.1",
                "enforce": False,
                "max_repair_attempts": 1,
            },
            "continuity": {
                "enabled": True,
                "provider": "openai",
                "model": "gpt-4.1",
                "enforce": True,
                "reference_repair_attempts": 1,
                "shot_repair_attempts": 1,
                "generated_reference_migration": "invalidate",
                "ensemble_policy": "population_profile",
            },
            "sequence_continuity": {
                "enabled": True,
                "enforce": False,
                "shot_repair_attempts": 1,
                "bridge_fallback_attempts": 1,
            },
        },
        "stage_cache": {
            "enabled": True,
        },
    }


def _episode_config(
    *,
    channel_id: str,
    episode_id: str,
    title: str,
    production_mode: str,
    selected_opportunity_id: str | None = None,
) -> dict:

    return {
        "channel_id": channel_id,
        "episode_id": episode_id,
        "title": title,
        "source_file": "input.md",
        "production_mode": production_mode,
        "target_duration_sec": 480,
        "research_need": "auto",
        "layout_strategy": "inherit",
        "research": {
            "query": None,
            "missing_policy": "placeholder",
        },
        **(
            {"intelligence": {"selected_opportunity_id": selected_opportunity_id}}
            if selected_opportunity_id
            else {}
        ),
    }


def _strategy_readme(channel_id: str) -> str:
    return f"""# Channel Intelligence Guide

This guide explains how Obify helps choose what this channel should make next. For the
normal production workflow, return to `../README.md`.

## The Easy Way

Run one command:

```powershell
obify next-video {channel_id}
```

On the first run, Obify asks what the channel is about, who it serves, what viewers
should gain, and optionally the public YouTube channel ID. It then checks YouTube,
keeps a ranked pool of opportunities, and shows the strongest three first. Type `more`
to reveal the next page, or enter comma-separated choices such as `1,3,5`. You may leave
without selecting anything; cancellation does not change the channel.

Selections are saved in `content-backlog.yaml` without invalidating the recommendation
cache. Obify can create one or several episodes from those choices. Every episode pins
its own opportunity, and Obify asks separately before starting provider-backed planning.
The planning answer defaults to No.

Fresh evidence is reused automatically. Use `--refresh` only when you deliberately want
a new public YouTube collection:
Accepted analysis batches are checkpointed as they finish. If a later batch fails or
the run is interrupted, retrying reuses completed batches for the same scan and setup.
Requesting `more` reuses the scan, market analysis, and ranking, then prepares only
creative previews that have not already been saved.


```powershell
obify next-video {channel_id} --refresh
```

For automation, JSON output never prompts. Selection and episode creation must be
explicit:

```powershell
obify next-video {channel_id} --json
obify next-video {channel_id} --json --limit 9
obify next-video {channel_id} --json --choose 1,3
obify next-video {channel_id} --json --choose 2 --episode-id my-next-video
```

## Files You Edit

- `channel-strategy.yaml`: the channel promise, audience, pillars, exclusions, creative
  principles, goals, and priorities.
- `market-profile.yaml`: the niche, regions, formats, seed topics, search queries, your
  public channel ID, and reference channels Obify should investigate.

These are the only intelligence files you normally edit. Obify creates scans, evidence
maps, signals, decisions, queues, previews, `content-backlog.yaml`, lessons, and memory
files when needed.

## Credentials And Agents

Keep the YouTube public API key in global `settings.yaml` or the
`OBIFY_YOUTUBE_PUBLIC_API_KEY` environment variable. For owner analytics, configure the
OAuth Desktop app JSON path with `youtube.owner.client_secrets_file` or
`OBIFY_YOUTUBE_OAUTH_CLIENT_SECRETS`. Keep agent provider keys in global settings too.
Never put credentials in this folder or `channel.yaml`.

Agent-assisted interpretation uses `market_researcher`; creator-ready opportunity
previews use `opportunity_strategist`. Their enablement and model routing live under
`agents.roles` and `models.creative.roles` in `channel.yaml`.

## Advanced/Manual Workflow

Use these commands when you need to inspect or control each intelligence artifact:

```powershell
obify discover market {channel_id} --dry-run
obify discover market {channel_id}
obify discover market-map {channel_id} --agent
obify discover market-signals {channel_id}
obify strategy recommend {channel_id}
obify strategy preview {channel_id}
obify strategy select {channel_id} <opportunity-id>
```

The flow is:

```text
Configure -> Scan -> Analyze -> Recommend -> Preview -> Select -> Produce -> Learn
```

The market agent interprets collected records; it does not invent statistics. Without
an active approval, Obify uses qualitative catalog evidence and does not describe it as
trends, demand, expected views, CTR, or retention. Public YouTube references are
opportunity-discovery evidence, not factual sources for the final script.

## Optional Learning

Creator-channel analytics are optional. Connect the channel once:

```powershell
obify youtube connect {channel_id}
```

After that, `obify next-video {channel_id}` automatically reuses or synchronizes the
configured rolling owner window before ranking. The default is a rolling 90-day window
with a two-day reporting lag. `next-video --refresh` deliberately refreshes both public
and connected owner evidence. Advanced inspection and custom windows remain available:

```powershell
obify youtube sync {channel_id}
obify youtube status {channel_id}
obify youtube disconnect {channel_id}
```

Owner snapshots never silently change channel strategy or creator selection; their
bounded influence is explained on each creator card.

A YouTube Studio CSV remains available as a manual fallback:

```powershell
obify youtube import-csv {channel_id} <youtube-studio.csv>
obify strategy postmortem videos/<episode-id>
```

Imports can create candidate lessons, but only reviewed and accepted lessons influence
future videos. Use `obify strategy lessons {channel_id}` to inspect them and
`obify strategy experiment --help` for controlled creative tests.

## Advanced Operations

`market-operations.yaml` is not created by default. It appears only after you opt into
market scheduling with `obify strategy market-ops configure`. Leave scheduling disabled
until manual scans consistently produce useful recommendations.
"""


def _channel_strategy_template(channel_id: str, name: str) -> str:
    promise = f"Create clear, useful videos for {name}'s target audience."
    return (
        "# Stable channel memory used by recommendations and creative planning.\n"
        "# Replace the starter values with the channel's real strategy.\n"
        "schema_version: 1\n"
        "document_version: 1\n"
        f"channel_id: {channel_id}\n"
        f"channel_promise: {_yaml_value(promise)}\n"
        "target_audience: viewers looking for clear explanations and strong storytelling\n"
        "content_pillars: []\n"
        "exclusions: []\n"
        "preferred_formats: [long_form]\n"
        "duration_bands_sec: []\n"
        "voice_principles: []\n"
        "evidence_principles: []\n"
        "visual_principles: []\n"
        "packaging_principles: []\n"
        "retention_principles: []\n"
        "goals: []\n"
        "priorities: []\n"
        "metadata:\n"
        "  setup_state: starter\n"
        "selected_opportunity_id: null\n"
        "opportunities: []\n"
    )


def _market_profile_template(channel_id: str) -> str:
    return (
        f"# Configure this file before running `obify next-video {channel_id}`.\n"
        "# The YouTube public API key belongs in global settings.yaml or\n"
        "# OBIFY_YOUTUBE_PUBLIC_API_KEY; never place credentials in this file.\n"
        "schema_version: 1\n"
        f"channel_id: {channel_id}\n"
        'niche: ""\n'
        'audience: ""\n'
        "language: en\n"
        "regions: []\n"
        "formats: [long_form]\n"
        "horizon_days: 90\n"
        "seed_topics: []\n"
        "seed_queries: []\n"
        "exclusions: []\n"
        "# Your own public YouTube channel ID (UC...), used for upload coverage checks.\n"
        "own_channel_id: null\n"
        "# Competitor or reference channels to include in market collection.\n"
        "tracked_channel_ids: []\n"
        "objectives: []\n"
        "max_queries: 20\n"
        "metadata:\n"
        "  setup_state: starter\n"
    )


def _channel_readme(*, channel_id: str, name: str) -> str:
    return f"""# {name}


Welcome to your Obify channel workspace.

Think of this folder as your video studio. It stores your channel settings, reusable media, and every video episode you create.

## The Simple Idea

You give Obify an idea.

Obify turns it into a planned video with script, voice, timing, visuals, motion, audio, render output, and review checks.

You watch the final draft.

You approve it or ask Obify to revise it.

## Where Things Go

```text
channel.yaml      Your channel defaults
strategy/         Channel direction and YouTube market-intelligence setup
assets/           Reusable images, clips, music, and sound effects
videos/           Your episodes
```

Use `assets/` for files you may want to reuse across many videos. Use each episode's own `assets/` folder for files that belong to one video only.

## Let Intelligence Help Choose The Next Video

When you do not already have an idea, run:

```powershell
obify next-video {channel_id}
```

Obify guides first-time setup, studies fresh or cached public YouTube evidence, and
shows the strongest three plain-language choices first. Type `more` for later choices,
or enter commas such as `1,3,5` to save several ideas to
`strategy/content-backlog.yaml`. Create episodes when ready, and decide separately
whether planning should begin. Press Enter to cancel without changing the channel.

While Obify works, it shows progress for YouTube searches and evidence enrichment,
then reports how many searches, videos, and channels were checked or reused.
Successful analysis batches are saved immediately, so a retry resumes unfinished work.
Showing more or rerunning after a selection reuses unchanged scans, analysis, rankings,
and existing previews. Only missing creative preview pages are generated.


Use `--refresh` for deliberate fresh public and connected owner evidence. For
prompt-free automation, use `--json`; use `--limit 9` to return more choices,
comma-separated `--choose` values to save several ideas, and `--episode-id` when
creating one selected episode.

After publishing, connect the owned channel once with
`obify youtube connect {channel_id}`. Future `next-video` runs automatically reuse or
synchronize its read-only rolling performance window. Manual `youtube sync` and YouTube
Studio CSV import remain available for custom windows and troubleshooting. Owner
evidence never silently changes accepted strategy or creator selections; it provides a
bounded, explained channel-fit adjustment, never market demand or predicted views.

Read `strategy/README.md` for cache behavior, configuration, optional learning, and the
advanced one-command-at-a-time workflow.

## Start Another Channel From A Niche

To discover a promising channel direction and create another complete scaffold, run:

```powershell
obify new-channel
```

Obify asks what you want to create and who it should serve, checks public YouTube
evidence, ranks up to eight channel directions, and shows three at a time. Type `more`
to continue, or select several with commas and confirm each scaffold separately.
Matching fresh discovery reports are reused automatically; `--refresh` deliberately
starts a new discovery. Every new scaffold includes this guide plus its starter channel
and strategy settings.

## Step 1: Create A Video Episode

If you already know the video you want to make, create an episode directly.

Run this from anywhere:

```powershell
obify init episode {channel_id} the-hidden-cost
```

This creates a new episode folder:

```text
videos/the-hidden-cost/obify.yaml
videos/the-hidden-cost/input.md
```

If you do not know what to make yet, ask Obify for ideas first:

```powershell
obify discover web-ideas {channel_id} --prompt "strange forgotten historical events"
```

Obify will save suggestions and print a numbered list. Pick one:

```powershell
obify discover use {channel_id} 1 --episode the-hidden-cost
```

That creates the episode and writes the selected idea into `input.md`.

## Step 2: Tell Obify What The Video Is About

Open the episode config:

```powershell
notepad videos/the-hidden-cost/obify.yaml
```

Use `input.md` for the actual idea, story, article, brief, notes, or script.

Use `obify.yaml` for episode-specific overrides such as title, duration, research need, or a one-off production setting. Keep shared defaults in `channel.yaml`.

Example:

```yaml
title: The Hidden Cost
source_file: input.md
target_duration_sec: 480
production_mode: ffmpeg
research_need: auto
```

For allowed setting values, read the comments inside `channel.yaml` and each episode's `obify.yaml`.

Motion, captions, provider defaults, quality settings, and cache behavior are controlled in `channel.yaml` unless a specific episode needs to override them. New channels use DepthFlow by default, which turns still images into local cinematic camera motion. You can switch `motion.provider` to `fal` when a video needs premium cloud image-to-video movement. Obify uses the voiceover timing and clip plan to decide how long each motion clip should be, so do not set fixed motion durations manually.

## Step 3: Add Any Media You Already Have

This step is optional. If you already have images, clips, music, or sound effects, drop them into these folders.

```text
assets/stills/
assets/video/
assets/music/
assets/sfx/
```

Or place episode-only files here:

```text
videos/the-hidden-cost/assets/
```

Obify will try to reuse good existing media before generating new media.

## Step 4: Check The Episode Before Spending Credits

These commands are like checking your bag before a trip. They help catch missing files or weak setup before provider generation starts.

```powershell
obify media inspect videos/the-hidden-cost
obify proof assembly-dry-run videos/the-hidden-cost
```

If the dry run looks good, you are ready to produce.

## Step 5: Make The Video In Four Clear Steps

Most creators should use the guided flow first:

```powershell
obify plan videos/the-hidden-cost
obify prepare videos/the-hidden-cost
obify render videos/the-hidden-cost
obify review videos/the-hidden-cost
```

What those commands mean:

```text
plan     Think through the video: deep research, brief, script, scenes, upload copy, and thumbnail prompts.
prepare  Build the production plan: voice timing, visuals, sound, thumbnail candidates, and assets.
render   Create the final video files.
review   Check the result and show approval or revision actions.
```

The final output will be written inside the episode folder, usually under:

```text
videos/the-hidden-cost/dist/
```

Autopilot shortcut:

```powershell
obify produce videos/the-hidden-cost
```

`produce` runs the whole flow in one command. Use it after your channel settings, agents, and providers are already trusted.

## Step 6: See What Happened

After production, inspect the episode:

```powershell
obify inspect videos/the-hidden-cost
obify review actions videos/the-hidden-cost
```

This tells you what Obify produced, what passed, what needs attention, and what command to run next.

## Step 7: Check The Final Video

Before publishing, ask Obify to verify the final video:

```powershell
obify proof video videos/the-hidden-cost
```

This checks things like final file presence, voiceover, timing, visual media, audio mix, review status, and approval readiness.

## Step 8: Approve Or Ask For Changes

Watch the video first.

If it is good:

```powershell
obify review approve videos/the-hidden-cost --note "Approved for publish."
```

If something needs work:

```powershell
obify review request-revision videos/the-hidden-cost --note "Intro voice is too low and scene 3 needs a stronger image."
```

## If The Video Needs Research

For factual videos, Obify should research before final script, voiceover, and rendering.

1. Set `research_need` in `obify.yaml`.
2. Check the comments in `obify.yaml` for the available values.
3. Make sure the channel uses `research.engine: gpt_researcher`.
4. Run `obify plan`.
5. Inspect `cache/plans/plan-quality.json` if Obify blocks the plan.

`obify plan` runs the configured production research engine when the Producer decides source-grounding is needed.

Tavily belongs to discovery. Use it before an episode exists:

```powershell
obify discover web-ideas {channel_id} --prompt "forgotten historical mysteries"
obify discover use {channel_id} 1 --episode the-hidden-cost
```

GPT Researcher belongs to production research. Use it when an episode exists:

```powershell
obify research deep videos/the-hidden-cost
obify research normalize videos/the-hidden-cost
obify research inspect videos/the-hidden-cost
```

## The Daily Routine

Most days, you will do this:

```text
1. Create episode
2. Edit obify.yaml
3. Add optional media
4. Run dry checks
5. Plan
6. Prepare
7. Render
8. Review
9. Watch final video
10. Approve or request revision
```

## Advanced: Run One Step At A Time

Use this when you want to inspect the plan before Obify completes the whole video.

Start and stop after a stage:

```powershell
obify run videos/the-hidden-cost --stop-after script
```

Inspect what exists so far:

```powershell
obify inspect videos/the-hidden-cost
```

Run exactly the next stage:

```powershell
obify resume videos/the-hidden-cost --execute-next-stage
```

Run a few more stages:

```powershell
obify resume videos/the-hidden-cost --execute-until-complete --max-steps 3
```

Useful stop points:

```text
script              Stop after Obify writes the script plan.
timing              Stop after voice timing is planned.
visual              Stop after visual requests are planned.
asset_decisions     Stop after Obify decides reuse vs generation.
render              Stop after render jobs are planned or executed.
review              Stop after automated review.
```
"""


def _episode_readme(*, channel_id: str, episode_id: str, title: str) -> str:
    return f"""# {title}

This folder is one video episode.

Start here when you want to make, inspect, or approve this video.

## Step 1: Add The Source Material

Open:

```text
obify.yaml
input.md
```

Use `input.md` for the actual idea, story, article, notes, script, or research material.

Use `obify.yaml` for production settings. Keep `source_file: input.md` in `obify.yaml`.

For setting explanations and allowed values, open the channel-level `README.md`.

Most episodes only need you to edit `input.md`, `title`, `target_duration_sec`, `production_mode`, and `research_need`.

Motion normally comes from the channel defaults. New channels use DepthFlow by default for local cinematic motion; switch an episode to `fal` only when that video needs premium cloud image-to-video movement. Motion clip duration follows the voiceover timing, so do not set fixed motion durations manually.

## Step 2: Add Optional Media

If you already have images, video clips, music, or sound effects, place them here:

```text
assets/stills/
assets/video/
assets/music/
assets/sfx/
```

If you have no media, Obify can generate what it needs when providers are configured.

## Step 3: Check Before Production

```powershell
obify media inspect .
obify proof assembly-dry-run .
```

These checks help confirm the episode is ready before Obify spends provider credits.

## Step 4: Make The Video In Four Clear Steps

```powershell
obify plan .
obify prepare .
obify render .
obify review .
```

What those commands mean:

```text
plan     Think through the video: deep research, brief, script, scenes, upload copy, and thumbnail prompts.
prepare  Build the production plan: voice timing, visuals, sound, thumbnail candidates, and assets.
render   Create the final video files.
review   Check the result and show approval or revision actions.
```

Autopilot shortcut:

```powershell
obify produce .
```

## Step 5: Inspect The Result

```powershell
obify inspect .
obify review .
```

## Step 6: Verify The Final Video

```powershell
obify proof video .
```

## Step 7: Approve Or Request Changes

Watch the final video first.

Approve:

```powershell
obify review approve . --note "Approved for publish."
```

Request changes:

```powershell
obify review request-revision . --note "Describe exactly what should change."
```

## Advanced: Run One Step At A Time

Use this when you want to inspect the episode before Obify completes the whole video.

Start and stop after a stage:

```powershell
obify run . --stop-after script
```

Inspect what exists so far:

```powershell
obify inspect .
```

Run exactly the next stage:

```powershell
obify resume . --execute-next-stage
```

Run a few more stages:

```powershell
obify resume . --execute-until-complete --max-steps 3
```

Useful stop points:

```text
script              Stop after Obify writes the script plan.
timing              Stop after voice timing is planned.
visual              Stop after visual requests are planned.
asset_decisions     Stop after Obify decides reuse vs generation.
render              Stop after render jobs are planned or executed.
review              Stop after automated review.
```

## Files

```text
obify.yaml              Episode idea and production settings
input.md                Long idea, story, article, notes, or script
assets/stills/          Episode images
assets/video/           Episode videos
assets/music/           Episode music
assets/sfx/             Episode sound effects
cache/                  Obify plans and provider outputs
dist/                   Final video output
```

## Identity

Channel: `{channel_id}`
Episode: `{episode_id}`
"""


def _episode_input_markdown(*, title: str, source_text: str | None = None) -> str:
    if source_text and source_text.strip():
        return f"""# {title}

{source_text.strip()}
"""
    return f"""# {title}

Write or paste the source material for this video here.

This can be:

- a short idea
- a long story
- a news brief
- a documentary outline
- a script draft
- research notes
- a transcript

Obify will use this file together with `obify.yaml` to plan the video.

Replace this guide text with your real source material before production.
"""


def _assets_readme(*, scope: str) -> str:
    return f"""# Assets

Place {scope}-level media here when you already have files you want Obify to use before generating new assets.

Recommended folders:

```text
stills/   Images and reference frames
video/    Video clips and stock footage
music/    Music beds
sfx/      Sound effects and ambience
```

Obify scans these folders when `inputs.inherit_channel_existing_assets` or `media_library.scan` is enabled.
"""


def _videos_readme(*, channel_id: str) -> str:
    return f"""# Videos

Each folder in here is one Obify episode.

Create a new episode with:

```powershell
obify init episode {channel_id} my-next-video
```
"""


def _v2_project_settings(
    project: Path,
    *,
    title: str | None = None,
    prompt: str | None = None,
    prompt_file: Path | None = None,
    production_mode: str | None = None,
) -> dict:
    config = load_project_config(project).effective_config
    v2_config = config.get("v2") if isinstance(config.get("v2"), dict) else {}
    prompt_text = _prompt_text(prompt=prompt, prompt_file=prompt_file)
    config_prompt = _string_or_none(v2_config.get("prompt")) or _string_or_none(
        config.get("prompt")
    )
    source_text = (
        None
        if prompt_text is not None
        else _project_source_text(project, config=config, v2_config=v2_config)
    )
    selected_title = title or _string_or_none(config.get("title")) or project.name
    selected_prompt = prompt_text or source_text or config_prompt or selected_title
    selected_mode = (
        production_mode
        or _string_or_none(v2_config.get("production_mode"))
        or _string_or_none(config.get("production_mode"))
        or "ffmpeg"
    )
    if selected_mode != "ffmpeg":
        selected_mode = "ffmpeg"
    settings = {
        "title": selected_title,
        "prompt": selected_prompt,
        "production_mode": selected_mode,
    }
    for key in (
        "audience",
        "models",
        "ai",
        "research_need",
        "source_constraints",
        "target_duration_sec",
        "tone",
        "visual_identity",
        "research",
        "research_dossier",
        "agents",
        "clip_planning",
        "voiceover",
        "motion",
        "captions",
        "publish",
        "layout_strategy",
        "intelligence",
        "quality",
        "audio_mix",
    ):
        value = v2_config.get(key) if key in v2_config else config.get(key)
        if value is not None:
            settings[key] = value
    require_media_ready = _bool_or_none(v2_config.get("require_media_ready"))
    if require_media_ready is not None:
        settings["require_media_ready"] = require_media_ready
        settings["media_policy_source"] = "config"
    media_policy = _string_or_none(v2_config.get("media_policy"))
    if media_policy is not None:
        settings["media_policy"] = media_policy
        settings["media_policy_source"] = "config"
    visual_sources = _configured_visual_sources(config, v2_config)
    if visual_sources is not None:
        settings["visual_sources"] = _normalize_visual_sources(project, visual_sources)
    characters = config.get("characters")
    if isinstance(characters, dict):
        settings["characters"] = characters
    inputs = config.get("inputs")
    if isinstance(inputs, dict):
        settings["inputs"] = inputs
    generation = config.get("generation")
    if isinstance(generation, dict):
        settings["generation"] = generation
    try:
        settings["generation_policy"] = load_generation_policy(config)
        settings["readiness_policy"] = load_readiness_policy(_readiness_config(config, v2_config))
        settings["motion_capabilities"] = motion_provider_capabilities_from_config(config)
    except (GenerationPolicyError, MotionProviderRegistryError) as exc:
        raise click.ClickException(str(exc)) from exc
    return settings


def _readiness_config(config: dict, v2_config: dict) -> dict:
    merged = dict(config)
    if "readiness" in v2_config:
        merged["readiness"] = v2_config["readiness"]
    if "publish_readiness" in v2_config:
        merged["publish_readiness"] = v2_config["publish_readiness"]
    if "readiness_profile" in v2_config:
        merged["readiness_profile"] = v2_config["readiness_profile"]
    return merged


def _configured_visual_sources(config: dict, v2_config: dict):
    if "visual_sources" in v2_config:
        return v2_config["visual_sources"]
    if "media_sources" in v2_config:
        return v2_config["media_sources"]
    if "visual_sources" in config:
        return config["visual_sources"]
    if "media_sources" in config:
        return config["media_sources"]
    return None


def _normalize_visual_sources(project: Path, visual_sources):
    if isinstance(visual_sources, list):
        return [_normalize_visual_source(project, source) for source in visual_sources]
    if isinstance(visual_sources, dict):
        return {
            key: _normalize_visual_source(project, source) for key, source in visual_sources.items()
        }
    return visual_sources


def _normalize_visual_source(project: Path, source):
    if isinstance(source, str):
        return _normalize_media_path(project, source)
    if not isinstance(source, dict):
        return source
    normalized = dict(source)
    for key in ("source_path", "local_path", "image_path", "video_path"):
        value = normalized.get(key)
        if isinstance(value, str) and value.strip():
            normalized[key] = _normalize_media_path(project, value)
    return normalized


def _normalize_media_path(project: Path, value: str) -> str:
    path = Path(value)
    if path.is_absolute():
        return path.as_posix()
    return (project / path).as_posix()


def _configured_source_file(config: dict, v2_config: dict) -> str | None:
    for source in (v2_config, config):
        value = _string_or_none(source.get("source_file")) or _string_or_none(
            source.get("input_file")
        )
        if value is not None:
            return value
    inputs = config.get("inputs")
    if isinstance(inputs, dict):
        value = _string_or_none(inputs.get("source_file")) or _string_or_none(
            inputs.get("input_file")
        )
        if value is not None:
            return value
    return None


def _project_source_text(project: Path, *, config: dict, v2_config: dict) -> str | None:
    configured = _configured_source_file(config, v2_config)
    if configured is not None:
        source_path = _resolve_project_text_file(project, configured)
        if not source_path.exists():
            raise click.ClickException(f"source_file is missing: {source_path}")
        text = source_path.read_text(encoding="utf-8").strip()
        if not text:
            raise click.ClickException(f"source_file is empty: {source_path}")
        if _is_episode_input_guide_text(text):
            raise click.ClickException(
                f"source_file still contains the starter guide. Replace the guide text in {source_path} with the video idea."
            )
        return text
    for filename in ("input.md", "story.md"):
        path = project / filename
        if path.exists():
            text = path.read_text(encoding="utf-8").strip()
            if text and not _is_episode_input_guide_text(text):
                return text
    return None


def _resolve_project_text_file(project: Path, value: str) -> Path:
    path = Path(value).expanduser()
    if path.is_absolute():
        return path
    return project / path


def _combine_prompt_and_source(prompt: str | None, source_text: str | None) -> str | None:
    if prompt and source_text:
        return f"{prompt}\n\nSource material:\n{source_text}"
    return prompt or source_text


def _is_episode_input_guide_text(text: str) -> bool:
    normalized = text.strip().lower()
    return (
        "write or paste the source material for this video here." in normalized
        and "replace this guide text with your real source material before production."
        in normalized
    )


def _string_or_none(value) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _string_tuple(value) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value.strip(),) if value.strip() else ()
    if isinstance(value, (list, tuple)):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return ()


def _bool_or_none(value) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "yes", "on", "1"}:
            return True
        if normalized in {"false", "no", "off", "0"}:
            return False
    return None


def _durable_requests_for_provider(provider: str, value) -> bool:
    if isinstance(value, str) and value.strip().lower() == "auto":
        return provider == "openai"
    parsed = _bool_or_none(value)
    if parsed is not None:
        return parsed
    return provider == "openai"


def _requires_media_ready(settings: dict, *, cli_required: bool) -> bool:
    if cli_required:
        return True
    if settings.get("require_media_ready") is True:
        return True
    media_policy = settings.get("media_policy")
    return isinstance(media_policy, str) and media_policy.strip().lower() == "strict"


def _effective_media_policy(settings: dict) -> str:
    media_policy = settings.get("media_policy")
    if isinstance(media_policy, str) and media_policy.strip().lower() in {"advisory", "strict"}:
        return media_policy.strip().lower()
    if settings.get("require_media_ready") is True:
        return "strict"
    return "advisory"


def _media_policy_source(settings: dict) -> str:
    source = settings.get("media_policy_source")
    return source if isinstance(source, str) and source else "default"


def _v2_asset_provider_for_settings(
    settings: dict, system_settings, context: PipelineContext | None = None
):
    policy = settings.get("generation_policy")
    image_provider = None
    if policy is not None and policy.image.enabled:
        if not policy.image.model:
            raise click.ClickException(
                "generation.image.model is required when generation.image.enabled is true"
            )
        upload_cache_path = _fal_upload_cache_path(context)
        image_provider = FalImageProvider(
            client=FalSdkImageClient(
                api_key=system_settings.providers.fal.api_key,
                reference_argument=policy.image.reference_argument,
                reference_mode=policy.image.reference_mode,
                upload_cache=load_upload_cache(upload_cache_path)
                if upload_cache_path is not None
                else {},
                upload_cache_path=upload_cache_path,
            ),
            model=policy.image.model,
            reference_model=policy.image.reference_model,
            max_reference_images=policy.image.max_reference_images,
            reference_mode=policy.image.reference_mode,
            generation_arguments=policy.image.arguments,
        )
    if settings.get("visual_sources") or settings.get("media_sources"):
        fallback = image_provider if image_provider is not None else ImportedImageProvider()
        base = PlaceholderAssetProvider(
            image_provider=ImportedImageProvider(fallback=fallback),
            video_provider=ImportedVideoProvider(),
        )
    elif image_provider is not None:
        base = PlaceholderAssetProvider(image_provider=image_provider)
    else:
        base = None

    if policy is not None and (policy.music.enabled or policy.sfx.enabled):
        fallback = base or PlaceholderAssetProvider()
        client = ElevenLabsHttpAudioClient(api_key=system_settings.providers.elevenlabs.api_key)
        providers = {}
        if policy.music.enabled:
            providers["music"] = ElevenLabsAudioProvider(client=client, kind="music")
        if policy.sfx.enabled:
            providers["sfx"] = ElevenLabsAudioProvider(client=client, kind="sfx")
        return RoutedAssetProvider(fallback=fallback, providers=providers)
    if base is not None:
        return base
    return None


def _v2_motion_providers_for_settings(
    system_settings,
    project: Path,
    context: PipelineContext | None = None,
):
    upload_cache_path = _fal_upload_cache_path(context)
    return {
        "fal": FalMotionProvider(
            client=FalSdkMotionClient(
                api_key=system_settings.providers.fal.api_key,
                upload_cache=load_upload_cache(upload_cache_path)
                if upload_cache_path is not None
                else {},
                upload_cache_path=upload_cache_path,
            ),
            root=project,
        )
    }


def _fal_upload_cache_path(context: PipelineContext | None) -> Path | None:
    if context is None:
        return None
    return context.cache.provider_artifact("fal", "uploads.json")


def _v2_research_provider_for_settings(settings: dict, system_settings):
    research = settings.get("research")
    model_settings = _model_policy_settings(settings)
    model_research = _model_research_settings(model_settings)
    research_sources = (
        research.get("sources")
        if isinstance(research, dict) and isinstance(research.get("sources"), dict)
        else {}
    )
    research_limits = (
        research.get("limits")
        if isinstance(research, dict) and isinstance(research.get("limits"), dict)
        else {}
    )
    provider = None
    query = None
    report_type = "deep"
    tone = None
    custom_prompt = None
    complement_source_urls = True
    timeout_sec = None
    deep_research_breadth = None
    deep_research_depth = None
    deep_research_concurrency = None
    total_words = None
    max_iterations = None
    max_results_per_query = None
    profile = None
    freshness = None
    source_urls: tuple[str, ...] = ()
    document_urls: tuple[str, ...] = ()
    query_domains: tuple[str, ...] = ()
    report_format = None
    if isinstance(research, dict):
        provider = _string_or_none(research.get("engine")) or _string_or_none(
            research.get("provider")
        )
        query = _string_or_none(research.get("query"))
        report_type = _string_or_none(research.get("report_type")) or report_type
        tone = _string_or_none(research.get("tone"))
        custom_prompt = _string_or_none(research.get("custom_prompt"))
        profile = _string_or_none(research.get("profile"))
        freshness = _string_or_none(research.get("freshness"))
        report_format = _string_or_none(research.get("report_format"))
        source_urls = _string_tuple(
            research_sources.get("seed_urls") or research.get("source_urls")
        )
        document_urls = _string_tuple(
            research_sources.get("documents") or research.get("document_urls")
        )
        query_domains = _string_tuple(
            research_sources.get("trusted_domains") or research.get("query_domains")
        )
        raw_complement = _bool_or_none(research_sources.get("complement_seed_urls"))
        if raw_complement is None:
            raw_complement = _bool_or_none(research.get("complement_source_urls"))
        if raw_complement is not None:
            complement_source_urls = raw_complement
        timeout_sec = _bounded_int_setting(research_limits, "timeout_sec", minimum=30, maximum=3600)
        if timeout_sec is None:
            timeout_sec = _bounded_int_setting(research, "timeout_sec", minimum=30, maximum=3600)
        max_iterations = _bounded_int_setting(
            research_limits, "max_iterations", minimum=1, maximum=20
        )
        max_results_per_query = _bounded_int_setting(
            research_limits, "max_results_per_query", minimum=1, maximum=25
        )
        deep_research_breadth = _bounded_int_setting(
            research, "deep_research_breadth", minimum=1, maximum=12
        )
        deep_research_depth = _bounded_int_setting(
            research, "deep_research_depth", minimum=1, maximum=5
        )
        deep_research_concurrency = _bounded_int_setting(
            research, "deep_research_concurrency", minimum=1, maximum=8
        )
        total_words = _bounded_int_setting(research, "total_words", minimum=500, maximum=10000)
    provider = provider or _string_or_none(settings.get("research_provider"))
    if provider is None or provider in {"manual", "none", "off", "disabled"}:
        return None
    if provider in {"gpt_researcher", "gpt-researcher"}:
        return GPTResearcherProvider(
            query=query,
            report_type=report_type,
            tone=tone,
            source_urls=source_urls,
            document_urls=document_urls,
            query_domains=query_domains,
            complement_source_urls=complement_source_urls,
            custom_prompt=custom_prompt,
            profile=profile,
            freshness=freshness,
            timeout_sec=timeout_sec,
            deep_research_breadth=deep_research_breadth,
            deep_research_depth=deep_research_depth,
            deep_research_concurrency=deep_research_concurrency,
            total_words=total_words,
            max_iterations=max_iterations,
            max_results_per_query=max_results_per_query,
            scanner_model=_configured_model_name(
                model_settings, model_research, "scanner", legacy_key="scanner_model"
            ),
            reasoning_model=_configured_model_name(
                model_settings, model_research, "reasoning", legacy_key="reasoning_model"
            ),
            synthesis_model=_configured_model_name(
                model_settings, model_research, "synthesis", legacy_key="synthesis_model"
            ),
            embedding_model=_configured_model_name(
                model_settings, model_research, "embedding", legacy_key="embedding_model"
            ),
            report_format=report_format,
            openai_api_key=system_settings.providers.openai.api_key,
            anthropic_api_key=system_settings.providers.anthropic.api_key,
            tavily_api_key=system_settings.providers.tavily.api_key,
        )
    if provider == "tavily":
        raise click.ClickException(
            "research.engine=tavily is no longer a production research engine. "
            "Use research.engine=gpt_researcher, or use discovery.provider=tavily for idea discovery."
        )
    raise click.ClickException(f"unsupported research.engine: {provider}")


def _bounded_int_setting(settings: dict, key: str, *, minimum: int, maximum: int) -> int | None:
    value = settings.get(key)
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and minimum <= value <= maximum:
        return value
    return None


def _bounded_int_value(value, *, minimum: int, maximum: int) -> int | None:
    if isinstance(value, bool):
        return None
    return value if isinstance(value, int) and minimum <= value <= maximum else None


def _v2_voiceover_provider_for_settings(
    settings: dict, system_settings, *, require_configured: bool = True
):
    policy = settings.get("generation_policy")
    if policy is None or not policy.voice.enabled:
        return None
    if not policy.voice.voice_id:
        if not require_configured:
            return None
        raise click.ClickException(
            "generation.voice.voice_id is required when generation.voice.enabled is true"
        )
    if not policy.voice.model:
        if not require_configured:
            return None
        raise click.ClickException(
            "generation.voice.model is required when generation.voice.enabled is true"
        )
    return ElevenLabsVoiceoverProvider(
        client=ElevenLabsHttpVoiceClient(api_key=system_settings.providers.elevenlabs.api_key),
        voice_id=policy.voice.voice_id,
        model=policy.voice.model,
    )


def _stop_after_reaches_stage(stop_after: str | None, stage_name: str) -> bool:
    if stop_after is None:
        return True
    order = (
        "research",
        "production_brief",
        "brief_research",
        "retention",
        "editorial",
        "script",
        "script_quality",
        "scene",
        "evidence_binder",
        "plan_quality",
        "upload_package",
        "preproduction_checkpoint",
        "preproduction_approval",
        "voiceover_direction",
        "voiceover",
        "timing",
        "clip_planning",
        "visual",
        "character_reference",
        "continuity",
        "sound",
        "asset_decisions",
        "assets",
        "visual_quality",
        "visual_repair",
        "render",
        "assembly",
        "audio_mix",
        "review",
    )
    try:
        return order.index(stop_after) >= order.index(stage_name)
    except ValueError:
        return True


def _v2_visual_quality_reviewer_for_settings(settings: dict, system_settings, project: Path):
    policy = settings.get("generation_policy")
    if (
        policy is None
        or not policy.visual_quality.enabled
        or policy.visual_quality.provider != "openai"
        or not policy.visual_quality.model
    ):
        return None
    return OpenAIVisionQualityReviewer(
        client=OpenAIResponsesVisionClient(api_key=system_settings.providers.openai.api_key),
        model=policy.visual_quality.model,
        project_root=project,
    )


def _v2_visual_quality_enabled(settings: dict) -> bool:
    policy = settings.get("generation_policy")
    return bool(policy and policy.visual_quality.enabled)


def _v2_visual_quality_enforced(settings: dict) -> bool:
    policy = settings.get("generation_policy")
    return bool(policy and policy.visual_quality.enabled and policy.visual_quality.enforce)


def _v2_visual_repair_max_attempts(settings: dict) -> int:
    policy = settings.get("generation_policy")
    return policy.visual_quality.max_repair_attempts if policy else 1


def _v2_continuity_quality_enabled(settings: dict) -> bool:
    policy = settings.get("generation_policy")
    return bool(policy and policy.continuity_quality.enabled)


def _v2_continuity_quality_enforced(settings: dict) -> bool:
    policy = settings.get("generation_policy")
    return bool(
        policy
        and policy.continuity_quality.enabled
        and policy.continuity_quality.enforce
    )


def _v2_continuity_reference_repair_attempts(settings: dict) -> int:
    policy = settings.get("generation_policy")
    return policy.continuity_quality.reference_repair_attempts if policy else 1


def _v2_continuity_shot_repair_attempts(settings: dict) -> int:
    policy = settings.get("generation_policy")
    return policy.continuity_quality.shot_repair_attempts if policy else 1


def _v2_agent_registry_for_settings(settings: dict, system_settings=None) -> AgentRegistry | None:
    registry = AgentRegistry(agents={})
    agents_config = settings.get("agents")
    if isinstance(agents_config, dict) and agents_config.get("enabled", True) is not False:
        registry = _with_model_backed_agents(
            registry, _merged_agent_config(settings, agents_config), system_settings
        )
    return registry if registry.agents else None


def _merged_agent_config(settings: dict, agents_config: dict) -> dict:
    merged = dict(agents_config)
    model_settings = _model_policy_settings(settings)
    creative_models = _model_creative_settings(model_settings)
    provider = _string_or_none(creative_models.get("provider")) or _model_default_provider(
        model_settings
    )
    if provider:
        merged["provider"] = provider
    for key in (
        "model",
        "temperature",
        "base_url",
        "prompt_cache",
        "durable_requests",
        "poll_interval_sec",
        "max_concurrent_requests",
        "request_timeout_sec",
        "max_output_tokens",
        "max_retries",
    ):
        if key in creative_models and creative_models[key] is not None:
            merged[key] = creative_models[key]
    for key in ("planning", "writing", "review"):
        if isinstance(creative_models.get(key), dict):
            merged[key] = creative_models[key]
    if isinstance(creative_models.get("roles"), dict):
        merged["model_roles"] = creative_models["roles"]
    return merged


def _model_policy_settings(settings: dict) -> dict:
    models = settings.get("models")
    if isinstance(models, dict):
        return models
    legacy_ai = settings.get("ai")
    if isinstance(legacy_ai, dict):
        return legacy_ai
    return {}


def _model_creative_settings(model_settings: dict) -> dict:
    creative = model_settings.get("creative")
    if isinstance(creative, dict):
        return creative
    legacy_agents = model_settings.get("agents")
    if isinstance(legacy_agents, dict):
        return legacy_agents
    return {}


def _model_research_settings(model_settings: dict) -> dict:
    research = model_settings.get("research")
    return research if isinstance(research, dict) else {}


def _model_default_provider(model_settings: dict) -> str | None:
    return _string_or_none(model_settings.get("default_provider")) or _string_or_none(
        model_settings.get("provider")
    )


def _configured_model_name(
    model_settings: dict,
    section: dict,
    key: str,
    *,
    legacy_key: str | None = None,
) -> str | None:
    value = _string_or_none(section.get(key))
    if value is None and legacy_key is not None:
        value = _string_or_none(section.get(legacy_key))
    if value is None:
        return None
    if ":" in value:
        return value
    default_provider = _model_default_provider(model_settings)
    return f"{default_provider}:{value}" if default_provider else value


def _run_agent_acceptance_probe(
    *,
    registry: AgentRegistry,
    topic: str,
    project_root: Path,
    with_research: bool = False,
) -> tuple[str, ...]:
    context = PipelineContext(
        project_root=project_root,
        episode_id="agent-acceptance",
        settings={
            "title": "Agent Acceptance Probe",
            "prompt": topic,
            "research_need": "quick",
            **({"research_dossier": _agent_acceptance_research_dossier()} if with_research else {}),
        },
    )
    state = PipelineOrchestrator(
        [
            ResearchStage(),
            ProductionBriefStage(agents=registry),
            EditorialStage(agents=registry),
            ScriptStage(agents=registry),
            SceneStage(),
        ]
    ).run(context)
    state = state.with_timing(_agent_acceptance_timing_plan(state))
    state = PipelineOrchestrator([VisualStage(agents=registry), AssetDecisionStage()]).run(
        context, state
    )
    source_grounding_report = build_source_grounding_report(state)
    source_grounding_path = context.manifests.write_json(
        context.cache.review_artifact("source-grounding"),
        source_grounding_report,
    )
    brief = state.production_brief
    editorial = state.editorial
    script = state.script
    assets = state.assets
    if brief is None:
        raise click.ClickException(
            "agent acceptance failed: producer did not return a ProductionBrief"
        )
    if editorial is None:
        raise click.ClickException(
            "agent acceptance failed: story editor did not return an EditorialPlan"
        )
    if script is None:
        raise click.ClickException(
            "agent acceptance failed: scene writer did not return a ScriptPlan"
        )
    diagnostics = (
        tuple(brief.metadata.get("agent_diagnostics") or ())
        + tuple(editorial.metadata.get("agent_diagnostics") or ())
        + tuple(script.metadata.get("agent_diagnostics") or ())
    )
    if diagnostics:
        reasons = "; ".join(
            str(item.get("reason") or item.get("message"))
            for item in diagnostics
            if isinstance(item, dict)
        )
        raise click.ClickException(f"agent acceptance failed: {reasons}")
    if brief.metadata.get("source") != "producer_agent":
        raise click.ClickException("agent acceptance failed: producer agent was not accepted")
    if editorial.metadata.get("source") != "story_editor_agent":
        raise click.ClickException("agent acceptance failed: story editor agent was not accepted")
    if script.metadata.get("source") != "scene_writer_agent":
        raise click.ClickException("agent acceptance failed: scene writer agent was not accepted")
    if not script.segments:
        raise click.ClickException(
            "agent acceptance failed: scene writer returned no script segments"
        )
    if not state.scenes:
        raise click.ClickException(
            "agent acceptance failed: scene writer output did not become scenes"
        )
    if assets is None or not assets.requests:
        raise click.ClickException(
            "agent acceptance failed: visual director did not create AssetRequests"
        )
    visual_requests = tuple(
        request for request in assets.requests if request.metadata.get("stage") == "visual"
    )
    if not visual_requests:
        raise click.ClickException(
            "agent acceptance failed: visual director produced no visual AssetRequests"
        )
    if not any(request.metadata.get("visual_director_asset_action") for request in visual_requests):
        raise click.ClickException(
            "agent acceptance failed: visual director structured asset action was not accepted"
        )
    visual_diagnostics = tuple(assets.metadata.get("agent_diagnostics") or ())
    if visual_diagnostics:
        reasons = "; ".join(
            str(item.get("reason") or item.get("message"))
            for item in visual_diagnostics
            if isinstance(item, dict)
        )
        raise click.ClickException(
            f"agent acceptance failed: visual director output rejected: {reasons}"
        )
    if with_research:
        if state.research is None or not state.research.sources or not state.research.claims:
            raise click.ClickException("agent acceptance failed: research dossier was not supplied")
        if not any(
            beat.metadata.get("claim_ids") or beat.metadata.get("source_ids")
            for beat in editorial.beats
        ):
            raise click.ClickException(
                "agent acceptance failed: story editor beats did not normalize to research evidence IDs"
            )
        if not any(
            segment.metadata.get("claim_ids") or segment.metadata.get("source_ids")
            for segment in script.segments
        ):
            raise click.ClickException(
                "agent acceptance failed: scene writer segments did not normalize to research evidence IDs"
            )
        if not source_grounding_report.get("ready"):
            issues = source_grounding_report.get("issues") or ()
            reason = "; ".join(
                str(issue.get("message") or issue.get("code") or issue)
                for issue in issues
                if isinstance(issue, dict)
            )
            raise click.ClickException(
                f"agent acceptance failed: source-grounding proof failed: {reason}"
            )
    acceptance_path = _write_agent_acceptance_report(
        context=context,
        state=state,
        with_research=with_research,
        source_grounding_report=source_grounding_report,
        source_grounding_path=source_grounding_path,
    )
    return (
        "producer: accepted",
        f"  title: {brief.title}",
        f"  research_need: {brief.research_need}",
        f"  story_arc_beats: {len(brief.story_arc)}",
        *(
            (
                "research: accepted",
                f"  sources: {len(state.research.sources)}",
                f"  claims: {len(state.research.claims)}",
            )
            if with_research and state.research is not None
            else ()
        ),
        "story_editor: accepted",
        f"  editorial_beats: {len(editorial.beats)}",
        f"  first_visual_anchor: {editorial.beats[0].metadata.get('visual_anchor') if editorial.beats else ''}",
        *(
            ("  normalized_source_ids: " + ", ".join(_accepted_source_ids(editorial)),)
            if with_research
            else ()
        ),
        *(
            ("  normalized_claim_ids: " + ", ".join(_accepted_claim_ids(editorial)),)
            if with_research
            else ()
        ),
        "scene_writer: accepted",
        f"  script_segments: {len(script.segments)}",
        f"  first_scene_visual_anchor: {script.segments[0].metadata.get('visual_anchor') if script.segments else ''}",
        *(
            ("  script_source_ids: " + ", ".join(_accepted_script_source_ids(script)),)
            if with_research
            else ()
        ),
        *(
            ("  script_claim_ids: " + ", ".join(_accepted_script_claim_ids(script)),)
            if with_research
            else ()
        ),
        f"  scenes: {len(state.scenes)}",
        "visual_director: accepted",
        f"  visual_requests: {len(visual_requests)}",
        f"  first_asset_action: {visual_requests[0].metadata.get('visual_director_asset_action')}",
        f"  first_prompt: {visual_requests[0].prompt}",
        f"  asset_decisions: {len(state.asset_decisions.decisions) if state.asset_decisions is not None else 0}",
        *(
            (
                f"source_grounding: {source_grounding_report['status']}",
                f"  source_grounding_issues: {source_grounding_report['issue_count']}",
                f"  source_grounding_report: {context.project.relative_path(source_grounding_path)}",
            )
            if with_research
            else ()
        ),
        f"acceptance_report: {context.project.relative_path(acceptance_path)}",
    )


def _run_visual_director_acceptance_probe(
    *,
    registry: AgentRegistry,
    topic: str,
    project_root: Path,
) -> tuple[str, ...]:
    context = PipelineContext(
        project_root=project_root,
        episode_id="visual-agent-acceptance",
        settings={"title": "Visual Agent Acceptance Probe", "prompt": topic},
    )
    state = PipelineState(
        episode=EpisodePlan(
            episode_id="visual-agent-acceptance",
            title="Visual Agent Acceptance Probe",
            source_prompt=topic,
            tone="cinematic documentary",
        ),
        scenes=(
            ScenePlan(
                scene_id="scene-001",
                title="The Dry Brook",
                narration="Elijah waits beside the dry brook as the water disappears.",
                role="intro",
                beats=(
                    SceneBeat(
                        beat_id="beat-001",
                        purpose="establish",
                        description="Elijah beside a cracked dry brook in ancient Israel.",
                        kind="image",
                        start_sec=0.0,
                        end_sec=5.0,
                        metadata={
                            "visual_anchor": "Elijah beside a cracked dry brook in ancient Israel",
                            "character_ids": ("elijah",),
                        },
                    ),
                ),
            ),
        ),
        timing=TimingPlan(
            duration_sec=5.0,
            cues=(
                TimingCue(
                    cue_id="visual-agent-acceptance-cue-001",
                    scene_id="scene-001",
                    start_sec=0.0,
                    end_sec=5.0,
                    source="estimate",
                    text="Elijah waits beside the dry brook as the water disappears.",
                ),
            ),
            source="estimate",
            metadata={"source": "visual_agent_acceptance"},
        ),
    )
    result = PipelineOrchestrator([VisualStage(agents=registry), AssetDecisionStage()]).run(
        context, state
    )
    if result.assets is None or not result.assets.requests:
        raise click.ClickException(
            "visual agent acceptance failed: no visual AssetRequests were created"
        )
    request = result.assets.requests[0]
    diagnostics = tuple(result.assets.metadata.get("agent_diagnostics") or ())
    if diagnostics:
        reasons = "; ".join(
            str(item.get("reason") or item.get("message"))
            for item in diagnostics
            if isinstance(item, dict)
        )
        raise click.ClickException(
            f"visual agent acceptance failed: visual director output rejected: {reasons}"
        )
    action = request.metadata.get("visual_director_asset_action")
    if action not in {"generate", "import", "reuse_existing"}:
        raise click.ClickException(
            "visual agent acceptance failed: structured asset_action was not accepted"
        )
    if action in {"import", "reuse_existing"} and not request.metadata.get("source_path"):
        raise click.ClickException(
            "visual agent acceptance failed: import/reuse action did not include source_path"
        )
    return (
        "visual_director: accepted",
        f"  visual_requests: {len(result.assets.requests)}",
        f"  first_asset_action: {action}",
        f"  first_prompt: {request.prompt}",
        f"  asset_decisions: {len(result.asset_decisions.decisions) if result.asset_decisions is not None else 0}",
    )


def _agent_acceptance_research_dossier() -> dict:
    return {
        "topic": "Elijah by the dry brook",
        "summary": "A compact acceptance dossier for source-grounded agent testing.",
        "sources": [
            {
                "source_id": "src-1-kings-17",
                "title": "1 Kings 17",
                "source_type": "scripture",
                "notes": "Narrative source for Elijah by the brook Cherith.",
            }
        ],
        "claims": [
            {
                "claim_id": "claim-brook-dried-up",
                "text": "The brook dried up because there had been no rain in the land.",
                "source_ids": ["src-1-kings-17"],
            }
        ],
        "visual_opportunities": ["A dry streambed beside a solitary prophet."],
    }


def _agent_acceptance_timing_plan(state) -> TimingPlan:
    script = state.require_script()
    cues: list[TimingCue] = []
    cursor = 0.0
    for index, segment in enumerate(script.segments, start=1):
        duration = max(3.0, float(segment.estimated_duration_sec or 5.0))
        cues.append(
            TimingCue(
                cue_id=f"agent-acceptance-cue-{index:03d}",
                scene_id=segment.scene_id,
                script_segment_id=segment.segment_id,
                start_sec=round(cursor, 3),
                end_sec=round(cursor + duration, 3),
                source="estimate",
                text=segment.text,
                confidence=0.7,
                metadata={"source": "agent_acceptance_synthetic_timing"},
            )
        )
        cursor += duration
    return TimingPlan(
        duration_sec=round(cursor, 3),
        cues=tuple(cues),
        source="estimate",
        metadata={"source": "agent_acceptance_synthetic_timing"},
    )


def _write_agent_acceptance_report(
    *,
    context: PipelineContext,
    state: PipelineState,
    with_research: bool,
    source_grounding_report: dict,
    source_grounding_path: Path,
) -> Path:
    brief = state.require_episode()
    script = state.require_script()
    visual_requests = tuple(
        request
        for request in (state.assets.requests if state.assets is not None else ())
        if request.metadata.get("stage") == "visual"
    )
    return context.manifests.write_json(
        context.cache.review_artifact("agent-acceptance"),
        {
            "kind": "obify.v2.agent_acceptance",
            "status": "accepted",
            "episode_id": context.episode_id,
            "with_research": with_research,
            "episode": {
                "title": brief.title,
                "production_mode": brief.production_mode,
            },
            "producer": {
                "accepted": state.production_brief is not None,
                "source": state.production_brief.metadata.get("source")
                if state.production_brief
                else None,
                "research_need": state.production_brief.research_need
                if state.production_brief
                else None,
            },
            "story_editor": {
                "accepted": state.editorial is not None,
                "source": state.editorial.metadata.get("source") if state.editorial else None,
                "beat_count": len(state.editorial.beats) if state.editorial else 0,
                "source_ids": _accepted_source_ids(state.editorial) if state.editorial else (),
                "claim_ids": _accepted_claim_ids(state.editorial) if state.editorial else (),
            },
            "scene_writer": {
                "accepted": state.script is not None,
                "source": state.script.metadata.get("source") if state.script else None,
                "segment_count": len(script.segments),
                "source_ids": _accepted_script_source_ids(script),
                "claim_ids": _accepted_script_claim_ids(script),
            },
            "scene": {
                "scene_count": len(state.scenes),
            },
            "visual_director": {
                "accepted": bool(visual_requests),
                "visual_request_count": len(visual_requests),
                "actions": tuple(
                    request.metadata.get("visual_director_asset_action")
                    for request in visual_requests
                    if request.metadata.get("visual_director_asset_action")
                ),
            },
            "research": {
                "present": state.research is not None,
                "source_count": len(state.research.sources) if state.research else 0,
                "claim_count": len(state.research.claims) if state.research else 0,
                "status": state.research.metadata.get("status") if state.research else None,
            },
            "source_grounding": {
                "status": source_grounding_report.get("status"),
                "ready": source_grounding_report.get("ready"),
                "required": source_grounding_report.get("required"),
                "issue_count": source_grounding_report.get("issue_count"),
                "report_path": context.project.relative_path(source_grounding_path),
            },
        },
    )


def _accepted_claim_ids(editorial) -> tuple[str, ...]:
    values: list[str] = []
    for beat in editorial.beats:
        values.extend(str(value) for value in beat.metadata.get("claim_ids", ()))
    return tuple(dict.fromkeys(values))


def _accepted_source_ids(editorial) -> tuple[str, ...]:
    values: list[str] = []
    for beat in editorial.beats:
        values.extend(str(value) for value in beat.metadata.get("source_ids", ()))
    return tuple(dict.fromkeys(values))


def _accepted_script_claim_ids(script) -> tuple[str, ...]:
    values: list[str] = []
    for segment in script.segments:
        values.extend(str(value) for value in segment.metadata.get("claim_ids", ()))
    return tuple(dict.fromkeys(values))


def _accepted_script_source_ids(script) -> tuple[str, ...]:
    values: list[str] = []
    for segment in script.segments:
        values.extend(str(value) for value in segment.metadata.get("source_ids", ()))
    return tuple(dict.fromkeys(values))


def _with_model_backed_agents(
    registry: AgentRegistry, agents_config: dict, system_settings
) -> AgentRegistry:
    provider = _string_or_none(agents_config.get("provider")) or "openai"
    if provider not in {"openai", "anthropic", "claude"}:
        raise click.ClickException("models.creative.provider must be openai, anthropic, or claude")
    provider = "anthropic" if provider == "claude" else provider
    roles = _configured_agent_roles(agents_config)
    if not roles:
        return registry
    if system_settings is None:
        raise click.ClickException("configured model-backed agents require global settings")
    compliance_mode = _agent_compliance_mode(agents_config)
    default_temperature = _float_or_default(agents_config.get("temperature"), default=0.2)
    provider_clients: dict[str, object] = {}
    compliance_reviewer = None
    if compliance_mode == "hybrid":
        review_provider, review_model = _agent_model_for_role(
            "quality_reviewer",
            roles.get("quality_reviewer", {}),
            agents_config,
            default_provider=provider,
        )
        provider_clients[review_provider] = _agent_provider_factory(
            review_provider, agents_config, system_settings
        )
        compliance_reviewer = ModelComplianceReviewer(
            client=provider_clients[review_provider],
            model=review_model,
            provider=review_provider,
        )
    for role, role_config in roles.items():
        resolved_provider, model = _agent_model_for_role(
            role, role_config, agents_config, default_provider=provider
        )
        temperature = _agent_temperature_for_role(
            role, role_config, agents_config, default=default_temperature
        )
        if resolved_provider not in provider_clients:
            provider_clients[resolved_provider] = _agent_provider_factory(
                resolved_provider, agents_config, system_settings
            )
        client = provider_clients[resolved_provider]
        primary = ModelRoleAgent(
            role=role,
            model=model,
            client=client,
            provider=resolved_provider,
            temperature=temperature,
            name=f"{resolved_provider}_{role}",
        )
        if compliance_mode == "off":
            registry = registry.with_agent(primary)
        else:
            registry = registry.with_agent(
                CompliantAgent(
                    primary=primary,
                    reviewer=compliance_reviewer,
                    mode=compliance_mode,
                    name=f"compliant_{resolved_provider}_{role}",
                )
            )
    return registry


def _agent_compliance_mode(agents_config: dict) -> str:
    compliance = agents_config.get("compliance")
    mode = compliance.get("mode") if isinstance(compliance, dict) else None
    return mode if mode in {"off", "deterministic", "hybrid"} else "deterministic"

def _agent_model_for_role(
    role: str, role_config: dict, agents_config: dict, *, default_provider: str
) -> tuple[str, str]:
    value = _agent_policy_value_for_role(role, role_config, agents_config, "model")
    if value is None:
        value = _string_or_none(agents_config.get("model"))
    if value is None:
        bucket = _agent_model_bucket(role)
        raise click.ClickException(
            f"models.creative.{bucket}.model or models.creative.model is required for the {role} agent"
        )
    return _split_provider_model(value, default_provider=default_provider)


def _agent_temperature_for_role(
    role: str, role_config: dict, agents_config: dict, *, default: float
) -> float:
    value = _agent_policy_value_for_role(role, role_config, agents_config, "temperature")
    return _float_or_default(value, default=default)


def _agent_policy_value_for_role(role: str, role_config: dict, agents_config: dict, key: str):
    if key in role_config and role_config[key] is not None:
        return role_config[key]
    model_roles = agents_config.get("model_roles")
    if isinstance(model_roles, dict):
        model_role_config = model_roles.get(role)
        if (
            isinstance(model_role_config, dict)
            and key in model_role_config
            and model_role_config[key] is not None
        ):
            return model_role_config[key]
    bucket_config = agents_config.get(_agent_model_bucket(role))
    if isinstance(bucket_config, dict) and key in bucket_config and bucket_config[key] is not None:
        return bucket_config[key]
    return None


def _agent_model_bucket(role: str) -> str:
    if role in {"scene_writer", "voice_director"}:
        return "writing"
    if role in {
        "quality_reviewer",
        "continuity_reviewer",
        "sequence_reviewer",
        "publisher",
        "packaging_reviewer",
    }:
        return "review"
    return "planning"


_DEFAULT_ROLE_MAX_OUTPUT_TOKENS = {
    "plan_director": 12_288,
    "scene_writer": 12_288,
    "niche_strategist": 8_192,
    "market_researcher": 8_192,
    "opportunity_strategist": 8_192,
    "visual_director": 8_192,
    "character_director": 8_192,
    "continuity_reviewer": 4_096,
    "sequence_director": 8_192,
    "sequence_reviewer": 4_096,
    "producer": 6_144,
    "story_editor": 6_144,
    "retention_director": 6_144,
    "voice_director": 4_096,
    "creative_director": 4_096,
    "publisher": 4_096,
    "packaging_reviewer": 4_096,
    "motion_director": 3_072,
    "sound_director": 3_072,
    "quality_reviewer": 3_072,
}


def _agent_role_output_token_limits(
    agents_config: dict,
    *,
    global_limit_is_explicit: bool,
) -> dict[str, int]:
    limits: dict[str, int] = {}
    for role, role_config in _configured_agent_roles(agents_config).items():
        value = _agent_policy_value_for_role(
            role,
            role_config,
            agents_config,
            "max_output_tokens",
        )
        configured = _bounded_int_value(value, minimum=256, maximum=65_536)
        if configured is not None:
            limits[role] = configured
        elif not global_limit_is_explicit and role in _DEFAULT_ROLE_MAX_OUTPUT_TOKENS:
            limits[role] = _DEFAULT_ROLE_MAX_OUTPUT_TOKENS[role]
    return limits


def _split_provider_model(value, *, default_provider: str) -> tuple[str, str]:
    raw = _string_or_none(value)
    if raw is None:
        raise click.ClickException("agent model must be a non-empty string")
    if ":" in raw:
        provider, model = raw.split(":", 1)
        provider = provider.strip().lower()
        model = model.strip()
    else:
        provider = default_provider
        model = raw.strip()
    if provider == "claude":
        provider = "anthropic"
    if provider not in {"openai", "anthropic"}:
        raise click.ClickException(f"unsupported creative model provider: {provider}")
    if not model:
        raise click.ClickException("agent model must include a model name")
    return provider, model


def _agent_provider_factory(provider: str, agents_config: dict, system_settings):
    runtime_timeout = _float_or_default(
        agents_config.get("timeout_sec"),
        default=DEFAULT_AGENT_TIMEOUT_SEC,
    )
    requested_timeout = _float_or_default(
        agents_config.get("request_timeout_sec"),
        default=min(600.0, runtime_timeout),
    )
    request_timeout = max(1.0, min(requested_timeout, runtime_timeout))
    configured_max_output_tokens = _bounded_int_setting(
        agents_config,
        "max_output_tokens",
        minimum=256,
        maximum=65_536,
    )
    max_output_tokens = configured_max_output_tokens or 16_384
    role_max_output_tokens = _agent_role_output_token_limits(
        agents_config,
        global_limit_is_explicit=configured_max_output_tokens is not None,
    )
    configured_retries = _bounded_int_setting(
        agents_config,
        "max_retries",
        minimum=0,
        maximum=3,
    )
    max_retries = 1 if configured_retries is None else configured_retries
    max_concurrent_requests = (
        _bounded_int_setting(
            agents_config,
            "max_concurrent_requests",
            minimum=1,
            maximum=16,
        )
        or 4
    )
    prompt_cache = _bool_or_none(agents_config.get("prompt_cache"))
    durable_requests = _durable_requests_for_provider(
        provider, agents_config.get("durable_requests")
    )
    poll_interval_sec = max(
        0.1,
        min(
            _float_or_default(agents_config.get("poll_interval_sec"), default=1.0),
            30.0,
        ),
    )
    if provider == "openai":
        api_key = system_settings.providers.openai.api_key
        if not api_key:
            raise click.ClickException(
                "configured model-backed agents require providers.openai.api_key in settings.yaml"
            )
        return OpenAIResponsesClient(
            api_key=api_key,
            base_url=_string_or_none(agents_config.get("base_url")),
            request_timeout_sec=request_timeout,
            max_output_tokens=max_output_tokens,
            role_max_output_tokens=role_max_output_tokens,
            max_concurrent_requests=max_concurrent_requests,
            max_retries=max_retries,
            durable_requests=durable_requests,
            poll_interval_sec=poll_interval_sec,
        )
    api_key = system_settings.providers.anthropic.api_key
    if not api_key:
        raise click.ClickException(
            "configured model-backed agents require providers.anthropic.api_key in settings.yaml"
        )
    return AnthropicMessagesClient(
        api_key=api_key,
        base_url=_string_or_none(agents_config.get("base_url")),
        cache_system_prompt=True if prompt_cache is None else prompt_cache,
        request_timeout_sec=request_timeout,
        max_output_tokens=max_output_tokens,
        role_max_output_tokens=role_max_output_tokens,
        max_concurrent_requests=max_concurrent_requests,
        max_retries=max_retries,
        durable_requests=durable_requests,
        poll_interval_sec=poll_interval_sec,
    )


def _configured_agent_roles(agents_config: dict) -> dict:
    roles: dict = {}
    raw_roles = agents_config.get("roles")
    if isinstance(raw_roles, dict):
        for role, value in raw_roles.items():
            normalized = _agent_role_or_none(role)
            if normalized is None or value is False:
                continue
            roles[normalized] = value if isinstance(value, dict) else {}
    elif isinstance(raw_roles, list):
        for role in raw_roles:
            normalized = _agent_role_or_none(role)
            if normalized is not None:
                roles[normalized] = {}
    enabled_roles = agents_config.get("enabled_roles")
    if isinstance(enabled_roles, list):
        for role in enabled_roles:
            normalized = _agent_role_or_none(role)
            if normalized is not None:
                roles.setdefault(normalized, {})
    return roles


def _agent_role_or_none(value) -> str | None:
    role = _string_or_none(value)
    if role in MODEL_BACKED_AGENT_ROLES:
        return role
    return None


def _float_or_default(value, *, default: float) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and value.strip():
        try:
            return float(value)
        except ValueError:
            return default
    return default


def _v2_renderers_for_cli(ctx: click.Context, **_deprecated_options):
    return None


def _inspect_media_sources(project: Path, *, settings: dict | None = None):
    context = PipelineContext(
        project_root=project, episode_id=project.name, settings=_v2_project_settings(project)
    )
    settings = settings or _v2_project_settings(project)
    sources = _media_source_entries(settings.get("visual_sources"))
    reports = tuple(_media_source_report(source) for source in sources)
    payload = _media_source_report_payload(project=project, sources=reports, settings=settings)
    report_path = _write_media_source_report(context, payload)
    return context, sources, payload, report_path


def _media_source_entries(visual_sources) -> tuple[dict, ...]:
    if visual_sources is None:
        return ()
    if isinstance(visual_sources, list):
        return tuple(
            _media_source_entry(source, label=f"source-{index:03d}", index=index)
            for index, source in enumerate(visual_sources, start=1)
        )
    if isinstance(visual_sources, dict):
        return tuple(
            _media_source_entry(source, label=str(key), key=key)
            for key, source in visual_sources.items()
        )
    return (_media_source_entry(visual_sources, label="source-001", index=1),)


def _media_source_entry(source, *, label: str, index: int | None = None, key=None) -> dict:
    if isinstance(source, str):
        return {"label": label, "source_path": source, "index": index, "key": key}
    if isinstance(source, dict):
        entry = dict(source)
        entry.setdefault("label", str(entry.get("scene_id") or entry.get("segment_id") or label))
        if index is not None:
            entry.setdefault("index", index)
        if key is not None:
            entry.setdefault("key", key)
        return entry
    return {"label": label, "value": source, "index": index, "key": key}


def _media_source_report(source: dict) -> dict[str, str]:
    label = str(source.get("label") or source.get("scene_id") or source.get("key") or "-")
    path_value = _media_source_path(source)
    if path_value is None:
        return {
            "label": label,
            "status": "missing_path",
            "kind": _media_source_kind(source, None),
            "path": "-",
            "exists": "no",
            "supported": "no",
        }
    path = Path(path_value)
    kind = _media_source_kind(source, path)
    exists = path.exists()
    supported = _is_supported_media_source(path, kind)
    if not supported:
        status = "unsupported_extension"
    elif not exists:
        status = "missing_file"
    else:
        status = "ready"
    return {
        "label": label,
        "status": status,
        "kind": kind,
        "path": path.as_posix(),
        "exists": "yes" if exists else "no",
        "supported": "yes" if supported else "no",
    }


def _media_source_report_payload(
    *, project: Path, sources: tuple[dict[str, str], ...], settings: dict
) -> dict:
    issue_count = sum(1 for source in sources if source["status"] != "ready")
    return {
        "kind": "obify.v2.media_source_report",
        "version": 1,
        "project": project.as_posix(),
        "media_policy": _effective_media_policy(settings),
        "media_policy_source": _media_policy_source(settings),
        "media_required": _requires_media_ready(settings, cli_required=False),
        "source_count": len(sources),
        "issue_count": issue_count,
        "ready": issue_count == 0,
        "sources": list(sources),
    }


def _write_media_source_report(context: PipelineContext, payload: dict) -> Path:
    path = context.cache.plan_artifact("media-source-report")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def _media_source_path(source: dict) -> str | None:
    for key in ("source_path", "local_path", "image_path", "video_path"):
        value = source.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _media_source_kind(source: dict, path: Path | None) -> str:
    explicit = source.get("kind") or source.get("type") or source.get("media_type")
    if isinstance(explicit, str) and explicit.strip():
        normalized = explicit.strip().lower()
        if normalized in {"image", "video", "broll"}:
            return "video" if normalized == "broll" else normalized
    if isinstance(source.get("video_path"), str):
        return "video"
    if isinstance(source.get("image_path"), str):
        return "image"
    if path is not None:
        suffix = path.suffix.lower()
        if suffix in _SUPPORTED_VIDEO_SUFFIXES:
            return "video"
        if suffix in _SUPPORTED_IMAGE_SUFFIXES:
            return "image"
    return "unknown"


def _is_supported_media_source(path: Path, kind: str) -> bool:
    suffix = path.suffix.lower()
    if kind == "image":
        return suffix in _SUPPORTED_IMAGE_SUFFIXES
    if kind == "video":
        return suffix in _SUPPORTED_VIDEO_SUFFIXES
    return suffix in {*_SUPPORTED_IMAGE_SUFFIXES, *_SUPPORTED_VIDEO_SUFFIXES}


_SUPPORTED_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
_SUPPORTED_VIDEO_SUFFIXES = {".mp4", ".mov", ".mkv", ".webm"}


def _guided_pipeline_context_and_options(
    ctx: click.Context,
    episode: Path,
    *,
    title: str | None = None,
    prompt: str | None = None,
    prompt_file: Path | None = None,
    production_mode: str | None = None,
    execute_render: bool,
    require_rendered_assembly: bool,
    include_review: bool,
    stop_after: str,
    require_voiceover_provider: bool | None = None,
) -> tuple[PipelineContext, ProductionPipelineOptions]:
    settings = _v2_project_settings(
        episode,
        title=title,
        prompt=prompt,
        prompt_file=prompt_file,
        production_mode=production_mode,
    )
    context = PipelineContext(project_root=episode, episode_id=episode.name, settings=settings)
    system_settings = project_settings(ctx)
    readiness_policy = load_readiness_policy(settings)
    options = ProductionPipelineOptions(
        production_mode=settings["production_mode"],
        execute_render=execute_render,
        require_rendered_assembly=require_rendered_assembly,
        include_review=include_review,
        research_provider=_v2_research_provider_for_settings(settings, system_settings),
        asset_provider=_v2_asset_provider_for_settings(settings, system_settings, context=context),
        voiceover_provider=_v2_voiceover_provider_for_settings(
            settings,
            system_settings,
            require_configured=(
                _stop_after_reaches_stage(stop_after, "voiceover")
                if require_voiceover_provider is None
                else require_voiceover_provider
            ),
        ),
        motion_providers=_v2_motion_providers_for_settings(
            system_settings, episode, context=context
        ),
        visual_quality_reviewer=_v2_visual_quality_reviewer_for_settings(
            settings, system_settings, episode
        ),
        visual_quality_enabled=_v2_visual_quality_enabled(settings),
        continuity_quality_enabled=_v2_continuity_quality_enabled(settings),
        enforce_continuity_quality=_v2_continuity_quality_enforced(settings),
        continuity_repair_max_attempts=_v2_continuity_shot_repair_attempts(settings),
        require_visual_quality_review=_v2_visual_quality_enforced(settings)
        or readiness_policy.require_visual_quality_review,
        enforce_quality_reviewer=readiness_policy.enforce_quality_reviewer,
        readiness_policy=readiness_policy,
        visual_repair_max_attempts=_v2_visual_repair_max_attempts(settings),
        agents=_v2_agent_registry_for_settings(settings, system_settings),
        renderers=_v2_renderers_for_cli(ctx),
    )
    return context, options


def _run_guided_until(
    context: PipelineContext,
    *,
    options: ProductionPipelineOptions,
    stop_after: str,
    label: str,
    initial_state: PipelineState | None = None,
    start_after: str | None = None,
) -> PipelineState:
    try:
        options = replace(
            options,
            progress=create_cli_progress_reporter(label=label, settings=context.settings),
            progress_label=label,
        )
        return _run_production_until(
            context,
            options=options,
            stop_after=stop_after,
            initial_state=initial_state,
            start_after=start_after,
        )
    except PreProductionApprovalError as exc:
        click.secho(f"{label} blocked by pre-production approval: {exc}", fg="red")
        click.echo(f"checkpoint: {context.cache.plan_artifact(CHECKPOINT_PLAN)}")
        raise SystemExit(1) from exc
    except MotionQualityStageError as exc:
        click.secho(f"{label} blocked by motion quality: {exc}", fg="red")
        click.echo(
            "Inspect cache/plans/motion-quality.json and rerun render after motion outputs are fixed."
        )
        raise SystemExit(1) from exc
    except (VisualQualityError, VisualRepairError) as exc:
        click.secho(f"{label} blocked by visual quality: {exc}", fg="red")
        raise SystemExit(1) from exc
    except TimingAlignmentError as exc:
        click.secho(f"{label} blocked by voiceover timing: {exc}", fg="red")
        click.echo("Inspect cache/plans/voiceover-alignment.json and cache/plans/timing-plan.json.")
        raise SystemExit(1) from exc
    except (
        ElevenLabsProviderError,
        ElevenLabsAudioProviderError,
        FalImageProviderError,
        GPTResearcherError,
        OpenAIVisionReviewError,
        TavilyResearchError,
    ) as exc:
        click.secho(f"{label} failed by provider: {exc}", fg="red")
        click.echo("Retry after the provider recovers, or resume from the latest persisted stage.")
        raise SystemExit(1) from exc


def _run_production_until(
    context: PipelineContext,
    *,
    options: ProductionPipelineOptions,
    stop_after: str,
    initial_state: PipelineState | None = None,
    start_after: str | None = None,
):
    stages = build_production_stages(options)
    stage_names = tuple(stage.name for stage in stages)
    if stop_after not in stage_names:
        click.secho(f"run failed: stage {stop_after!r} is not available in this run.", fg="red")
        raise SystemExit(1)
    start_index = 0
    if start_after is not None:
        if start_after not in stage_names:
            click.secho(
                f"run failed: stage {start_after!r} is not available in this run.", fg="red"
            )
            raise SystemExit(1)
        start_index = stage_names.index(start_after) + 1
    stop_index = stage_names.index(stop_after)
    if start_index > stop_index:
        click.secho(
            f"run failed: command starts after {start_after!r} but stops at {stop_after!r}.",
            fg="red",
        )
        raise SystemExit(1)
    return PipelineOrchestrator(
        stages[start_index : stop_index + 1],
        progress=options.progress,
        progress_label=options.progress_label,
        prune_missing_plans=False,
    ).run(context, initial_state)


def _load_required_pipeline_state(
    context: PipelineContext, *, command: str, episode: Path
) -> PipelineState:
    try:
        state = load_state_from_plans(context)
    except PipelineRehydrationError as exc:
        raise click.ClickException(
            f"{command} cannot continue because the saved plan cache is invalid. Rerun: obify plan {episode}"
        ) from exc
    missing: list[str] = []
    if state.episode is None:
        missing.append("episode-plan.json")
    if state.script is None:
        missing.append("script-plan.json")
    if not state.scenes:
        missing.append("scene-plan.json")
    if command in {"prepare", "render"} and state.publish_package is None:
        missing.append("publish-package.json")
    if missing:
        raise click.ClickException(
            f"{command} requires a completed plan; missing {', '.join(missing)}. Run: obify plan {episode}"
        )
    if command == "render":
        missing_prepare = _missing_prepare_artifacts(state)
        if missing_prepare:
            raise click.ClickException(
                f"render requires completed prepare artifacts; missing {', '.join(missing_prepare)}. "
                f"Run: obify prepare {episode}"
            )
    return state


def _missing_prepare_artifacts(state: PipelineState) -> list[str]:
    missing: list[str] = []
    if state.voiceover_chunks is None:
        missing.append("voiceover-chunk-plan.json")
    if state.timing is None:
        missing.append("timing-plan.json")
    if state.clips is None:
        missing.append("clip-plan.json")
    if state.asset_decisions is None:
        missing.append("asset-decision-plan.json")
    if state.assets is None:
        missing.append("asset-plan.json")
    if state.motion is None:
        missing.append("motion-plan.json")
    return missing


def _run_pipeline_or_exit(
    episode: Path,
    *,
    require_zero_warning_review: bool = False,
    failure_label: str = "run",
    production_mode: str | None = None,
    require_media_ready: bool = False,
    require_source_grounding: bool = False,
):
    settings = _v2_project_settings(episode, production_mode=production_mode)
    if require_source_grounding:
        settings["research_missing_policy"] = "block"
        if not _source_grounding_research_need(settings):
            settings["research_need"] = "standard"
    readiness_policy = load_readiness_policy(settings)
    if require_source_grounding and not readiness_policy.require_source_grounding:
        readiness_policy = replace(readiness_policy, require_source_grounding=True)
        settings["readiness_policy"] = readiness_policy
    if require_source_grounding:
        _ensure_research_backed_pilot_ready(episode, settings=settings)
    media_ready_required = (
        _requires_media_ready(settings, cli_required=require_media_ready)
        or readiness_policy.require_media_ready
    )
    zero_warning_required = (
        require_zero_warning_review or readiness_policy.require_zero_warning_review
    )
    if media_ready_required:
        if require_media_ready:
            settings["require_media_ready"] = True
            settings["media_policy_source"] = "cli"
        context, _sources, payload, report_path = _inspect_media_sources(episode, settings=settings)
        _print_media_source_report_summary(context, report_path=report_path)
        if payload["issue_count"]:
            click.secho(
                f"{failure_label} failed: configured media sources are not ready.", fg="red"
            )
            click.echo(f"media issues: {payload['issue_count']}")
            click.echo(f"media report: {context.project.relative_path(report_path)}")
            raise SystemExit(1)
    context = PipelineContext(project_root=episode, episode_id=episode.name, settings=settings)
    system_settings = project_settings(click.get_current_context())
    options = ProductionPipelineOptions(
        production_mode=settings["production_mode"],
        execute_render=True,
        require_rendered_assembly=True,
        include_review=True,
        asset_provider=_v2_asset_provider_for_settings(settings, system_settings, context=context),
        voiceover_provider=_v2_voiceover_provider_for_settings(settings, system_settings),
        motion_providers=_v2_motion_providers_for_settings(
            system_settings, episode, context=context
        ),
        visual_quality_reviewer=_v2_visual_quality_reviewer_for_settings(
            settings, system_settings, episode
        ),
        visual_quality_enabled=_v2_visual_quality_enabled(settings),
        continuity_quality_enabled=_v2_continuity_quality_enabled(settings),
        enforce_continuity_quality=_v2_continuity_quality_enforced(settings),
        continuity_repair_max_attempts=_v2_continuity_shot_repair_attempts(settings),
        require_visual_quality_review=_v2_visual_quality_enforced(settings)
        or readiness_policy.require_visual_quality_review,
        enforce_quality_reviewer=readiness_policy.enforce_quality_reviewer,
        readiness_policy=readiness_policy,
        visual_repair_max_attempts=_v2_visual_repair_max_attempts(settings),
        agents=_v2_agent_registry_for_settings(settings, system_settings),
        progress=create_cli_progress_reporter(label=failure_label, settings=settings),
        progress_label=failure_label,
    )
    try:
        result = run_production_pipeline(context, options=options)
    except PreProductionApprovalError as exc:
        click.secho(f"{failure_label} blocked by pre-production approval: {exc}", fg="red")
        raise SystemExit(1) from exc
    except MotionQualityStageError as exc:
        click.secho(f"{failure_label} blocked by motion quality: {exc}", fg="red")
        raise SystemExit(1) from exc
    except (VisualQualityError, VisualRepairError) as exc:
        click.secho(f"{failure_label} blocked by visual quality: {exc}", fg="red")
        raise SystemExit(1) from exc
    except (
        ElevenLabsProviderError,
        ElevenLabsAudioProviderError,
        FalImageProviderError,
        OpenAIVisionReviewError,
    ) as exc:
        click.secho(f"{failure_label} failed by provider: {exc}", fg="red")
        raise SystemExit(1) from exc
    click.echo(f"run: completed assembly={result.assembly.output_path if result.assembly else '-'}")
    if result.review is None:
        click.secho(f"{failure_label} failed: review report is missing", fg="red")
        raise SystemExit(1)
    warning_count = sum(1 for finding in result.review.findings if finding.severity == "warning")
    error_count = sum(1 for finding in result.review.findings if finding.severity == "error")
    click.echo(
        f"review: {'passed' if result.review.passed else 'failed'} warnings={warning_count} errors={error_count}"
    )
    if zero_warning_required and (not result.review.passed or warning_count or error_count):
        click.secho(f"{failure_label} failed: zero-warning review required", fg="red")
        raise SystemExit(1)
    return result


def _ensure_research_backed_pilot_ready(episode: Path, *, settings: dict) -> None:
    context = PipelineContext(project_root=episode, episode_id=episode.name, settings=settings)
    dossier = load_episode_research_dossier(episode)
    summary = research_dossier_summary(dossier)
    issues = tuple(str(issue) for issue in summary.get("validation_issues", ()) or ())
    ready = bool(summary.get("ready_for_source_grounding"))
    payload = {
        "kind": "obify.v2.research_backed_pilot_preflight",
        "status": "ready" if ready else "blocked",
        "episode": episode.name,
        "research_need": settings.get("research_need"),
        "research_missing_policy": settings.get("research_missing_policy"),
        "source_count": summary.get("source_count", 0),
        "claim_count": summary.get("claim_count", 0),
        "ready_for_source_grounding": ready,
        "validation_issues": issues,
        "next_action": (
            "run the research-backed pilot"
            if ready
            else "run obify research discover/deep/import, then obify research normalize before this pilot"
        ),
    }
    report_path = context.manifests.write_json(
        context.cache.review_artifact("research-backed-pilot"), payload
    )
    click.echo(f"research-backed pilot: {payload['status']}")
    click.echo(
        "research dossier: "
        f"sources={payload['source_count']} claims={payload['claim_count']} "
        f"ready={str(ready).lower()}"
    )
    click.echo(f"research-backed report: {context.project.relative_path(report_path)}")
    if not ready:
        for issue in issues[:3]:
            click.echo(f"research issue: {issue}")
        click.secho("pilot failed: normalized source-grounded research is required", fg="red")
        raise SystemExit(1)


def _source_grounding_research_need(settings: dict) -> bool:
    value = settings.get("research_need")
    return isinstance(value, str) and value.strip().lower() in {"quick", "standard", "deep"}


def _write_produce_summary(
    context: PipelineContext, state: PipelineState, *, production_mode: str
) -> Path:
    final_output = state.assembly.output_path if state.assembly is not None else None
    review_status = "missing"
    review_summary = "No review report was produced."
    warning_count = 0
    error_count = 0
    unresolved_issues: tuple[dict, ...] = ()
    if state.review is not None:
        review_status = "passed" if state.review.passed else "failed"
        review_summary = state.review.summary
        warning_count = sum(1 for finding in state.review.findings if finding.severity == "warning")
        error_count = sum(1 for finding in state.review.findings if finding.severity == "error")
        unresolved_issues = tuple(
            _produce_issue_payload(finding) for finding in state.review.findings
        )
    if final_output and review_status == "passed":
        status = "needs_creator_review"
        next_action = (
            "Review the final video. If it is good, run obify approve with approve_with_notes; "
            "if not, request revisions."
        )
    elif final_output:
        status = "needs_revision"
        next_action = "Review the automated findings, repair the episode, then rerun obify produce."
    else:
        status = "incomplete"
        next_action = "Inspect the latest pipeline stage and resume or rerun produce."
    path = context.cache.review_artifact("produce-summary")
    payload = {
        "kind": "obify.v2.produce_summary",
        "status": status,
        "episode": context.episode_id,
        "production_mode": production_mode,
        "final_output_path": final_output,
        "assembly": {
            "present": state.assembly is not None,
            "segment_count": len(state.assembly.segment_paths) if state.assembly is not None else 0,
        },
        "render": {
            "present": state.render is not None,
            "job_count": len(state.render.jobs) if state.render is not None else 0,
        },
        "review": {
            "status": review_status,
            "summary": review_summary,
            "warning_count": warning_count,
            "error_count": error_count,
        },
        "auto_repair": _produce_auto_repair_summary(state),
        "unresolved_issue_count": len(unresolved_issues),
        "unresolved_issues": unresolved_issues,
        "next_action": next_action,
        "advanced_diagnostics": (
            "obify inspect <episode>",
            "obify proof video <episode>",
            "obify acceptance matrix <episode>",
        ),
    }
    actions = build_creator_review_actions(context.project.root, summary=payload)
    payload["creator_review_actions"] = actions["actions"]
    payload["creator_review_next_action"] = actions["next_action"]
    payload["next_action"] = actions["next_action"]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def _write_creator_review_decision(episode: Path, *, decision: str, note: str) -> None:
    context = PipelineContext(
        project_root=episode, episode_id=episode.name, settings=_v2_project_settings(episode)
    )
    try:
        state = load_state_from_plans(context)
        path = write_human_approval(
            context,
            state,
            decision=decision,  # type: ignore[arg-type]
            note=note,
            policy=load_readiness_policy(context.settings),
        )
    except (PipelineRehydrationError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    if decision == "revision_requested":
        click.secho("creator review: revision requested", fg="yellow")
        click.echo(f"approval: {context.project.relative_path(path)}")
        click.echo(f"next: obify produce {episode}")
        return
    click.secho("creator review: approved", fg="green")
    click.echo(f"approval: {context.project.relative_path(path)}")
    _print_publish_gate_summary(context)


def _print_research_summary(summary: dict) -> None:
    click.echo(f"status: {summary['status']}")
    click.echo(f"topic: {summary.get('topic') or '-'}")
    click.echo(f"sources: {summary['source_count']}")
    click.echo(f"claims: {summary['claim_count']}")
    click.echo(f"uncertainties: {summary['uncertainty_count']}")
    click.echo(f"visual opportunities: {summary['visual_opportunity_count']}")
    click.echo(
        f"source grounding ready: {str(bool(summary['ready_for_source_grounding'])).lower()}"
    )
    issues = tuple(summary.get("validation_issues") or ())
    if issues:
        click.echo("issues:")
        for issue in issues:
            click.echo(f"- {issue}")


def _produce_auto_repair_summary(state: PipelineState) -> dict:
    visual_metadata = state.visual_quality.metadata if state.visual_quality is not None else {}
    selected = visual_metadata.get("selected_asset_ids", {})
    assembly_metadata = state.assembly.metadata if state.assembly is not None else {}
    return {
        "visual_attempt_count": _int_metadata(visual_metadata.get("repair_attempt_count")),
        "selected_visual_repair_count": len(selected) if isinstance(selected, dict) else 0,
        "audio_mix_status": str(assembly_metadata.get("audio_mix_status") or "unknown"),
        "audio_mean_volume_db": assembly_metadata.get("audio_mean_volume_db"),
        "audio_max_volume_db": assembly_metadata.get("audio_max_volume_db"),
        "notes": _produce_repair_notes(state),
    }


def _produce_repair_notes(state: PipelineState) -> tuple[str, ...]:
    notes: list[str] = []
    if state.visual_quality is not None:
        attempts = _int_metadata(state.visual_quality.metadata.get("repair_attempt_count"))
        selected = state.visual_quality.metadata.get("selected_asset_ids", {})
        selected_count = len(selected) if isinstance(selected, dict) else 0
        if attempts:
            notes.append(
                f"Visual quality repair attempted {attempts} time(s); selected {selected_count} repaired asset(s)."
            )
    if state.assembly is not None:
        audio_status = state.assembly.metadata.get("audio_mix_status")
        if audio_status:
            notes.append(f"Audio mix status: {audio_status}.")
    return tuple(notes)


def _produce_issue_payload(finding: ReviewFinding) -> dict:
    return {
        "severity": finding.severity,
        "category": finding.category,
        "message": finding.message,
        "scene_id": finding.scene_id,
        "artifact_id": finding.artifact_id,
        "fix_hint": finding.fix_hint,
        "creator_visible": True,
        "suggested_action": _produce_issue_action(finding),
    }


def _produce_issue_action(finding: ReviewFinding) -> str:
    if finding.category == "visual":
        return "Let Obify retry visual repair or replace the affected media."
    if finding.category == "audio":
        return "Let Obify remix audio or inspect the audio mix report."
    if finding.category == "timing":
        return "Regenerate voiceover timing or clip planning before rerendering."
    if finding.category == "render":
        return "Rerender the failed scene or switch renderer mode."
    return finding.fix_hint or "Review this issue before approval."


def _int_metadata(value: object) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return 0
    return 0


def _print_acceptance_inspect_summary(episode: Path, *, include_publish_gate: bool = True) -> None:
    context = PipelineContext(
        project_root=episode, episode_id=episode.name, settings=_v2_project_settings(episode)
    )
    _print_provider_asset_summary(context)
    _print_visual_quality_summary(context)
    _print_motion_summary(context)
    _print_motion_quality_summary(context)
    _print_audio_mix_summary(context)
    _print_plan_summary(context, "review-report", label="review")
    if include_publish_gate:
        _print_publish_gate_summary(context)


@v2_group.command(name="inspect")
@click.argument("project", type=click.Path(exists=False, file_okay=False, path_type=Path))
def v2_inspect_cmd(project: Path) -> None:
    """Inspect persisted pipeline state and plan artifacts."""

    project_config = load_project_config(project)
    for warning in project_config.migration_warnings:
        click.secho(f"config migration: {warning}", fg="yellow")
    context = PipelineContext(
        project_root=project, episode_id=project.name, settings=_v2_project_settings(project)
    )
    latest_path = context.cache.pipeline_artifact("latest")
    if not latest_path.exists():
        click.secho(f"inspect failed: no persisted state at {latest_path}", fg="red")
        raise SystemExit(1)

    latest = _read_json(latest_path)
    plans = _plan_files(context)
    click.secho(f"state: {project.name}", fg="green")
    click.echo(f"latest stage: {latest.get('stage')}")
    state = latest.get("state") if isinstance(latest.get("state"), dict) else {}
    click.echo(f"scenes: {state.get('scene_count', 0)}")
    click.echo(f"artifacts: {state.get('artifact_count', 0)}")
    click.echo(f"plans: {len(plans)}")
    for path in plans:
        click.echo(f"- {path.name}")

    _print_cache_health_summary(context)
    _print_plan_summary(context, "scene-plan", label="scene plan")
    _print_plan_summary(context, "plan-quality", label="plan quality")
    _print_plan_summary(context, "plan-cost", label="plan cost")
    _print_plan_summary(context, "agent-latency", label="agent latency")
    _print_agent_compliance_summary(context)
    _print_media_source_report_summary(context)
    _print_media_source_summary(context)
    _print_provider_asset_summary(context)
    _print_visual_quality_summary(context)
    _print_motion_summary(context)
    _print_motion_quality_summary(context)
    _print_plan_summary(context, "render-plan", label="render plan")
    _print_plan_summary(context, "assembly-plan", label="assembly")
    _print_audio_mix_summary(context)
    _print_plan_summary(context, "review-report", label="review")
    _print_upload_package_summary(context)
    _print_preproduction_checkpoint_summary(context)
    _print_publish_gate_summary(context)
    try:
        typed_state = load_state_from_plans(context)
    except PipelineRehydrationError as exc:
        click.echo(f"resume state: not loadable - {exc}")
        click.echo(f"resume diagnostic: {_plan_rehydration_diagnostic()}")
    else:
        dry_run = plan_resume_dry_run(typed_state)
        click.echo(f"resume next stage: {dry_run.next_stage or '-'}")
        for diagnostic in _resume_diagnostics(load_resume_snapshot(context), dry_run):
            click.echo(f"resume diagnostic: {diagnostic}")
        click.echo(f"recommended command: {_recommended_resume_command(project, dry_run)}")


def _print_cache_health_summary(context: PipelineContext) -> None:
    snapshot = load_resume_snapshot(context)
    available_count = len(snapshot.available_plans)
    completed_count = len(snapshot.completed_stages)
    missing_expected = _missing_expected_plan_names(snapshot)
    status = "ready" if snapshot.resumable and not missing_expected else "needs_attention"
    if not snapshot.resumable:
        status = "missing"
    click.echo(
        f"cache health: {status} "
        f"completed={completed_count} plans={available_count} missing={len(missing_expected)}"
    )
    if snapshot.latest_stage:
        click.echo(f"cache latest stage: {snapshot.latest_stage}")
    if missing_expected:
        click.echo(f"cache missing expected plans: {_format_list(missing_expected)}")
    try:
        load_state_from_plans(context)
    except PipelineRehydrationError as exc:
        click.echo(f"cache typed state: not loadable ({exc})")
    else:
        click.echo("cache typed state: loadable")


@v2_group.command(name="resume")
@click.argument("project", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--execute-next-stage",
    is_flag=True,
    help="Execute exactly one next stage from persisted state, then stop.",
)
@click.option(
    "--execute-until-complete",
    is_flag=True,
    help="Execute multiple resume stages up to --max-steps, then stop.",
)
@click.option(
    "--max-steps",
    default=3,
    show_default=True,
    type=click.IntRange(1, 12),
    help="Maximum stages to execute with --execute-until-complete.",
)
@click.option(
    "--production-mode",
    type=click.Choice(("ffmpeg",)),
    default="ffmpeg",
    show_default=True,
    help="Renderer policy mode when the next stage needs render behavior.",
)
@click.option(
    "--execute-render", is_flag=True, help="Execute render jobs if resume reaches the render stage."
)
@click.option(
    "--require-rendered-assembly",
    is_flag=True,
    help="Only include rendered segment jobs if resume reaches the assembly stage.",
)
@click.pass_context
def v2_resume_cmd(
    ctx: click.Context,
    project: Path,
    execute_next_stage: bool,
    execute_until_complete: bool,
    max_steps: int,
    production_mode: str,
    execute_render: bool,
    require_rendered_assembly: bool,
) -> None:
    """Report or execute guarded resume steps."""

    if execute_next_stage and execute_until_complete:
        click.secho("resume failed: choose only one execution mode.", fg="red")
        raise SystemExit(1)

    settings = _v2_project_settings(project, production_mode=production_mode)
    readiness_policy = load_readiness_policy(settings)
    production_mode = settings["production_mode"]
    context = PipelineContext(project_root=project, episode_id=project.name, settings=settings)
    snapshot = load_resume_snapshot(context)
    if not snapshot.resumable:
        click.secho(
            f"resume failed: no persisted state at {context.cache.pipeline_artifact('latest')}",
            fg="red",
        )
        raise SystemExit(1)
    try:
        typed_state = load_state_from_plans(context)
    except PipelineRehydrationError as exc:
        click.secho(f"resume failed: persisted plans are not loadable: {exc}", fg="red")
        click.echo(f"resume diagnostic: {_plan_rehydration_diagnostic()}")
        raise SystemExit(1) from exc
    dry_run = plan_resume_dry_run(typed_state)
    step_result = None
    run_result = None
    system_settings = project_settings(ctx)
    resume_options = ProductionPipelineOptions(
        production_mode=production_mode,
        execute_render=execute_render,
        require_rendered_assembly=require_rendered_assembly
        or readiness_policy.require_rendered_assembly,
        research_provider=_v2_research_provider_for_settings(settings, system_settings),
        asset_provider=_v2_asset_provider_for_settings(settings, system_settings, context=context),
        voiceover_provider=_v2_voiceover_provider_for_settings(settings, system_settings),
        motion_providers=_v2_motion_providers_for_settings(
            system_settings, project, context=context
        ),
        visual_quality_reviewer=_v2_visual_quality_reviewer_for_settings(
            settings, system_settings, project
        ),
        visual_quality_enabled=_v2_visual_quality_enabled(settings),
        continuity_quality_enabled=_v2_continuity_quality_enabled(settings),
        enforce_continuity_quality=_v2_continuity_quality_enforced(settings),
        continuity_repair_max_attempts=_v2_continuity_shot_repair_attempts(settings),
        require_visual_quality_review=_v2_visual_quality_enforced(settings)
        or readiness_policy.require_visual_quality_review,
        enforce_quality_reviewer=readiness_policy.enforce_quality_reviewer,
        readiness_policy=readiness_policy,
        visual_repair_max_attempts=_v2_visual_repair_max_attempts(settings),
        agents=_v2_agent_registry_for_settings(settings, system_settings),
        renderers=_v2_renderers_for_cli(ctx),
    )
    stages_by_name = production_stage_by_name(resume_options)
    try:
        if execute_next_stage:
            step_result = execute_resume_next_stage(
                context,
                typed_state,
                stages_by_name=stages_by_name,
            )
            dry_run = plan_resume_dry_run(step_result.state)
            typed_state = step_result.state
        elif execute_until_complete:
            run_result = execute_resume_until_stop(
                context,
                typed_state,
                stages_by_name=stages_by_name,
                max_steps=max_steps,
            )
            dry_run = run_result.dry_run
            typed_state = run_result.state
    except PreProductionApprovalError as exc:
        click.secho(f"resume blocked by pre-production approval: {exc}", fg="red")
        click.echo(f"checkpoint: {context.cache.plan_artifact(CHECKPOINT_PLAN)}")
        raise SystemExit(1) from exc
    except MotionQualityStageError as exc:
        click.secho(f"resume blocked by motion quality: {exc}", fg="red")
        click.echo("inspect cache/plans/motion-quality.json before rendering.")
        raise SystemExit(1) from exc
    except (VisualQualityError, VisualRepairError) as exc:
        click.secho(f"resume blocked by visual quality: {exc}", fg="red")
        raise SystemExit(1) from exc
    except TimingAlignmentError as exc:
        click.secho(f"resume blocked by voiceover timing: {exc}", fg="red")
        click.echo(
            "inspect cache/plans/voiceover-alignment.json and cache/plans/timing-plan.json before rendering."
        )
        raise SystemExit(1) from exc
    except ValueError as exc:
        click.secho(f"resume failed: next stage cannot execute: {exc}", fg="red")
        click.echo(f"resume diagnostic: {_stage_execution_diagnostic(dry_run.next_stage)}")
        raise SystemExit(1) from exc

    click.secho(f"resume status: {project.name}", fg="green")
    click.echo(f"latest stage: {snapshot.latest_stage}")
    click.echo(f"completed stages: {_format_list(snapshot.completed_stages)}")
    click.echo(f"available plans: {_format_list(snapshot.available_plans)}")
    click.echo(f"scenes: {snapshot.state_index.get('scene_count', 0)}")
    click.echo(f"artifacts: {snapshot.state_index.get('artifact_count', 0)}")
    click.echo(f"typed state: loadable ({_typed_state_summary(typed_state)})")
    for diagnostic in _resume_diagnostics(snapshot, dry_run):
        click.echo(f"resume diagnostic: {diagnostic}")
    if step_result is not None:
        click.echo(f"executed stage: {step_result.stage_name or '-'}")
    if run_result is not None:
        click.echo(f"executed stages: {_format_list(run_result.executed_stages)}")
        click.echo(f"resume stop reason: {run_result.stop_reason}")
        click.echo(f"resume stop detail: {_resume_stop_detail(run_result.stop_reason)}")
    click.echo(f"next stage: {dry_run.next_stage or '-'}")
    click.echo(f"remaining stages: {_format_list(dry_run.remaining_stages)}")
    click.echo(f"recommended command: {_recommended_resume_command(project, dry_run)}")
    if step_result is None and run_result is None:
        click.echo("resume execution: not requested")
    elif step_result is not None:
        click.echo("resume execution: stopped after one stage")
    else:
        click.echo(f"resume execution: stopped after {len(run_result.executed_stages)} stage(s)")


def _plan_files(context: PipelineContext) -> tuple[Path, ...]:
    if not context.project.plans_dir.exists():
        return ()
    return tuple(sorted(context.project.plans_dir.glob("*.json")))


def _print_plan_summary(context: PipelineContext, plan_name: str, *, label: str) -> None:
    path = context.cache.plan_artifact(plan_name)
    if not path.exists():
        return
    data = _read_json(path)
    if plan_name == "scene-plan":
        click.echo(f"{label}: {len(data.get('scenes', []))} scene(s)")
    elif plan_name == "plan-quality":
        _print_plan_quality_command_summary(data, label=label)
    elif plan_name == "plan-cost":
        _print_plan_cost_command_summary(context, data)
    elif plan_name == "agent-latency":
        _print_agent_latency_command_summary(context, data)
    elif plan_name == "render-plan":
        jobs = data.get("jobs", [])
        statuses = _counts(job.get("status", "unknown") for job in jobs if isinstance(job, dict))
        click.echo(f"{label}: {len(jobs)} job(s), statuses: {_format_counts(statuses)}")
    elif plan_name == "assembly-plan":
        segments = data.get("segment_paths", [])
        metadata = data.get("metadata", {}) if isinstance(data.get("metadata"), dict) else {}
        manifest = metadata.get("assembly_manifest_path") or "-"
        output_status = metadata.get("final_output_status") or "unknown"
        click.echo(
            f"{label}: {len(segments)} segment(s), "
            f"output={data.get('output_path', '-')} status={output_status} manifest={manifest}"
        )
    elif plan_name == "review-report":
        status = "passed" if data.get("passed") else "failed"
        click.echo(f"{label}: {status} - {data.get('summary', '')}")


def _print_preproduction_checkpoint_summary(
    context: PipelineContext,
    checkpoint: dict | None = None,
    *,
    include_next: bool = True,
) -> None:
    payload = checkpoint
    if payload is None:
        path = context.cache.plan_artifact(CHECKPOINT_PLAN)
        if not path.exists():
            return
        loaded = _read_json(path)
        payload = loaded if isinstance(loaded, dict) else None
    if not payload:
        return
    click.echo(
        "pre-production: "
        f"{payload.get('status', 'unknown')} "
        f"ready={str(bool(payload.get('ready'))).lower()}"
    )
    click.echo(
        "pre-production approval: "
        f"required={str(bool(payload.get('approval_required'))).lower()} "
        f"status={payload.get('approval_status', 'unknown')}"
    )
    opportunity = payload.get("opportunity") if isinstance(payload.get("opportunity"), dict) else {}
    if opportunity.get("selected"):
        click.echo(
            f"opportunity: {opportunity.get('topic') or '-'} "
            f"[{opportunity.get('opportunity_id') or '-'}]"
        )
        click.echo(f"viewer promise: {opportunity.get('viewer_promise') or '-'}")
    script = payload.get("script") if isinstance(payload.get("script"), dict) else {}
    click.echo(
        "script checkpoint: "
        f"segments={script.get('segment_count', 0)} "
        f"duration={float(script.get('duration_sec') or 0.0):.1f}s"
    )
    evidence = payload.get("evidence") if isinstance(payload.get("evidence"), dict) else {}
    click.echo(
        "evidence checkpoint: "
        f"grounding={evidence.get('source_grounding_status') or '-'} "
        f"sources={evidence.get('source_count', 0)} "
        f"claims={evidence.get('claim_count', 0)} "
        f"bound_segments={evidence.get('bound_segment_count', 0)}"
    )
    packaging = payload.get("packaging") if isinstance(payload.get("packaging"), dict) else {}
    click.echo(f"package title: {packaging.get('title') or '-'}")
    concepts = (
        packaging.get("thumbnail_concepts")
        if isinstance(packaging.get("thumbnail_concepts"), list)
        else []
    )
    if concepts:
        overlays = ", ".join(
            str(item.get("overlay_text") or "-") for item in concepts if isinstance(item, dict)
        )
        click.echo(f"thumbnail options: {overlays}")
    cost = payload.get("cost") if isinstance(payload.get("cost"), dict) else {}
    remaining = cost.get("estimated_remaining_cost_usd")
    upper = cost.get("estimated_remaining_upper_usd")
    remaining_text = (
        f"USD {float(remaining):.4f}" if isinstance(remaining, (int, float)) else "unknown"
    )
    upper_text = f"USD {float(upper):.4f}" if isinstance(upper, (int, float)) else "unknown"
    click.echo(
        "cost checkpoint: "
        f"planning=USD {float(cost.get('known_planning_cost_usd') or 0.0):.4f} "
        f"remaining={remaining_text} upper={upper_text} "
        f"forecast={cost.get('forecast_status') or 'missing'}"
    )
    forecast = cost.get("forecast") if isinstance(cost.get("forecast"), dict) else {}
    components = (
        forecast.get("components") if isinstance(forecast.get("components"), (list, tuple)) else ()
    )
    for item in components:
        if not isinstance(item, dict):
            continue
        amount = item.get("expected_cost_usd")
        amount_text = (
            f"USD {float(amount):.4f}" if isinstance(amount, (int, float)) else "price unknown"
        )
        click.echo(
            f"- {item.get('component')}: {item.get('provider')} "
            f"{item.get('expected_quantity')} {item.get('unit')} = {amount_text}"
        )
    budget = forecast.get("budget") if isinstance(forecast.get("budget"), dict) else {}
    click.echo(
        "budget guard: "
        f"status={budget.get('status', 'not_configured')} "
        f"warning={budget.get('warning_limit_usd')} hard={budget.get('hard_limit_usd')}"
    )
    limitations = payload.get("limitations") if isinstance(payload.get("limitations"), list) else []
    if limitations:
        click.echo(f"known limitations: {len(limitations)}")
        for item in limitations[:4]:
            if isinstance(item, dict):
                click.echo(f"- {item.get('message') or item.get('code') or 'Unknown limitation.'}")
    failed = tuple(
        item
        for item in payload.get("checks", ())
        if isinstance(item, dict) and item.get("required") and not item.get("passed")
    )
    if failed:
        click.echo(f"failed checkpoint checks: {len(failed)}")
        for item in failed:
            click.echo(f"- {item.get('id')}: {item.get('detail')}")
    click.echo(
        f"pre-production report: {context.project.relative_path(context.cache.plan_artifact(CHECKPOINT_PLAN))}"
    )
    if include_next:
        click.echo(f"next: {payload.get('next_action') or 'Inspect the checkpoint.'}")


def _print_upload_package_summary(context: PipelineContext, package: object | None = None) -> None:
    payload = _upload_package_payload(context, package)
    if not payload:
        return
    package_path = context.cache.plan_artifact("publish-package")
    title = str(payload.get("title") or "-")
    description = str(payload.get("description") or "").strip()
    tags = payload.get("tags") if isinstance(payload.get("tags"), list) else []
    chapters = payload.get("chapters") if isinstance(payload.get("chapters"), list) else []
    candidates = (
        payload.get("thumbnail_candidates")
        if isinstance(payload.get("thumbnail_candidates"), list)
        else []
    )
    selected_thumbnail = _upload_thumbnail_summary_path(context) or str(
        payload.get("selected_thumbnail_path")
        or _selected_thumbnail_from_candidates(candidates)
        or "-"
    )
    metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
    publisher_status = metadata.get("publisher_status") or "-"
    click.echo(f"upload package: ready - {context.project.relative_path(package_path)}")
    handoff_path = context.project.dist_dir / "upload" / "publish.md"
    if handoff_path.exists():
        click.echo(f"upload handoff: {context.project.relative_path(handoff_path)}")
    click.echo(f"upload title: {title}")
    click.echo(
        "upload description: "
        f"{len(description)} chars, chapters={len(chapters)}, tags={len(tags)}, publisher={publisher_status}"
    )
    click.echo(f"thumbnail: {selected_thumbnail} ({len(candidates)} candidate(s))")


def _upload_package_payload(context: PipelineContext, package: object | None = None) -> dict | None:
    if package is not None:
        try:
            return asdict(package)
        except TypeError:
            if isinstance(package, dict):
                return package
    path = context.cache.plan_artifact("publish-package")
    if not path.exists():
        return None
    data = _read_json(path)
    return data if isinstance(data, dict) else None


def _selected_thumbnail_from_candidates(candidates: list) -> str | None:
    for candidate in candidates:
        if (
            isinstance(candidate, dict)
            and candidate.get("selected") is True
            and candidate.get("path")
        ):
            return str(candidate.get("path"))
    return None


def _upload_thumbnail_summary_path(context: PipelineContext) -> str | None:
    path = context.project.dist_dir / "upload" / "thumbnail.png"
    if path.exists():
        return context.project.relative_path(path)
    return None


def _print_agent_compliance_summary(context: PipelineContext) -> None:
    path = context.cache.plan_artifact("agent-compliance")
    if not path.exists():
        return
    report = _read_json(path)
    if not isinstance(report, dict):
        return
    click.echo(
        "agent compliance: "
        f"{report.get('status', 'unknown')} "
        f"(audited={report.get('audited_call_count', 0)}, "
        f"risks={report.get('accepted_with_instruction_risk_count', 0)}, non-blocking)"
    )

def _print_plan_quality_command_summary(plan_quality: dict, *, label: str = "plan quality") -> None:
    if not isinstance(plan_quality, dict) or not plan_quality:
        click.echo(f"{label}: missing")
        return
    status = plan_quality.get("status") or "unknown"
    findings = (
        plan_quality.get("findings") if isinstance(plan_quality.get("findings"), list) else []
    )
    error_count = sum(
        1 for item in findings if isinstance(item, dict) and item.get("severity") == "error"
    )
    warning_count = sum(
        1 for item in findings if isinstance(item, dict) and item.get("severity") == "warning"
    )
    click.echo(
        f"{label}: {status} "
        f"(errors={error_count}, warnings={warning_count}, duration_ratio={plan_quality.get('duration_ratio', '-')})"
    )
    for item in findings[:3]:
        if not isinstance(item, dict):
            continue
        click.echo(f"- {item.get('severity', 'warning')}: {item.get('message', '')}")
    if len(findings) > 3:
        click.echo(f"- ... {len(findings) - 3} more finding(s)")


def _write_partial_plan_cost_report(context: PipelineContext) -> None:
    report = build_plan_cost_report_from_artifacts(context)
    if report.get("item_count"):
        write_plan_cost_report(context, report)


def _print_plan_cost_command_summary(context: PipelineContext, report: dict | None = None) -> None:
    if not isinstance(report, dict) or not report:
        path = context.cache.plan_artifact("plan-cost")
        if not path.exists():
            return
        report = _read_json(path)
        if not isinstance(report, dict):
            return
    known_cost = report.get("known_cost_usd")
    unknown_count = int(report.get("unknown_cost_item_count") or 0)
    coverage = str(report.get("coverage") or "unknown")
    if isinstance(known_cost, (int, float)):
        suffix = "known" if coverage == "partial" else "estimated"
        click.echo(f"plan cost: ${float(known_cost):.4f} {suffix}")
    else:
        click.echo("plan cost: unknown")
    if unknown_count:
        click.echo(f"cost coverage: partial ({unknown_count} item(s) without reported token usage)")
    click.echo(
        f"cost report: {context.project.relative_path(context.cache.plan_artifact('plan-cost'))}"
    )


def _print_agent_latency_command_summary(
    context: PipelineContext, report: dict | None = None
) -> None:
    if not isinstance(report, dict) or not report:
        path = context.cache.plan_artifact("agent-latency")
        if not path.exists():
            return
        report = _read_json(path)
        if not isinstance(report, dict):
            return
    call_count = int(report.get("agent_call_count") or 0)
    total = report.get("total_agent_latency_sec")
    if call_count <= 0:
        click.echo("agent latency: no model-backed agent calls reported")
        return
    click.echo(f"agent latency: {call_count} call(s), {float(total or 0.0):.1f}s reported")
    slowest = report.get("slowest_agent") if isinstance(report.get("slowest_agent"), dict) else None
    if slowest:
        role = slowest.get("role") or slowest.get("stage") or "agent"
        click.echo(f"slowest agent: {role} {float(slowest.get('latency_sec') or 0.0):.1f}s")
    click.echo(
        f"latency report: {context.project.relative_path(context.cache.plan_artifact('agent-latency'))}"
    )


def _print_media_source_summary(context: PipelineContext) -> None:
    asset_plan_path = context.cache.plan_artifact("asset-plan")
    if not asset_plan_path.exists():
        return
    asset_plan = _read_json(asset_plan_path)
    assets = [asset for asset in asset_plan.get("assets", []) if isinstance(asset, dict)]
    media_assets = [asset for asset in assets if asset.get("kind") in {"image", "video"}]
    if not media_assets:
        return

    requests = {
        request.get("request_id"): request
        for request in asset_plan.get("requests", [])
        if isinstance(request, dict) and request.get("request_id")
    }
    consumers = _render_consumers_by_asset_id(context)
    imported_count = sum(1 for asset in media_assets if _metadata(asset).get("imported") is True)
    placeholder_count = sum(
        1 for asset in media_assets if _metadata(asset).get("placeholder") is True
    )
    fallback_count = sum(
        1 for asset in media_assets if _metadata(asset).get("import_fallback_reason")
    )
    click.echo(
        "media sources: "
        f"{len(media_assets)} asset(s), imported={imported_count}, placeholder={placeholder_count}, fallback={fallback_count}"
    )
    for asset in media_assets:
        metadata = _metadata(asset)
        asset_id = str(asset.get("asset_id") or "-")
        kind = str(asset.get("kind") or "-")
        status = _media_asset_status(metadata)
        cached_path = str(asset.get("path") or "-")
        request = requests.get(asset_id, {})
        source_path = (
            metadata.get("source_path")
            or _metadata(request).get("source_path")
            or request.get("source_path")
        )
        consumed_by = ", ".join(consumers.get(asset_id, ())) or "-"
        provider = metadata.get("provider") or "-"
        click.echo(
            f"- {asset_id} [{kind}] {status} provider={provider} "
            f"cache={cached_path} source={source_path or '-'} consumed_by={consumed_by}"
        )


def _print_media_source_report_summary(
    context: PipelineContext, *, report_path: Path | None = None
) -> None:
    path = report_path or context.cache.plan_artifact("media-source-report")
    if not path.exists():
        return
    data = _read_json(path)
    click.echo(
        "media preflight: "
        f"{data.get('source_count', 0)} source(s), "
        f"issues={data.get('issue_count', 0)}, "
        f"ready={str(bool(data.get('ready'))).lower()}, "
        f"policy={data.get('media_policy', 'advisory')}, "
        f"source={data.get('media_policy_source', 'default')}, "
        f"report={context.project.relative_path(path)}"
    )


def _print_provider_asset_summary(context: PipelineContext) -> None:
    path = context.cache.plan_artifact("asset-plan")
    if not path.exists():
        return
    data = _read_json(path)
    assets = [asset for asset in data.get("assets", []) if isinstance(asset, dict)]
    if not assets:
        return
    provider_counts: dict[str, int] = {}
    kind_counts: dict[str, int] = {}
    placeholder_count = 0
    for asset in assets:
        kind = str(asset.get("kind") or "unknown")
        metadata = _metadata(asset)
        provider = str(metadata.get("provider") or "unknown")
        provider_counts[provider] = provider_counts.get(provider, 0) + 1
        kind_counts[kind] = kind_counts.get(kind, 0) + 1
        if metadata.get("placeholder") is True:
            placeholder_count += 1
    click.echo(
        "provider assets: "
        f"total={len(assets)} placeholders={placeholder_count} "
        f"kinds={_format_counts(kind_counts)} providers={_format_counts(provider_counts)}"
    )


def _print_visual_quality_summary(context: PipelineContext) -> None:
    path = context.cache.plan_artifact("visual-quality-plan")
    if not path.exists():
        return
    data = _read_json(path)
    decisions = [item for item in data.get("decisions", []) if isinstance(item, dict)]
    statuses = _counts(item.get("status", "unknown") for item in decisions)
    metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    selected = (
        metadata.get("selected_asset_ids")
        if isinstance(metadata.get("selected_asset_ids"), dict)
        else {}
    )
    click.echo(
        "visual quality: "
        f"decisions={len(decisions)} statuses={_format_counts(statuses)} "
        f"reviewer={metadata.get('reviewer', '-')} repairs={metadata.get('repair_attempt_count', 0)} "
        f"selected_repairs={len(selected)}"
    )
    unresolved = [
        str(item.get("asset_id") or "-")
        for item in decisions
        if item.get("status") not in {"approved"}
        and str(item.get("asset_id") or "").split("--repair-", 1)[0] not in selected
    ]
    if unresolved:
        click.echo(f"visual quality unresolved: {', '.join(unresolved[:8])}")


def _print_motion_summary(context: PipelineContext) -> None:
    path = context.cache.plan_artifact("motion-plan")
    if not path.exists():
        return
    data = _read_json(path)
    clips = [item for item in data.get("clips", []) if isinstance(item, dict)]
    results = [item for item in data.get("results", []) if isinstance(item, dict)]
    metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    result_statuses = _counts(item.get("status", "unknown") for item in results)
    ready = sum(1 for item in clips if item.get("status") in {"rendered", "ready"})
    failed = sum(1 for item in clips if item.get("status") == "failed")
    provider = data.get("provider", "-")
    click.echo(
        "motion: "
        f"provider={provider} engine={_motion_provider_engine(provider)} "
        f"clips={len(clips)} ready={ready} failed={failed} "
        f"outputs={_format_counts(result_statuses) if result_statuses else '-'} "
        f"reused={metadata.get('motion_render_reused_count', 0)} "
        f"new={metadata.get('motion_render_new_count', 0)} "
        f"render_failed={metadata.get('motion_render_failed_count', 0)}"
    )


def _print_motion_quality_summary(context: PipelineContext) -> None:
    path = context.cache.plan_artifact("motion-quality")
    if not path.exists():
        return
    data = _read_json(path)
    metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    failed = data.get("failed_clip_ids") if isinstance(data.get("failed_clip_ids"), list) else []
    findings = [item for item in data.get("findings", []) if isinstance(item, dict)]
    issue_counts = _motion_quality_issue_counts(findings)
    click.echo(
        "motion quality: "
        f"status={data.get('status', 'unknown')} "
        f"checked={metadata.get('checked_count', len(data.get('checked_clip_ids') or []))} "
        f"failed={metadata.get('failed_count', len(failed))} "
        f"issues={_format_counts(issue_counts) if issue_counts else '-'}"
    )
    if failed:
        click.echo(f"motion quality failed clips: {', '.join(str(item) for item in failed[:8])}")


def _motion_quality_issue_counts(findings: list[dict]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for finding in findings:
        issues = finding.get("issues")
        if not isinstance(issues, list | tuple):
            continue
        for issue in issues:
            key = str(issue or "").strip() or "unknown"
            counts[key] = counts.get(key, 0) + 1
    return counts


def _print_audio_mix_summary(context: PipelineContext) -> None:
    path = context.cache.review_artifact("audio-mix")
    if not path.exists():
        return
    data = _read_json(path)
    inputs = [item for item in data.get("inputs", []) if isinstance(item, dict)]
    kinds = _counts(item.get("kind", "unknown") for item in inputs)
    audio_roles = _counts(item.get("audio_role", "unknown") for item in inputs)
    click.echo(
        "audio mix: "
        f"status={data.get('status', 'unknown')} inputs={len(inputs)} kinds={_format_counts(kinds)} "
        f"audio_roles={_format_counts(audio_roles) if audio_roles else '-'} "
        f"output={context.project.relative_path(Path(str(data.get('output_path')))) if data.get('output_path') else '-'}"
    )


def _print_publish_gate_summary(context: PipelineContext) -> None:
    path = context.cache.review_artifact("human-approval")
    data = _read_json(path) if path.exists() else {}
    decision = (
        data.get("decision")
        if data.get("decision") in {"approve", "approve_with_notes", "revision_requested"}
        else None
    )
    try:
        state = load_state_from_plans(context)
        report = build_publish_readiness_report(
            context,
            state,
            decision=decision,  # type: ignore[arg-type]
            policy=load_readiness_policy(context.settings),
        )
        gate = report["gate"]
    except (PipelineRehydrationError, ValueError, GenerationPolicyError):
        report = None
        gate = data.get("publish_gate") if isinstance(data.get("publish_gate"), dict) else {}
    if not path.exists():
        if not gate:
            click.echo("publish gate: awaiting_human_approval")
            return
    click.echo(
        "publish gate: "
        f"status={gate.get('status', 'unknown')} "
        f"final={gate.get('final_status', 'unknown')} "
        f"technical={str(bool(gate.get('technical_passed'))).lower()} "
        f"creative={str(bool(gate.get('creative_approved'))).lower()} "
        f"publishable={str(bool(gate.get('publishable'))).lower()} "
        f"decision={decision or '-'}"
    )
    if report is not None:
        _print_publish_readiness_report(report)


def _print_publish_readiness_report(report: dict) -> None:
    click.echo(
        "publish readiness: "
        f"profile={report.get('profile', 'unknown')} "
        f"status={report.get('status', 'unknown')} "
        f"required={report.get('required_check_count', 0)} "
        f"failed={report.get('failed_required_check_count', 0)}"
    )
    if report.get("reason"):
        click.echo(f"publish reason: {report['reason']}")
    if report.get("next_action"):
        click.echo(f"publish next: {report['next_action']}")
    failed = (
        report.get("failed_required_checks")
        if isinstance(report.get("failed_required_checks"), (list, tuple))
        else ()
    )
    for check in list(failed)[:5]:
        if isinstance(check, dict):
            click.echo(
                f"- failed: {check.get('label', check.get('id', '-'))} ({check.get('detail', '-')})"
            )


def _render_consumers_by_asset_id(context: PipelineContext) -> dict[str, tuple[str, ...]]:
    render_plan_path = context.cache.plan_artifact("render-plan")
    if not render_plan_path.exists():
        return {}
    render_plan = _read_json(render_plan_path)
    consumers: dict[str, list[str]] = {}
    for job in render_plan.get("jobs", []):
        if not isinstance(job, dict):
            continue
        job_id = str(job.get("job_id") or "-")
        for asset_id in job.get("input_asset_ids", []) or []:
            consumers.setdefault(str(asset_id), []).append(job_id)
    return {asset_id: tuple(job_ids) for asset_id, job_ids in consumers.items()}


def _media_asset_status(metadata: dict) -> str:
    if metadata.get("imported") is True:
        return "imported"
    if metadata.get("import_fallback_reason"):
        return f"fallback:{metadata['import_fallback_reason']}"
    if metadata.get("placeholder") is True:
        return "placeholder"
    return "generated"


def _metadata(value: dict) -> dict:
    metadata = value.get("metadata") if isinstance(value, dict) else None
    return metadata if isinstance(metadata, dict) else {}


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _counts(values) -> dict[str, int]:
    counts: dict[str, int] = {}
    for value in values:
        counts[str(value)] = counts.get(str(value), 0) + 1
    return counts


def _format_counts(counts: dict[str, int]) -> str:
    if not counts:
        return "-"
    return ", ".join(f"{key}={value}" for key, value in sorted(counts.items()))


def _safe_provider_reference(value: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}/... len={len(value)}"
    return f"provider-reference len={len(value)}"


def _format_list(values) -> str:
    return ", ".join(str(value) for value in values) if values else "-"


def _recommended_resume_command(project: Path, dry_run) -> str:
    base = f"obify resume {project}"
    if dry_run.next_stage == "preproduction_approval":
        return f"obify preproduction summary {project}"
    if dry_run.next_stage is None:
        return f"obify inspect {project}"
    flags = ("--execute-next-stage",) + resume_option_flags_for_stage(dry_run.next_stage)
    return f"{base} {' '.join(flags)}"


def _resume_diagnostics(snapshot, dry_run) -> tuple[str, ...]:
    diagnostics: list[str] = []
    latest_stage = snapshot.latest_stage
    if latest_stage and latest_stage not in dry_run.completed_stages:
        if latest_stage == dry_run.next_stage:
            diagnostics.append(
                f"latest checkpoint '{latest_stage}' is not represented in loadable plans; "
                f"resume will start at '{dry_run.next_stage}' to rebuild that stage."
            )
        else:
            diagnostics.append(
                f"latest checkpoint '{latest_stage}' is ahead of loadable typed state; "
                f"resume will start at '{dry_run.next_stage or 'complete'}'."
            )
    missing_expected = _missing_expected_plan_names(snapshot)
    if missing_expected:
        diagnostics.append(f"missing expected plan artifact(s): {_format_list(missing_expected)}")
    return tuple(diagnostics)


def _missing_expected_plan_names(snapshot) -> tuple[str, ...]:
    expected = {
        "production_brief": "production-brief.json",
        "brief_research": "research-dossier.json",
        "retention": "retention-plan.json",
        "episode": "episode-plan.json",
        "editorial": "editorial-plan.json",
        "script": "script-plan.json",
        "script_quality": "script-quality.json",
        "scene": "scene-plan.json",
        "evidence_binder": "evidence-binder.json",
        "plan_quality": "plan-quality.json",
        "upload_package": "publish-package.json",
        "preproduction_checkpoint": "preproduction-checkpoint.json",
        "preproduction_approval": "preproduction-approval.json",
        "voiceover": "timing-plan.json",
        "timing": "timing-plan.json",
        "clip_planning": "clip-plan.json",
        "visual": "asset-plan.json",
        "continuity": "continuity-plan.json",
        "sound": "asset-plan.json",
        "asset_decisions": "asset-decision-plan.json",
        "assets": "asset-plan.json",
        "visual_quality": "visual-quality-plan.json",
        "visual_repair": "visual-quality-plan.json",
        "render": "render-plan.json",
        "assembly": "assembly-plan.json",
        "review": "review-report.json",
    }
    missing: list[str] = []
    available = set(snapshot.available_plans)
    for stage_name in snapshot.completed_stages:
        plan_name = expected.get(stage_name)
        if plan_name and plan_name not in available and plan_name not in missing:
            missing.append(plan_name)
    return tuple(missing)


def _plan_rehydration_diagnostic() -> str:
    return "inspect cache/plans/*.json, restore the missing or malformed plan, or rerun the last safe checkpoint."


def _stage_execution_diagnostic(stage_name: str | None) -> str:
    if stage_name == "preproduction_approval":
        return "review and approve the current plan with obify preproduction summary <episode>."
    if stage_name is None:
        return "no next stage is available; run `obify inspect` to confirm completion."
    flags = resume_option_flags_for_stage(stage_name)
    if flags:
        return (
            f"retry the recommended command with {' '.join(flags)} if the stage should execute now."
        )
    return "run `obify inspect` and check the persisted plans before retrying resume."


def _resume_stop_detail(reason: str) -> str:
    details = {
        "complete": "pipeline is complete",
        "max_steps": "reached --max-steps before completion",
        "no_progress": "last stage did not advance the next-stage cursor",
        "not_executed": "no stage was executed",
    }
    return details.get(reason, reason)


def _typed_state_summary(state) -> str:
    names = []
    for name in (
        "episode",
        "retention",
        "editorial",
        "script",
        "timing",
        "assets",
        "render",
        "assembly",
        "review",
    ):
        if getattr(state, name) is not None:
            names.append(name)
    if state.scenes:
        names.append("scenes")
    return ", ".join(names) if names else "empty"


# Register the isolated YouTube intelligence command groups.
from obify.app.cli import intelligence_commands as _intelligence_commands  # noqa: E402,F401
from obify.app.cli import market_commands as _market_commands  # noqa: E402,F401
from obify.app.cli import niche_commands as _niche_commands  # noqa: E402,F401
from obify.app.cli import market_map_commands as _market_map_commands  # noqa: E402,F401
from obify.app.cli import market_signal_commands as _market_signal_commands  # noqa: E402,F401
from obify.app.cli import market_validation_commands as _market_validation_commands  # noqa: E402,F401
from obify.app.cli import market_operations_commands as _market_operations_commands  # noqa: E402,F401
from obify.app.cli import creator_commands as _creator_commands  # noqa: E402,F401
from obify.app.cli import new_channel_commands as _new_channel_commands  # noqa: E402,F401
