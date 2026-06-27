from __future__ import annotations

import json
import re
from dataclasses import asdict, replace
from pathlib import Path
from urllib.parse import urlparse

import click
import yaml

from obify.agents import (
    AgentRegistry,
    ConfiguredCreativeDirectorAgent,
)
from obify.agents.providers import (
    AnthropicAgentProviderClient,
    AnthropicCreativeAgent,
    OpenAIAgentProviderClient,
    OpenAICreativeAgent,
)
from obify.app.production import GenerationPolicyError, load_generation_policy, load_readiness_policy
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
from obify.app.cli.root import project_settings
from obify.app.cli.root import cli
from obify.app.projects import load_project_config
from obify.domain import (
    AssetPlan,
    AssetRef,
    EpisodePlan,
    ReviewFinding,
    SceneBeat,
    ScenePlan,
    TemplateSlot,
    TimingCue,
    TimingPlan,
    VoiceoverPlan,
)
from obify.discovery import TavilyDiscoveryError, TavilyTopicDiscoveryProvider
from obify.pipeline import (
    PipelineContext,
    PipelineOrchestrator,
    PipelineRehydrationError,
    PipelineState,
    ProductionPipelineOptions,
    build_production_stages,
    execute_resume_next_stage,
    execute_resume_until_stop,
    load_resume_snapshot,
    load_state_from_plans,
    plan_resume_dry_run,
    production_stage_by_name,
    production_policy_for_options,
    resume_option_flags_for_stage,
    run_production_pipeline,
)
from obify.pipeline.stages import (
    AssetDecisionStage,
    EditorialStage,
    ImportedImageProvider,
    ImportedVideoProvider,
    PlaceholderAssetProvider,
    ProductionBriefStage,
    ResearchStage,
    ReviewStage,
    RoutedAssetProvider,
    SceneStage,
    ScriptStage,
    TemplateStage,
    TimingAlignmentError,
    TemplateReadinessError,
    VisualRepairError,
    VisualQualityError,
    ClipPlanningStage,
    TimingStage,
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
from obify.generation.providers.elevenlabs import ElevenLabsProviderError
from obify.generation.providers.elevenlabs import ElevenLabsHttpVoiceClient
from obify.generation.providers.elevenlabs_audio import ElevenLabsAudioProviderError
from obify.generation.providers.fal import FalImageProviderError
from obify.generation.providers.openai_vision import OpenAIVisionReviewError
from obify.quality.template_readiness import (
    assignment_readiness as build_template_assignment_readiness,
    build_template_readiness_report,
    recommendation_warnings as build_template_recommendation_warnings,
    slot_coverage_kind_order,
    slot_fill_source,
)
from obify.quality.acceptance import build_production_acceptance_matrix
from obify.quality.approval import build_publish_readiness_report, write_human_approval
from obify.quality.fixtures import create_publish_profile_fixtures
from obify.quality.proof import evaluate_proof_video_gate
from obify.quality.source_grounding import build_source_grounding_report
from obify.research import GPTResearcherError, GPTResearcherProvider, TavilyResearchError, TavilyResearchProvider
from obify.renderers.after_effects import AfterEffectsV2Renderer
from obify.templates.abstraction import TemplateSpec
from obify.templates.library_v2 import (
    TemplateLibraryLoadError,
    default_template_library_path,
    discover_template_library_paths,
    load_template_registry,
    register_template_spec,
)
from obify.templates.ae_import import (
    AEImportError,
    AEImportOptions,
    approve_imported_after_effects_template,
    import_after_effects_template,
)
from obify.templates.ae_v2 import AETemplateError, approve_trust, assess_security, load_package, validate_mapping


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
@click.option("--name", default=None, help="Human-readable channel name. Defaults to the channel id.")
@click.option("--force", is_flag=True, help="Overwrite scaffold files that already exist.")
@click.pass_context
def v2_init_channel_cmd(ctx: click.Context, channel_id: str, name: str | None, force: bool) -> None:
    """Create a creator-friendly channel workspace."""

    channel_slug = _clean_workspace_slug(channel_id, label="channel id")
    settings = project_settings(ctx)
    channel = settings.content_root / "channels" / channel_slug
    display_name = name or _title_from_slug(channel_slug)
    _create_channel_workspace(channel, channel_id=channel_slug, name=display_name, force=force)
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
    type=click.Choice(("ffmpeg", "after_effects", "hybrid")),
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
        raise click.ClickException(f"channel does not exist: {channel}. Run: obify init channel {channel_slug}")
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


@v2_group.group(name="templates")
def v2_templates_group() -> None:
    """Inspect template libraries."""


@v2_group.group(name="discover")
def v2_discover_group() -> None:
    """Find topic ideas before creating an episode."""


@v2_templates_group.group(name="ae")
def v2_ae_templates_group() -> None:
    """Validate and trust mapped After Effects template packages."""


@v2_ae_templates_group.command(name="validate")
@click.argument("package", type=click.Path(exists=True, file_okay=False, path_type=Path))
def v2_ae_template_validate_cmd(package: Path) -> None:
    """Validate an AE package manifest and Nexrender mapping."""
    try:
        loaded = load_package(package)
        mapping = validate_mapping(loaded)
    except AETemplateError as exc:
        raise click.ClickException(str(exc)) from exc
    if not mapping.ok:
        raise click.ClickException("; ".join(mapping.errors))
    security = assess_security(loaded)
    click.secho(f"AE package valid: {loaded.id}", fg="green")
    click.echo(f"mapping: {mapping.mapping_path}")
    click.echo(f"trust warnings: {len(security.warnings)}")


@v2_ae_templates_group.command(name="trust")
@click.argument("package", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option("--confirm-license", is_flag=True, help="Confirm you reviewed the template licence.")
def v2_ae_template_trust_cmd(package: Path, confirm_license: bool) -> None:
    """Record explicit operator trust for a downloaded AE package."""
    if not confirm_license:
        raise click.UsageError("--confirm-license is required to approve a template")
    try:
        loaded = approve_trust(package)
    except AETemplateError as exc:
        raise click.ClickException(str(exc)) from exc
    click.secho(f"AE package trusted: {loaded.id}", fg="green")


@v2_templates_group.command(name="import-ae")
@click.argument("source", type=click.Path(exists=True, path_type=Path))
@click.option("--channel", "channel_id", required=True, help="Channel id to import into.")
@click.option("--id", "template_id", default=None, help="Override the inferred template id.")
@click.option("--name", default=None, help="Override the inferred template display name.")
@click.option("--tag", "tags", multiple=True, help="Routing tag such as opener, timeline, lower-third, or documentary.")
@click.option("--force", is_flag=True, help="Replace an existing imported template package.")
@click.option("--dry-run", is_flag=True, help="Inspect the template without writing files.")
@click.option("--confirm-use", is_flag=True, help="Confirm you have rights to use this template.")
@click.option(
    "--ae-app",
    type=click.Path(exists=True, path_type=Path),
    default=None,
    help="After Effects install directory or AfterFX executable for binary .aep inspection.",
)
@click.option(
    "--ae-inspect-timeout",
    type=int,
    default=180,
    show_default=True,
    help="Seconds to wait for After Effects template inspection.",
)
@click.option("--skip-ae-inspect", is_flag=True, help="Do not launch After Effects for binary .aep inspection.")
@click.pass_context
def v2_templates_import_ae_cmd(
    ctx: click.Context,
    source: Path,
    channel_id: str,
    template_id: str | None,
    name: str | None,
    tags: tuple[str, ...],
    force: bool,
    dry_run: bool,
    confirm_use: bool,
    ae_app: Path | None,
    ae_inspect_timeout: int,
    skip_ae_inspect: bool,
) -> None:
    """Import a downloaded After Effects template zip or folder into a channel."""

    channel_slug = _clean_workspace_slug(channel_id, label="channel id")
    settings = project_settings(ctx)
    channel = settings.content_root / "channels" / channel_slug
    configured_ae_app = Path(settings.after_effects.app_exe) if settings.after_effects.app_exe else None
    ae_app_path = None if skip_ae_inspect else ae_app or configured_ae_app
    try:
        result = import_after_effects_template(
            AEImportOptions(
                source=source,
                channel_dir=channel,
                template_id=template_id,
                name=name,
                tags=tuple(tags),
                force=force,
                dry_run=dry_run,
                confirm_use=confirm_use,
                ae_app_path=ae_app_path,
                ae_inspect_timeout_sec=ae_inspect_timeout,
            )
        )
    except AEImportError as exc:
        raise click.ClickException(str(exc)) from exc

    status_color = "green" if result.status == "ready" else "yellow" if result.status == "needs_permission" else "red"
    click.secho(f"AE template import: {result.status}", fg=status_color)
    click.echo(f"template: {result.template_id}")
    click.echo(f"name: {result.name}")
    click.echo(f"package: {result.package_dir}")
    click.echo(f"library: {result.library_path}")
    click.echo(f"ae project: {result.ae_project or '-'}")
    click.echo(f"render comp: {result.entry_comp or '-'}")
    click.echo(f"inspection: {result.inspection_source}")
    click.echo(f"slots: total={result.slot_count} text={result.text_layer_count} media={result.media_layer_count}")
    click.echo(f"written: {'no' if dry_run else 'yes'}")
    for warning in result.warnings:
        click.echo(f"warning: {warning}")
    click.echo(f"next: {result.next_action}")


@v2_templates_group.command(name="approve")
@click.argument("template_id")
@click.option("--channel", "channel_id", required=True, help="Channel id that owns the imported template.")
@click.option("--confirm-use", is_flag=True, help="Confirm you have rights to use this template.")
@click.pass_context
def v2_templates_approve_cmd(ctx: click.Context, template_id: str, channel_id: str, confirm_use: bool) -> None:
    """Approve a previously imported template for production routing."""

    if not confirm_use:
        raise click.UsageError("--confirm-use is required to approve a downloaded template")
    channel_slug = _clean_workspace_slug(channel_id, label="channel id")
    channel = project_settings(ctx).content_root / "channels" / channel_slug
    try:
        result = approve_imported_after_effects_template(channel_dir=channel, template_id=template_id)
    except AEImportError as exc:
        raise click.ClickException(str(exc)) from exc
    click.secho("AE template approved: ready", fg="green")
    click.echo(f"template: {result.template_id}")
    click.echo(f"package: {result.package_dir}")
    click.echo(f"library: {result.library_path}")
    click.echo(f"slots: total={result.slot_count} text={result.text_layer_count} media={result.media_layer_count}")
    click.echo("next: obify templates list <episode-or-channel>")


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


@v2_group.group(name="research")
def v2_research_group() -> None:
    """Import and inspect source-grounding dossiers."""


@v2_acceptance_group.command(name="clean")
@click.argument("channel", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--episode-id", default="episode-004", show_default=True, help="Acceptance fixture episode directory.")
@click.option("--approve", is_flag=True, help="Record approve_with_notes after a zero-warning review.")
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
        context = PipelineContext(project_root=episode, episode_id=episode.name, settings=_v2_project_settings(episode))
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
@click.option("--provider", type=click.Choice(("openai", "anthropic", "claude")), default="openai", show_default=True)
@click.option("--model", required=True, help="Provider model for producer, story editor, scene writer, and visual director acceptance.")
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
@click.option("--with-research", is_flag=True, help="Inject a small source-grounding dossier into the agent probe.")
@click.option("--dry-run", is_flag=True, help="Validate configuration without calling the provider SDK.")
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
            else {"producer": True, "story_editor": True, "scene_writer": True, "visual_director": True}
        ),
    }
    click.echo(f"agent acceptance: provider={provider} model={model} scope={scope}")
    if dry_run:
        suffix = " with research-backed source-grounding dossier" if with_research else ""
        roles = "visual_director role" if scope == "visual" else "producer, story_editor, scene_writer, and visual_director roles"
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
    "--use-ae-renderer-shell",
    is_flag=True,
    help="Include the After Effects renderer shell when evaluating after_effects and hybrid acceptance.",
)
@click.option(
    "--target-release-bar",
    type=click.Choice(("draft", "pilot", "publish")),
    default="publish",
    show_default=True,
    help="Release bar verdict to print after the matrix.",
)
def v2_acceptance_matrix_cmd(episode: Path, use_ae_renderer_shell: bool, target_release_bar: str) -> None:
    """Evaluate draft/pilot/publish acceptance across FFmpeg, AE, and hybrid modes."""

    if not episode.exists():
        raise click.ClickException(f"acceptance episode is missing: {episode}")
    context = PipelineContext(project_root=episode, episode_id=episode.name, settings=_v2_project_settings(episode))
    try:
        state = load_state_from_plans(context)
    except PipelineRehydrationError as exc:
        raise click.ClickException(f"acceptance matrix needs persisted plans: {exc}") from exc
    matrix = build_production_acceptance_matrix(
        context,
        state,
        use_after_effects_renderer_shell=use_ae_renderer_shell,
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
    type=click.Choice(("ffmpeg", "after_effects", "hybrid")),
    default="hybrid",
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
@click.option(
    "--use-ae-renderer-shell",
    is_flag=True,
    help="Make direct After Effects matrix cases required in the dry-run release bar.",
)
def v2_acceptance_release_candidate_dry_run_cmd(
    output_dir: Path,
    fixture_name: str,
    production_mode: str,
    target_release_bar: str,
    use_ae_renderer_shell: bool,
) -> None:
    """Rehearse the release-candidate path on a deterministic fixture."""

    report = build_release_candidate_fixture_dry_run(
        output_dir,
        fixture_name=fixture_name,  # type: ignore[arg-type]
        options=ReleaseCandidateOptions(
            production_mode=production_mode,  # type: ignore[arg-type]
            target_release_bar=target_release_bar,  # type: ignore[arg-type]
            use_after_effects_renderer_shell=use_ae_renderer_shell,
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
    type=click.Choice(("ffmpeg", "after_effects", "hybrid")),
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
    "--require-template-ready",
    is_flag=True,
    help="Stop before render when template readiness is not ready.",
)
@click.option(
    "--allow-warnings",
    is_flag=True,
    help="Allow a passed automated review with warnings. Approval remains disabled in this mode.",
)
@click.option("--approve", is_flag=True, help="Record approve_with_notes after a zero-warning pilot review.")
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
    require_template_ready: bool,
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
        require_template_ready=require_template_ready,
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
    type=click.Choice(("ffmpeg", "after_effects", "hybrid")),
    default="hybrid",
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
    "--use-ae-renderer-shell",
    is_flag=True,
    help="Make direct After Effects matrix cases required in the final release bar.",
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
    use_ae_renderer_shell: bool,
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
            use_after_effects_renderer_shell=use_ae_renderer_shell,
            min_duration_sec=min_duration_sec,
            max_duration_sec=max_duration_sec,
        ),
    )
    click.secho(f"release candidate: {episode}", fg="green")
    click.echo(
        "settings: "
        f"mode={runbook['production_mode']} target={runbook['target_release_bar']} "
        f"ae_required={str(bool(runbook['use_after_effects_renderer_shell'])).lower()}"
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
    type=click.Choice(("ffmpeg", "after_effects", "hybrid")),
    default="hybrid",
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
    "--use-ae-renderer-shell",
    is_flag=True,
    help="Make direct After Effects matrix cases required in the planned release bar.",
)
@click.option("--strict", is_flag=True, help="Exit non-zero if required candidate-selection checks fail.")
def v2_pilot_select_candidate_cmd(
    episode: Path,
    production_mode: str,
    target_release_bar: str,
    use_ae_renderer_shell: bool,
    strict: bool,
) -> None:
    """Inspect a real episode before approving a live-provider release-candidate run."""

    report = build_real_channel_candidate_selection(
        episode,
        options=ReleaseCandidateOptions(
            production_mode=production_mode,  # type: ignore[arg-type]
            target_release_bar=target_release_bar,  # type: ignore[arg-type]
            use_after_effects_renderer_shell=use_ae_renderer_shell,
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
    click.echo(f"templates: {report['templates']['summary']}")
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
        run_command = next(item["command"] for item in report["runbook"]["commands"] if item["step"] == "run")
        click.echo(f"planned run: {run_command}")
        click.echo(f"planned release bar: {matrix_command}")
    if strict and report["status"] != "selected":
        raise SystemExit(1)


@v2_pilot_group.command(name="approve-live")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--production-mode",
    type=click.Choice(("ffmpeg", "after_effects", "hybrid")),
    default="hybrid",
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
    "--use-ae-renderer-shell",
    is_flag=True,
    help="Approve direct After Effects matrix cases as part of the release proof.",
)
@click.option("--approved-by", default="creator", show_default=True, help="Who approved the live provider run.")
@click.option("--note", required=True, help="Required approval note explaining the live-provider run.")
@click.option(
    "--confirm-spend",
    is_flag=True,
    help="Required acknowledgement that this may call paid providers or renderers.",
)
def v2_pilot_approve_live_cmd(
    episode: Path,
    production_mode: str,
    target_release_bar: str,
    use_ae_renderer_shell: bool,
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
                use_after_effects_renderer_shell=use_ae_renderer_shell,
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
    context = PipelineContext(project_root=episode, episode_id=episode.name, settings=_v2_project_settings(episode))
    report = evaluate_proof_video_gate(
        context,
        min_duration_sec=min_duration_sec,
        max_duration_sec=max_duration_sec,
    )
    click.secho(f"proof video: {episode.name}", fg="green" if report.passed else "red")
    click.echo(f"status: {report.status}")
    click.echo(f"duration: {report.duration_sec:.1f}s" if report.duration_sec is not None else "duration: -")
    click.echo(f"final: {report.final_output_path or '-'}")
    click.echo(f"voiceover: {_proof_metadata_status(report.metadata.get('voiceover'), key='source')}")
    click.echo(f"visual media: {_proof_visual_media_status(report.metadata.get('media'))}")
    click.echo(f"visual quality: {_proof_metadata_status(report.metadata.get('visual_quality'))}")
    click.echo(f"audio mix: {_proof_metadata_status(report.metadata.get('audio_mix'))}")
    click.echo(f"source grounding: {_proof_metadata_status(report.metadata.get('source_grounding'))}")
    click.echo(f"errors: {report.metadata.get('error_count', 0)}")
    report_path = context.manifests.write_json(context.cache.review_artifact("proof-video"), _proof_report_payload(report))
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
    type=click.Choice(("ffmpeg", "after_effects", "hybrid")),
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
@click.option("--strict", is_flag=True, help="Exit non-zero if media/planning readiness is blocked.")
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
        agents=_v2_agent_registry_for_settings(settings, project_settings(click.get_current_context())),
    )
    try:
        state = _run_production_until(context, options=options, stop_after=stop_after)
    except (TimingAlignmentError, TemplateReadinessError, VisualQualityError, VisualRepairError) as exc:
        raise click.ClickException(str(exc)) from exc

    report = _proof_assembly_dry_run_payload(
        context=context,
        state=state,
        stop_after=stop_after,
        production_mode=production_mode,
        inherit_media=inherit_media,
    )
    report_path = context.manifests.write_json(context.cache.review_artifact("proof-assembly-dry-run"), report)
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
        asset for asset in (state.assets.assets if state.assets is not None else ()) if asset.kind in {"image", "video"}
    )
    imported_count = sum(1 for asset in visual_assets if asset.metadata.get("imported") is True)
    cached_count = sum(1 for asset in visual_assets if asset.metadata.get("cached") is True)
    placeholder_count = sum(1 for asset in visual_assets if asset.metadata.get("placeholder") is True)
    return {
        "visual_asset_count": len(visual_assets),
        "real_visual_asset_count": len(visual_assets) - placeholder_count,
        "placeholder_visual_asset_count": placeholder_count,
        "imported_visual_asset_count": imported_count,
        "cached_visual_asset_count": cached_count,
    }


def _dry_run_asset_decision_summary(state: PipelineState) -> dict:
    all_decisions = state.asset_decisions.decisions if state.asset_decisions is not None else ()
    decisions = tuple(decision for decision in all_decisions if decision.asset_kind in {"image", "video"})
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
        issues.append(f"{media['placeholder_visual_asset_count']} placeholder visual asset(s) remain.")
    return tuple(issues)


@v2_group.command(name="plan")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--title", default=None, help="Episode title. Defaults to the episode directory name.")
@click.option("--prompt", default=None, help="Source/editorial prompt for the episode.")
@click.option(
    "--prompt-file",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="Read the source/editorial prompt from a text file.",
)
@click.option(
    "--production-mode",
    type=click.Choice(("ffmpeg", "after_effects", "hybrid")),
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
        stop_after="plan_quality",
        execute_nexrender=False,
    )
    click.secho(f"Planning: {episode.name}", fg="green")
    click.echo(f"production mode: {context.settings['production_mode']}")
    result = _run_guided_until(context, options=options, stop_after="plan_quality", label="plan")
    plan_quality = result.artifacts.get("plan_quality", {})
    click.echo(f"status: planned")
    click.echo(f"script segments: {len(result.script.segments) if result.script else 0}")
    click.echo(f"scenes: {len(result.scenes)}")
    _print_plan_quality_command_summary(plan_quality)
    if plan_quality.get("status") == "approved":
        click.echo(f"next: obify prepare {episode}")
    else:
        click.echo(f"next: review {context.cache.plan_artifact('plan-quality')}")


@v2_group.command(name="prepare")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--production-mode",
    type=click.Choice(("ffmpeg", "after_effects", "hybrid")),
    default=None,
    help="Renderer policy mode. Defaults to episode/channel config, then ffmpeg.",
)
@click.pass_context
def v2_prepare_cmd(ctx: click.Context, episode: Path, production_mode: str | None) -> None:
    """Prepare production: voice timing, visuals, sound, assets, and templates."""

    context, options = _guided_pipeline_context_and_options(
        ctx,
        episode,
        production_mode=production_mode,
        execute_render=False,
        require_rendered_assembly=False,
        include_review=False,
        stop_after="template_timing",
        execute_nexrender=False,
    )
    click.secho(f"Preparing: {episode.name}", fg="green")
    click.echo(f"production mode: {context.settings['production_mode']}")
    result = _run_guided_until(context, options=options, stop_after="template_timing", label="prepare")
    asset_count = len(result.assets.assets) if result.assets else 0
    assignment_count = len(result.templates.assignments) if result.templates else 0
    click.echo("status: prepared")
    click.echo(f"voiceover: {result.timing.voiceover.provider if result.timing and result.timing.voiceover else '-'}")
    click.echo(f"timed duration: {result.timing.duration_sec:.1f}s" if result.timing else "timed duration: -")
    click.echo(f"assets: {asset_count}")
    click.echo(f"template assignments: {assignment_count}")
    click.echo(f"next: obify render {episode}")


@v2_group.command(name="render")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--production-mode",
    type=click.Choice(("ffmpeg", "after_effects", "hybrid")),
    default=None,
    help="Renderer policy mode. Defaults to episode/channel config, then ffmpeg.",
)
@click.option(
    "--execute-nexrender",
    is_flag=True,
    help="Allow After Effects scenes to execute through the local Nexrender CLI.",
)
@click.pass_context
def v2_render_cmd(ctx: click.Context, episode: Path, production_mode: str | None, execute_nexrender: bool) -> None:
    """Render the video: render jobs, assembly, and audio mix."""

    context, options = _guided_pipeline_context_and_options(
        ctx,
        episode,
        production_mode=production_mode,
        execute_render=True,
        require_rendered_assembly=True,
        include_review=False,
        stop_after="audio_mix",
        execute_nexrender=execute_nexrender,
    )
    click.secho(f"Rendering: {episode.name}", fg="green")
    click.echo(f"production mode: {context.settings['production_mode']}")
    result = _run_guided_until(context, options=options, stop_after="audio_mix", label="render")
    final_output = result.assembly.output_path if result.assembly else None
    click.echo("status: rendered")
    click.echo(f"final video: {final_output or '-'}")
    click.echo(f"segments: {len(result.assembly.segment_paths) if result.assembly else 0}")
    click.echo(f"audio mix: {result.assembly.metadata.get('audio_mix_status', '-') if result.assembly else '-'}")
    click.echo(f"next: obify review {episode}")


@v2_group.command(name="produce")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--title", default=None, help="Episode title. Defaults to the episode directory name.")
@click.option("--prompt", default=None, help="Source/editorial prompt for the episode.")
@click.option(
    "--prompt-file",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="Read the source/editorial prompt from a text file.",
)
@click.option(
    "--production-mode",
    type=click.Choice(("ffmpeg", "after_effects", "hybrid")),
    default=None,
    help="Renderer policy mode. Defaults to episode/channel config, then ffmpeg.",
)
@click.option(
    "--execute-nexrender",
    is_flag=True,
    help="Allow After Effects scenes to execute through the local Nexrender CLI.",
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
    execute_nexrender: bool,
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
    media_ready_required = _requires_media_ready(settings, cli_required=False) or readiness_policy.require_media_ready
    if media_ready_required:
        media_context, _sources, payload, report_path = _inspect_media_sources(episode, settings=settings)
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
        require_template_ready=_requires_template_ready(settings, cli_required=False)
        or readiness_policy.require_template_ready,
        include_review=True,
        research_provider=_v2_research_provider_for_settings(settings, system_settings),
        asset_provider=_v2_asset_provider_for_settings(settings, system_settings),
        voiceover_provider=_v2_voiceover_provider_for_settings(settings, system_settings),
        visual_quality_reviewer=_v2_visual_quality_reviewer_for_settings(settings, system_settings, episode),
        visual_quality_enabled=_v2_visual_quality_enabled(settings),
        require_visual_quality_review=_v2_visual_quality_enforced(settings)
        or readiness_policy.require_visual_quality_review,
        enforce_quality_reviewer=readiness_policy.enforce_quality_reviewer,
        readiness_policy=readiness_policy,
        visual_repair_max_attempts=repair_attempts or max(2, _v2_visual_repair_max_attempts(settings)),
        agents=_v2_agent_registry_for_settings(settings, system_settings),
        renderers=_v2_renderers_for_cli(ctx, execute_nexrender=execute_nexrender),
        use_after_effects_renderer_shell=execute_nexrender,
        execute_after_effects_renderer=execute_nexrender,
    )
    try:
        result = run_production_pipeline(context, options=options)
    except TemplateReadinessError as exc:
        click.secho(f"produce failed: {exc}", fg="red")
        _print_template_readiness_summary(context)
        _print_template_readiness_failure_fixes(exc.report)
        raise SystemExit(1) from exc
    except (VisualQualityError, VisualRepairError) as exc:
        click.secho(f"produce blocked by visual quality: {exc}", fg="red")
        click.echo("Obify could not complete the automatic visual repair loop. Inspect visual-quality-plan.json.")
        raise SystemExit(1) from exc
    except TimingAlignmentError as exc:
        click.secho(f"produce blocked by voiceover timing: {exc}", fg="red")
        click.echo("Voiceover timing must be aligned before render. Inspect voiceover-alignment.json.")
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
        f"copy_repairs={repairs['copy_repair_count']} "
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
    click.secho(f"Reviewing: {episode.name}", fg="green")
    try:
        state = load_state_from_plans(context)
    except PipelineRehydrationError as exc:
        raise click.ClickException(f"review requires existing plans. Run `obify render {episode}` first. {exc}") from exc
    readiness_policy = load_readiness_policy(settings)
    result = PipelineOrchestrator(
        [
            ReviewStage(
                agents=_v2_agent_registry_for_settings(settings, project_settings(ctx)),
                enforce_quality_reviewer=readiness_policy.enforce_quality_reviewer,
            )
        ]
    ).run(context, state)
    review = result.review
    click.echo(f"status: {('passed' if review and review.passed else 'needs_attention')}")
    click.echo(f"review: {review.summary if review else '-'}")
    actions_payload = build_creator_review_actions(episode)
    click.echo(f"final video: {actions_payload.get('final_output_path') or '-'}")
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
    click.secho(f"research: {episode.name}", fg="green" if summary["ready_for_source_grounding"] else "yellow")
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
@click.option("--search-depth", type=click.Choice(("basic", "advanced")), default="advanced", show_default=True)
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
    click.secho(f"research normalized: {episode.name}", fg="green" if summary["ready_for_source_grounding"] else "yellow")
    _print_research_summary(summary)
    click.echo(f"path: {summary['path']}")
    if summary["ready_for_source_grounding"]:
        click.echo("next: obify produce <episode>")
    else:
        click.echo("next: add stronger source notes/claims, then run obify research normalize <episode> again")


@v2_research_group.command(name="deep")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--query", default=None, help="Override the deep research query.")
@click.option("--report-type", default="deep", show_default=True)
@click.option("--tone", default=None, help="Optional GPT Researcher report tone.")
@click.option("--timeout-sec", type=click.IntRange(30, 3600), default=None, help="Optional deep research timeout.")
@click.option("--deep-research-breadth", type=click.IntRange(1, 12), default=None, help="Override GPT Researcher deep research breadth.")
@click.option("--deep-research-depth", type=click.IntRange(1, 5), default=None, help="Override GPT Researcher deep research depth.")
@click.option("--deep-research-concurrency", type=click.IntRange(1, 8), default=None, help="Override GPT Researcher deep research concurrency.")
@click.option("--total-words", type=click.IntRange(500, 10000), default=None, help="Override GPT Researcher target report length.")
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
    research_settings = settings.get("research") if isinstance(settings.get("research"), dict) else {}
    model_settings = _model_policy_settings(settings)
    model_research_settings = _model_research_settings(model_settings)
    research_sources = research_settings.get("sources") if isinstance(research_settings.get("sources"), dict) else {}
    research_limits = research_settings.get("limits") if isinstance(research_settings.get("limits"), dict) else {}
    configured_tone = _string_or_none(research_settings.get("tone"))
    configured_custom_prompt = _string_or_none(research_settings.get("custom_prompt"))
    configured_timeout = _bounded_int_setting(research_limits, "timeout_sec", minimum=30, maximum=3600) or _bounded_int_setting(
        research_settings, "timeout_sec", minimum=30, maximum=3600
    )
    configured_complement = _bool_or_none(research_sources.get("complement_seed_urls"))
    if configured_complement is None:
        configured_complement = _bool_or_none(research_settings.get("complement_source_urls"))
    provider = GPTResearcherProvider(
        query=query,
        report_type=report_type,
        tone=tone or configured_tone,
        source_urls=_string_tuple(research_sources.get("seed_urls") or research_settings.get("source_urls")),
        document_urls=_string_tuple(research_sources.get("documents") or research_settings.get("document_urls")),
        query_domains=_string_tuple(research_sources.get("trusted_domains") or research_settings.get("query_domains")),
        complement_source_urls=False if complement_source_urls is False else (configured_complement if configured_complement is not None else True),
        custom_prompt=configured_custom_prompt,
        profile=_string_or_none(research_settings.get("profile")),
        freshness=_string_or_none(research_settings.get("freshness")),
        timeout_sec=timeout_sec or configured_timeout,
        deep_research_breadth=deep_research_breadth
        or _bounded_int_setting(research_settings, "deep_research_breadth", minimum=1, maximum=12),
        deep_research_depth=deep_research_depth
        or _bounded_int_setting(research_settings, "deep_research_depth", minimum=1, maximum=5),
        deep_research_concurrency=deep_research_concurrency
        or _bounded_int_setting(research_settings, "deep_research_concurrency", minimum=1, maximum=8),
        total_words=total_words or _bounded_int_setting(research_settings, "total_words", minimum=500, maximum=10000),
        max_iterations=_bounded_int_setting(research_limits, "max_iterations", minimum=1, maximum=20),
        max_results_per_query=_bounded_int_setting(research_limits, "max_results_per_query", minimum=1, maximum=25),
        scanner_model=_configured_model_name(model_settings, model_research_settings, "scanner", legacy_key="scanner_model"),
        reasoning_model=_configured_model_name(model_settings, model_research_settings, "reasoning", legacy_key="reasoning_model"),
        synthesis_model=_configured_model_name(model_settings, model_research_settings, "synthesis", legacy_key="synthesis_model"),
        embedding_model=_configured_model_name(model_settings, model_research_settings, "embedding", legacy_key="embedding_model"),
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


@v2_discover_group.command(name="ideas")
@click.argument("channel_id")
@click.option("--prompt", required=True, help="What kind of video ideas should Obify search for?")
@click.option("--max-results", type=click.IntRange(1, 20), default=None, help="Override discovery.max_results.")
@click.option("--search-depth", type=click.Choice(("basic", "advanced")), default=None, help="Override discovery.search_depth.")
@click.pass_context
def v2_discover_ideas_cmd(
    ctx: click.Context,
    channel_id: str,
    prompt: str,
    max_results: int | None,
    search_depth: str | None,
) -> None:
    """Discover candidate episode ideas for a channel."""

    channel_slug = _clean_workspace_slug(channel_id, label="channel id")
    channel = project_settings(ctx).content_root / "channels" / channel_slug
    if not channel.exists():
        raise click.ClickException(f"channel does not exist: {channel}. Run: obify init channel {channel_slug}")
    channel_config = load_project_config(channel / "videos" / "__discovery__").channel_config
    discovery = channel_config.get("discovery") if isinstance(channel_config.get("discovery"), dict) else {}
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
        search_query = _build_discovery_search_query(prompt=prompt, channel_config=channel_config, discovery=discovery)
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


@v2_discover_group.command(name="use")
@click.argument("channel_id")
@click.argument("idea_number", type=click.IntRange(1, 20))
@click.option("--episode", "episode_id", required=True, help="Episode id to create from the selected idea.")
@click.option("--force", is_flag=True, help="Overwrite episode scaffold files that already exist.")
@click.pass_context
def v2_discover_use_cmd(ctx: click.Context, channel_id: str, idea_number: int, episode_id: str, force: bool) -> None:
    """Create an episode from a previously discovered idea."""

    channel_slug = _clean_workspace_slug(channel_id, label="channel id")
    episode_slug = _clean_workspace_slug(episode_id, label="episode id")
    channel = project_settings(ctx).content_root / "channels" / channel_slug
    if not channel.exists():
        raise click.ClickException(f"channel does not exist: {channel}. Run: obify init channel {channel_slug}")
    ideas = _read_discovery_ideas(channel)
    if idea_number > len(ideas):
        raise click.ClickException(f"idea {idea_number} is not available; run `obify discover ideas {channel_slug}` first")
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
    click.echo(f"next: obify plan {episode}")


@v2_group.command(name="approve")
@click.argument("episode", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option(
    "--decision",
    type=click.Choice(("approve", "approve_with_notes", "revision_requested")),
    required=True,
)
@click.option("--note", default=None, help="Required for approval with notes or a revision request.")
def v2_approve_cmd(episode: Path, decision: str, note: str | None) -> None:
    """Record the human publishability decision for an assembled episode."""
    context = PipelineContext(project_root=episode, episode_id=episode.name, settings=_v2_project_settings(episode))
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
@click.option("--title", default=None, help="Episode title. Defaults to the episode directory name.")
@click.option("--prompt", default=None, help="Source/editorial prompt for the episode.")
@click.option(
    "--prompt-file",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="Read the source/editorial prompt from a text file.",
)
@click.option("--execute-render", is_flag=True, help="Execute render jobs using the default FFmpeg renderer.")
@click.option(
    "--production-mode",
    type=click.Choice(("ffmpeg", "after_effects", "hybrid")),
    default="ffmpeg",
    show_default=True,
    help="Renderer policy mode for template routing and render planning.",
)
@click.option(
    "--require-rendered-assembly",
    is_flag=True,
    help="Only include rendered segment jobs in the assembly plan.",
)
@click.option(
    "--require-template-ready",
    is_flag=True,
    help="Stop before render when the template readiness contract is not ready.",
)
@click.option(
    "--use-ae-renderer-shell",
    is_flag=True,
    help="Register the After Effects renderer shell for explicit AE handoff testing.",
)
@click.option(
    "--execute-nexrender",
    is_flag=True,
    help="Allow the After Effects renderer shell to execute the local Nexrender CLI.",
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
            "editorial",
            "script",
            "scene",
            "voiceover",
            "timing",
            "clip_planning",
            "template_direction",
            "visual",
            "character_reference",
            "continuity",
            "sound",
            "asset_decisions",
            "assets",
            "visual_quality",
            "visual_repair",
            "template",
            "template_readiness",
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
    require_template_ready: bool,
    use_ae_renderer_shell: bool,
    execute_nexrender: bool,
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
        require_template_ready=_requires_template_ready(settings, cli_required=require_template_ready),
        include_review=not skip_review,
        asset_provider=_v2_asset_provider_for_settings(settings, system_settings),
        voiceover_provider=_v2_voiceover_provider_for_settings(
            settings,
            system_settings,
            require_configured=_stop_after_reaches_stage(stop_after, "voiceover"),
        ),
        visual_quality_reviewer=_v2_visual_quality_reviewer_for_settings(settings, system_settings, episode),
        visual_quality_enabled=_v2_visual_quality_enabled(settings),
        require_visual_quality_review=_v2_visual_quality_enforced(settings),
        visual_repair_max_attempts=_v2_visual_repair_max_attempts(settings),
        agents=_v2_agent_registry_for_settings(settings, system_settings),
        renderers=_v2_renderers_for_cli(ctx, execute_nexrender=execute_nexrender),
        use_after_effects_renderer_shell=use_ae_renderer_shell or execute_nexrender,
        execute_after_effects_renderer=execute_nexrender,
    )
    try:
        if stop_after is None:
            result = run_production_pipeline(context, options=options)
        else:
            result = _run_production_until(context, options=options, stop_after=stop_after)
    except TemplateReadinessError as exc:
        click.secho(f"run failed: {exc}", fg="red")
        _print_template_readiness_summary(context)
        _print_template_readiness_failure_fixes(exc.report)
        raise SystemExit(1) from exc
    except (VisualQualityError, VisualRepairError) as exc:
        click.secho(f"run blocked by visual quality: {exc}", fg="red")
        click.echo("resume after the reviewer is available, or inspect cache/plans/visual-quality-plan.json.")
        raise SystemExit(1) from exc
    except TimingAlignmentError as exc:
        click.secho(f"run blocked by voiceover timing: {exc}", fg="red")
        click.echo("inspect cache/plans/voiceover-alignment.json and cache/plans/timing-plan.json before rendering.")
        raise SystemExit(1) from exc
    except (
        ElevenLabsProviderError,
        ElevenLabsAudioProviderError,
        FalImageProviderError,
        OpenAIVisionReviewError,
    ) as exc:
        click.secho(f"run failed by provider: {exc}", fg="red")
        click.echo("retry the run after the provider recovers, or inspect the latest cache/pipeline stage.")
        raise SystemExit(1) from exc

    click.secho(f"Obify complete: {episode.name}", fg="green")
    click.echo(
        "pipeline: research -> production_brief -> editorial -> script -> scene -> voiceover_direction -> voiceover -> timing -> clip_planning -> template_direction -> visual -> character_reference -> continuity -> sound "
        "-> asset_decisions -> assets -> visual_quality -> template -> template_readiness -> render -> assembly -> audio_mix"
    )
    click.echo(f"production mode: {production_mode}")
    if use_ae_renderer_shell or execute_nexrender:
        click.echo(f"nexrender execution: {'enabled' if execute_nexrender else 'handoff'}")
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
        click.echo(f"render jobs: {len(result.render.jobs)} ({result.render.metadata.get('execution', 'unknown')})")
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
        raise click.BadParameter(f"{label} can contain letters, numbers, dots, underscores, and hyphens")
    return slug


def _title_from_slug(slug: str) -> str:
    return " ".join(part for part in re.split(r"[-_.]+", slug) if part).title() or slug


def _create_channel_workspace(channel: Path, *, channel_id: str, name: str, force: bool) -> None:
    _ensure_directories(
        channel,
        channel / "assets" / "stills",
        channel / "assets" / "video",
        channel / "assets" / "music",
        channel / "assets" / "sfx",
        channel / "templates",
        channel / "videos",
    )
    _write_channel_yaml_if_missing(
        channel / "channel.yaml",
        _channel_config(channel_id=channel_id, name=name),
        force=force,
    )
    _write_yaml_if_missing(
        channel / "templates" / "template.library.yaml",
        {"templates": []},
        force=force,
    )
    _write_text_if_missing(channel / "README.md", _channel_readme(channel_id=channel_id, name=name), force=force)
    _write_text_if_missing(channel / "assets" / "README.md", _assets_readme(scope="channel"), force=force)
    _write_text_if_missing(channel / "templates" / "README.md", _templates_readme(), force=force)
    _write_text_if_missing(channel / "videos" / "README.md", _videos_readme(channel_id=channel_id), force=force)


def _create_episode_workspace(
    episode: Path,
    *,
    channel_id: str,
    episode_id: str,
    title: str,
    prompt: str | None,
    production_mode: str,
    force: bool,
) -> None:
    _ensure_directories(
        episode,
        episode / "assets" / "stills",
        episode / "assets" / "video",
        episode / "assets" / "music",
        episode / "assets" / "sfx",
        episode / "templates",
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
        ),
        force=force,
    )
    _write_yaml_if_missing(
        episode / "templates" / "template.library.yaml",
        {"templates": []},
        force=force,
    )
    _write_text_if_missing(episode / "input.md", _episode_input_markdown(title=title, source_text=prompt), force=force)
    _write_text_if_missing(
        episode / "README.md",
        _episode_readme(channel_id=channel_id, episode_id=episode_id, title=title),
        force=force,
    )
    _write_text_if_missing(episode / "assets" / "README.md", _assets_readme(scope="episode"), force=force)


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
    research_models = models.get("research") if isinstance(models.get("research"), dict) else {}
    discovery = data.get("discovery") if isinstance(data.get("discovery"), dict) else {}
    research = data.get("research") if isinstance(data.get("research"), dict) else {}
    research_sources = research.get("sources") if isinstance(research.get("sources"), dict) else {}
    research_limits = research.get("limits") if isinstance(research.get("limits"), dict) else {}
    inputs = data.get("inputs") if isinstance(data.get("inputs"), dict) else {}
    media_library = data.get("media_library") if isinstance(data.get("media_library"), dict) else {}
    clip_planning = data.get("clip_planning") if isinstance(data.get("clip_planning"), dict) else {}
    voiceover = data.get("voiceover") if isinstance(data.get("voiceover"), dict) else {}
    voiceover_chunking = voiceover.get("chunking") if isinstance(voiceover.get("chunking"), dict) else {}
    voiceover_performance = voiceover.get("performance") if isinstance(voiceover.get("performance"), dict) else {}
    voiceover_assembly = voiceover.get("assembly") if isinstance(voiceover.get("assembly"), dict) else {}
    agents = data.get("agents") if isinstance(data.get("agents"), dict) else {}
    roles = agents.get("roles") if isinstance(agents.get("roles"), dict) else {}
    generation = data.get("generation") if isinstance(data.get("generation"), dict) else {}
    image = generation.get("image") if isinstance(generation.get("image"), dict) else {}
    voice = generation.get("voice") if isinstance(generation.get("voice"), dict) else {}
    music = generation.get("music") if isinstance(generation.get("music"), dict) else {}
    sfx = generation.get("sfx") if isinstance(generation.get("sfx"), dict) else {}
    quality = data.get("quality") if isinstance(data.get("quality"), dict) else {}
    visual_quality = quality.get("visual") if isinstance(quality.get("visual"), dict) else {}
    readiness = data.get("readiness") if isinstance(data.get("readiness"), dict) else {}
    stage_cache = data.get("stage_cache") if isinstance(data.get("stage_cache"), dict) else {}
    return f"""# ============================================================
# Channel Identity
# ============================================================

channel_id: {_yaml_value(data.get("channel_id"))}
name: {_yaml_value(data.get("name"))}
language: {_yaml_value(data.get("language", "en"))}
audience: {_yaml_value(data.get("audience"))}
tone: {_yaml_value(data.get("tone"))}
format: {_yaml_value(data.get("format"))} # documentary explainer | news explainer | history documentary | story documentary
visual_style: {_yaml_value(data.get("visual_style"))}

# ============================================================
# Production
# ============================================================

production_mode: {_yaml_value(data.get("production_mode"))} # ffmpeg | after_effects | hybrid
template_strategy: {_yaml_value(data.get("template_strategy"))}

# ============================================================
# Creative Models
# ============================================================

models:
  default_provider: {_yaml_value(models.get("default_provider"))} # openai | anthropic
  creative:
    model: {_yaml_value(creative.get("model"))}
    temperature: {_yaml_value(creative.get("temperature"))}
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
  roles:
    producer: {_yaml_value(roles.get("producer"))}
    story_editor: {_yaml_value(roles.get("story_editor"))}
    scene_writer: {_yaml_value(roles.get("scene_writer"))}
    creative_director: {_yaml_value(roles.get("creative_director"))}
    visual_director: {_yaml_value(roles.get("visual_director"))}
    sound_director: {_yaml_value(roles.get("sound_director"))}
    copy_director: {_yaml_value(roles.get("copy_director"))}
    quality_reviewer: {_yaml_value(roles.get("quality_reviewer"))}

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
  performance:
    style: {_yaml_value(voiceover_performance.get("style"))} # cinematic_documentary | news | intimate_story | dramatic_history
    pace: {_yaml_value(voiceover_performance.get("pace"))} # slow | measured | conversational | urgent
    emotion_level: {_yaml_value(voiceover_performance.get("emotion_level"))} # restrained | natural | expressive
    tag_density: {_yaml_value(voiceover_performance.get("tag_density"))} # none | low | medium
  assembly:
    stitch_master: {_yaml_value(voiceover_assembly.get("stitch_master"))}
    pause_between_chunks_sec: {_yaml_value(voiceover_assembly.get("pause_between_chunks_sec"))}
    loudness_lufs: {_yaml_value(voiceover_assembly.get("loudness_lufs"))}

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
  visual:
    enabled: {_yaml_value(visual_quality.get("enabled"))}
    provider: {_yaml_value(visual_quality.get("provider"))} # openai | none
    model: {_yaml_value(visual_quality.get("model"))}
    enforce: {_yaml_value(visual_quality.get("enforce"))}
    max_repair_attempts: {_yaml_value(visual_quality.get("max_repair_attempts"))}

readiness:
  profile: {_yaml_value(readiness.get("profile"))} # draft | pilot | publish

stage_cache:
  enabled: {_yaml_value(stage_cache.get("enabled"))}
"""


def _episode_yaml_template(data: dict) -> str:
    research = data.get("research") if isinstance(data.get("research"), dict) else {}
    inputs = data.get("inputs") if isinstance(data.get("inputs"), dict) else {}
    media_library = data.get("media_library") if isinstance(data.get("media_library"), dict) else {}
    clip_planning = data.get("clip_planning") if isinstance(data.get("clip_planning"), dict) else {}
    characters = data.get("characters") if isinstance(data.get("characters"), dict) else {}
    generation = data.get("generation") if isinstance(data.get("generation"), dict) else {}
    image = generation.get("image") if isinstance(generation.get("image"), dict) else {}
    voice = generation.get("voice") if isinstance(generation.get("voice"), dict) else {}
    music = generation.get("music") if isinstance(generation.get("music"), dict) else {}
    sfx = generation.get("sfx") if isinstance(generation.get("sfx"), dict) else {}
    quality = data.get("quality") if isinstance(data.get("quality"), dict) else {}
    visual_quality = quality.get("visual") if isinstance(quality.get("visual"), dict) else {}
    readiness = data.get("readiness") if isinstance(data.get("readiness"), dict) else {}
    stage_cache = data.get("stage_cache") if isinstance(data.get("stage_cache"), dict) else {}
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

production_mode: {_yaml_value(data.get("production_mode"))} # ffmpeg | after_effects | hybrid
target_duration_sec: {_yaml_value(data.get("target_duration_sec"))}
research_need: {_yaml_value(data.get("research_need"))} # auto | always | never
format: {_yaml_value(data.get("format"))} # documentary explainer | news explainer | history documentary | story documentary
visual_style: {_yaml_value(data.get("visual_style"))}
template_strategy: {_yaml_value(data.get("template_strategy"))}

# ============================================================
# Research Overrides
# ============================================================

research:
  query: {_yaml_value(research.get("query"))}
  missing_policy: {_yaml_value(research.get("missing_policy"))} # inherit | placeholder | block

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

characters:
  characters: {_yaml_value(characters.get("characters", []))}

# ============================================================
# Generation Overrides
# ============================================================

generation:
  image:
    enabled: {_yaml_value(image.get("enabled"))}
    provider: {_yaml_value(image.get("provider"))} # fal | none
    model: {_yaml_value(image.get("model"))}
    reference_model: {_yaml_value(image.get("reference_model"))}
    reference_argument: {_yaml_value(image.get("reference_argument"))} # image_urls | image_url
    reference_mode: {_yaml_value(image.get("reference_mode"))} # list | single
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
  visual:
    enabled: {_yaml_value(visual_quality.get("enabled"))}
    enforce: {_yaml_value(visual_quality.get("enforce"))}
    max_repair_attempts: {_yaml_value(visual_quality.get("max_repair_attempts"))}

readiness:
  profile: {_yaml_value(readiness.get("profile"))} # draft | pilot | publish

stage_cache:
  enabled: {_yaml_value(stage_cache.get("enabled"))}
"""


def _yaml_value(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, (list, tuple, dict)):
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
    path.write_text(json.dumps(asdict(result), indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def _build_discovery_search_query(*, prompt: str, channel_config: dict, discovery: dict) -> str:
    template = _string_or_none(discovery.get("idea_prompt_template"))
    values = {
        "prompt": prompt.strip(),
        "format": _string_or_none(channel_config.get("format")) or "video",
        "audience": _string_or_none(channel_config.get("audience")) or "general viewers",
        "tone": _string_or_none(channel_config.get("tone")) or "clear and engaging",
        "channel_name": _string_or_none(channel_config.get("name")) or _string_or_none(channel_config.get("channel_id")) or "this channel",
        "visual_style": _string_or_none(channel_config.get("visual_style")) or "",
    }
    if template:
        try:
            return template.format(**values).strip()
        except KeyError as exc:
            raise click.ClickException(f"discovery.idea_prompt_template contains unknown field: {exc.args[0]}") from exc
    return (
        "Find strong YouTube video topic ideas for a channel.\n"
        f"Channel: {values['channel_name']}\n"
        f"Format: {values['format']}\n"
        f"Audience: {values['audience']}\n"
        f"Tone: {values['tone']}\n"
        f"Visual style: {values['visual_style']}\n"
        f"User prompt: {values['prompt']}\n"
        "Prioritize topics with clear viewer curiosity, source potential, strong visual possibilities, and a specific episode angle."
    ).strip()


def _read_discovery_ideas(channel: Path) -> list[dict]:
    path = channel / "cache" / "discovery" / "ideas.json"
    if not path.exists():
        raise click.ClickException(f"no discovery ideas found at {path}. Run `obify discover ideas {channel.name}` first")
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


def _channel_config(*, channel_id: str, name: str) -> dict:
    return {
        "channel_id": channel_id,
        "name": name,
        "language": "en",
        "tone": "cinematic documentary",
        "audience": "viewers looking for clear explanations and strong storytelling",
        "format": "documentary explainer",
        "visual_style": "cinematic documentary, realistic, high contrast, no readable text in generated images",
        "template_strategy": "use templates when they improve the scene; fall back to ffmpeg when timing or fit is better",
        "production_mode": "ffmpeg",
        "models": {
            "default_provider": "openai",
            "creative": {
                "model": "gpt-4.1",
                "temperature": 0.3,
            },
            "research": {
                "scanner": "gpt-4.0-mini",
                "reasoning": "gpt-4.0",
                "synthesis": "gpt-4.0",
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
                "timeout_sec": 600,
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
        "voiceover": {
            "mode": "chunked",
            "chunking": {
                "min_duration_sec": 25,
                "target_duration_sec": 60,
                "max_duration_sec": 90,
                "split_on": "sequence",
                "merge_short_scenes": True,
            },
            "performance": {
                "style": "cinematic_documentary",
                "pace": "measured",
                "emotion_level": "restrained",
                "tag_density": "low",
            },
            "assembly": {
                "stitch_master": True,
                "pause_between_chunks_sec": 0.35,
                "loudness_lufs": -16,
            },
        },
        "readiness": {
            "profile": "draft",
        },
        "agents": {
            "enabled": True,
            "roles": {
                "producer": True,
                "story_editor": True,
                "scene_writer": True,
                "creative_director": True,
                "visual_director": True,
                "sound_director": True,
                "copy_director": True,
                "quality_reviewer": False,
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
            "visual": {
                "enabled": False,
                "provider": "openai",
                "model": "gpt-4.1",
                "enforce": False,
                "max_repair_attempts": 1,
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
) -> dict:
    return {
        "channel_id": channel_id,
        "episode_id": episode_id,
        "title": title,
        "source_file": "input.md",
        "production_mode": production_mode,
        "target_duration_sec": 480,
        "research_need": "auto",
        "format": "documentary explainer",
        "visual_style": "inherit",
        "template_strategy": "inherit",
        "research": {
            "query": None,
            "missing_policy": "placeholder",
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
        "characters": {
            "characters": [],
        },
        "generation": {
            "image": {
                "enabled": True,
                "provider": "fal",
                "model": "openai/gpt-image-2",
                "reference_model": "openai/gpt-image-2/edit",
                "reference_argument": "image_urls",
                "reference_mode": "list",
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
            "visual": {
                "enabled": False,
                "enforce": False,
                "max_repair_attempts": 1,
            },
        },
        "readiness": {
            "profile": "draft",
        },
        "stage_cache": {
            "enabled": True,
        },
    }


def _channel_readme(*, channel_id: str, name: str) -> str:
    return f"""# {name}

Welcome to your Obify channel workspace.

Think of this folder as your video studio. It stores your channel settings, reusable media, reusable templates, and every video episode you create.

## The Simple Idea

You give Obify an idea.

Obify turns it into a planned video with script, voice, timing, visuals, templates, audio, render output, and review checks.

You watch the final draft.

You approve it or ask Obify to revise it.

## Where Things Go

```text
channel.yaml      Your channel defaults
assets/           Reusable images, clips, music, and sound effects
templates/        Reusable video templates
videos/           Your episodes
```

Use `assets/` for files you may want to reuse across many videos. Use each episode's own `assets/` folder for files that belong to one video only.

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
obify discover ideas {channel_id} --prompt "strange forgotten historical events"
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

Use `obify.yaml` for settings such as duration, research depth, renderer mode, visual style, and generation options.

Example:

```yaml
title: The Hidden Cost
source_file: input.md
target_duration_sec: 480
production_mode: ffmpeg
research_need: standard
```

Common values:

```text
research_need:
  auto      Default. Let Obify infer research need from the idea, format, and Producer plan.
  none      Use for fiction, opinion, simple announcements, or videos that do not need source checking.
  quick     Use when the video needs light fact checking or a few supporting sources.
  standard  Use for documentary, news, history, explainer, biography, or factual analysis.
  deep      Use for investigative, complex, high-stakes, or heavily sourced videos.

production_mode:
  ffmpeg         Use for the normal reliable video pipeline.
  hybrid         Use when Obify can mix normal rendering with After Effects templates.
  after_effects  Use only when the episode must render through mapped and trusted After Effects templates.

readiness.profile:
  draft    Use while developing and testing.
  pilot    Use when testing a real channel workflow.
  publish  Use when preparing work for final approval.

clip_planning:
  max_clip_duration_sec  Longest preferred visual clip before Obify splits a scene into more visual beats.
  min_clip_duration_sec  Shortest preferred visual clip when Obify plans visual pacing.

format:
  Use plain words for the video shape, such as documentary explainer, news brief, cinematic story, or listicle.

visual_style:
  Describe the look Obify should maintain across the channel or episode.

template_strategy:
  Tell Obify how strongly to use templates versus the normal FFmpeg path.

characters:
  Add recurring character ids here when a video needs visual continuity.

agents:
  enabled: true lets Obify use the channel's creative agents for planning.
  provider and model choose the model-backed agent runtime.
  roles controls which creative jobs use agents.
  quality_reviewer is false by default so drafts stay faster; turn it on for stricter publish checks.

generation.image:
  enabled: true lets Obify generate missing images through Fal.
  enabled: false makes Obify reuse available media or create placeholder draft images.
  model is the normal image model. reference_model is used when character-reference images are attached.

generation.voice:
  enabled: true lets Obify generate narration through ElevenLabs and use exact voice timing.
  enabled: false uses placeholder timing for draft planning.
  voice_id must be set before enabling real ElevenLabs narration.

discovery:
  This is for finding video ideas before an episode exists.
  provider: tavily uses web search to suggest possible topics.
  idea_prompt_template can customize how Obify turns your channel style and prompt into a search query.
  Discovery does not replace production research.

research:
  This is for source-grounded production research after an idea is chosen.
  engine: gpt_researcher is the default research workflow for factual videos.
  GPT Researcher may use Tavily internally for web search, then Obify normalizes the report into claims and sources.
  Do not use Tavily alone as the final research workflow for publishable scripts.

quality.visual:
  enabled: true turns on visual review and the automatic repair loop.
  enabled: false skips visual review, useful for placeholder smoke tests.
  enforce: true makes unresolved visual quality block final production.
```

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

These commands are like checking your bag before a trip. They help catch missing files, missing templates, or weak setup before provider generation starts.

```powershell
obify media inspect videos/the-hidden-cost
obify templates list videos/the-hidden-cost
obify templates validate videos/the-hidden-cost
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
plan     Think through the video: deep research, brief, script, scenes, and plan quality.
prepare  Build the production plan: voice timing, visuals, sound, assets, and templates.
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

`produce` runs the whole flow in one command. Use it after your channel settings, agents, templates, and providers are already trusted.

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
2. Use `quick`, `standard`, or `deep`.
3. Make sure the channel uses `research.engine: gpt_researcher`.
4. Run `obify plan`.
5. Inspect `cache/plans/plan-quality.json` if Obify blocks the plan.

Choose:

```text
quick     Light source support.
standard  Normal source-backed production.
deep      Complex or investigative production.
```

`obify plan` runs the configured production research engine when the Producer decides source-grounding is needed.

Tavily belongs to discovery. Use it before an episode exists:

```powershell
obify discover ideas {channel_id} --prompt "forgotten historical mysteries"
obify discover use {channel_id} 1 --episode the-hidden-cost
```

GPT Researcher belongs to production research. Use it when an episode exists:

```powershell
obify research deep videos/the-hidden-cost
obify research normalize videos/the-hidden-cost
obify research inspect videos/the-hidden-cost
```

## If You Want After Effects Templates

Obify works without downloaded templates. It can use the normal FFmpeg path by default.

If you download an After Effects template online, import the zip or extracted folder into this channel:

```powershell
obify templates import-ae "C:\\Downloads\\template.zip" --channel {channel_id} --confirm-use
```

For binary `.aep` templates, Obify can inspect the project through After Effects. Put your AE install folder in global settings once, or pass it during import:

```powershell
obify templates import-ae "C:\\Downloads\\template.zip" --channel {channel_id} --confirm-use --ae-app "D:\\Adobe After Effects 2025"
```

If Obify asks for permission approval, run:

```powershell
obify templates approve <template-id> --channel {channel_id} --confirm-use
```

Then check that Obify can see the template:

```powershell
obify templates list videos/the-hidden-cost
obify templates validate videos/the-hidden-cost
```

Then produce with hybrid mode:

```powershell
obify render videos/the-hidden-cost --production-mode hybrid --execute-nexrender
```

Hybrid mode lets Obify use After Effects templates where they fit, while still using the normal FFmpeg path where that is safer.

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
template            Stop after templates are assigned.
render              Stop after render jobs are planned or executed.
review              Stop after automated review.
```
"""


def _episode_readme(*, channel_id: str, episode_id: str, title: str) -> str:
    return f"""# {title}

This folder is one video episode.

Start here when you want to make, inspect, or approve this video.

## Step 1: Edit The Idea

Open:

```text
obify.yaml
input.md
```

Use `input.md` for the actual idea, story, article, notes, script, or research material.

Use `obify.yaml` for production settings. Keep `source_file: input.md` in `obify.yaml`.

Common `obify.yaml` values:

```text
research_need:
  auto      Default. Let Obify infer research need from the idea, format, and Producer plan.
  none      Use for fiction, opinion, simple announcements, or videos that do not need source checking.
  quick     Use when the video needs light fact checking or a few supporting sources.
  standard  Use for documentary, news, history, explainer, biography, or factual analysis.
  deep      Use for investigative, complex, high-stakes, or heavily sourced videos.

production_mode:
  ffmpeg         Use for the normal reliable video pipeline.
  hybrid         Use when Obify can mix normal rendering with After Effects templates.
  after_effects  Use only when the episode must render through mapped and trusted After Effects templates.

readiness.profile:
  draft    Use while developing and testing.
  pilot    Use when testing a real channel workflow.
  publish  Use when preparing work for final approval.

clip_planning:
  max_clip_duration_sec  Longest preferred visual clip before Obify splits a scene into more visual beats.
  min_clip_duration_sec  Shortest preferred visual clip when Obify plans visual pacing.

format:
  Use plain words for the video shape, such as documentary explainer, news brief, cinematic story, or listicle.

visual_style:
  Use inherit for the channel style, or describe a special look for this episode.

template_strategy:
  Use inherit for the channel strategy, or describe how templates should be used for this episode.

characters:
  Add recurring character ids here when this video needs visual continuity.

generation.image:
  enabled: true lets Obify generate missing images through Fal.
  enabled: false makes Obify reuse available media or create placeholder draft images.
  model is the normal image model. reference_model is used when character-reference images are attached.

generation.voice:
  enabled: true lets Obify generate narration through ElevenLabs and use exact voice timing.
  enabled: false uses placeholder timing for draft planning.
  voice_id must be set before enabling real ElevenLabs narration.

quality.visual:
  enabled: true turns on visual review and the automatic repair loop.
  enabled: false skips visual review, useful for placeholder smoke tests.
  enforce: true makes unresolved visual quality block final production.

research:
  Episode files usually only override query, profile, freshness, sources, or limits.
  The channel should define engine: gpt_researcher.
  GPT Researcher is the production research engine for factual scripts.
  Tavily is for idea discovery, not final source-grounded scripts.
  profile controls research intensity: draft, standard, deep, or investigative.
  freshness controls whether Obify prefers recent sources: none, daily, weekly, or monthly.
  sources.seed_urls and sources.documents give Obify starting material.
  sources.trusted_domains narrows research toward trusted publishers or archives.
```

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
obify templates list .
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
plan     Think through the video: deep research, brief, script, scenes, and plan quality.
prepare  Build the production plan: voice timing, visuals, sound, assets, and templates.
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
template            Stop after templates are assigned.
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
templates/              Episode-only templates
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


def _templates_readme() -> str:
    return """# Templates

This folder stores reusable templates for this channel.

Most users should not edit `template.library.yaml` by hand. Obify writes that file when you import or install templates.

## Downloaded After Effects Templates

If you download an After Effects template online, import the zip or extracted folder:

```powershell
obify templates import-ae "C:\\Downloads\\template.zip" --channel <channel-id> --confirm-use
```

For binary `.aep` templates, configure `after_effects.app_exe` in global settings or pass the install folder:

```powershell
obify templates import-ae "C:\\Downloads\\template.zip" --channel <channel-id> --confirm-use --ae-app "D:\\Adobe After Effects 2025"
```

Then check that Obify can see it:

```powershell
obify templates list .
obify templates validate .
```

If Obify says the import needs permission approval, run:

```powershell
obify templates approve <template-id> --channel <channel-id> --confirm-use
```

## Advanced Internal Template Registration

This command is mainly for Obify developers and advanced integrations:

```powershell
obify templates install . documentary-card --renderer static --tag documentary --slot image:main --slot text:title
```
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
    config_prompt = _string_or_none(v2_config.get("prompt")) or _string_or_none(config.get("prompt"))
    source_text = None if prompt_text is not None else _project_source_text(project, config=config, v2_config=v2_config)
    selected_title = title or _string_or_none(config.get("title")) or project.name
    selected_prompt = prompt_text or source_text or config_prompt or selected_title
    selected_mode = production_mode or _string_or_none(v2_config.get("production_mode")) or _string_or_none(
        config.get("production_mode")
    ) or "ffmpeg"
    settings = {
        "title": selected_title,
        "prompt": selected_prompt,
        "production_mode": selected_mode,
    }
    for key in (
        "audience",
        "format",
        "models",
        "ai",
        "research_need",
        "source_constraints",
        "target_duration_sec",
        "tone",
        "visual_style",
        "research",
        "research_dossier",
        "agents",
        "clip_planning",
        "voiceover",
    ):
        value = v2_config.get(key) if key in v2_config else config.get(key)
        if value is not None:
            settings[key] = value
    require_media_ready = _bool_or_none(v2_config.get("require_media_ready"))
    if require_media_ready is not None:
        settings["require_media_ready"] = require_media_ready
        settings["media_policy_source"] = "config"
    require_template_ready = _bool_or_none(v2_config.get("require_template_ready"))
    if require_template_ready is not None:
        settings["require_template_ready"] = require_template_ready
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
    template_recommendations = _configured_template_recommendations(v2_config)
    if template_recommendations:
        settings["template_recommendations"] = template_recommendations
    try:
        settings["generation_policy"] = load_generation_policy(config)
        settings["readiness_policy"] = load_readiness_policy(_readiness_config(config, v2_config))
    except GenerationPolicyError as exc:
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


def _configured_template_recommendations(v2_config: dict) -> dict[str, dict]:
    raw = None
    creative_director = v2_config.get("creative_director")
    if isinstance(creative_director, dict) and "template_recommendations" in creative_director:
        raw = creative_director.get("template_recommendations")
    elif "template_recommendations" in v2_config:
        raw = v2_config.get("template_recommendations")
    return _normalize_template_recommendations(raw)


def _normalize_template_recommendations(raw) -> dict[str, dict]:
    if raw is None:
        return {}
    if isinstance(raw, dict):
        return {
            str(scene_id): _normalize_template_recommendation(value)
            for scene_id, value in raw.items()
            if str(scene_id).strip() and _normalize_template_recommendation(value)
        }
    if isinstance(raw, list):
        recommendations: dict[str, dict] = {}
        for value in raw:
            recommendation = _normalize_template_recommendation(value)
            scene_id = recommendation.pop("scene_id", None)
            if scene_id:
                recommendations[str(scene_id)] = recommendation
        return recommendations
    return {}


def _normalize_template_recommendation(value) -> dict:
    if isinstance(value, str):
        return {"template_id": value}
    if not isinstance(value, dict):
        return {}
    recommendation: dict = {}
    for key in ("template_id", "preferred_template_id", "reason"):
        text = _string_or_none(value.get(key))
        if text is not None:
            recommendation[key] = text
    for key in ("tags", "preferred_tags", "avoid_template_ids"):
        items = _string_tuple(value.get(key))
        if items:
            recommendation[key] = items
    if "confidence" in value and isinstance(value["confidence"], (int, float)):
        recommendation["confidence"] = float(value["confidence"])
    scene_id = _string_or_none(value.get("scene_id"))
    if scene_id is not None:
        recommendation["scene_id"] = scene_id
    return recommendation


def _normalize_visual_sources(project: Path, visual_sources):
    if isinstance(visual_sources, list):
        return [_normalize_visual_source(project, source) for source in visual_sources]
    if isinstance(visual_sources, dict):
        return {key: _normalize_visual_source(project, source) for key, source in visual_sources.items()}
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
        value = _string_or_none(source.get("source_file")) or _string_or_none(source.get("input_file"))
        if value is not None:
            return value
    inputs = config.get("inputs")
    if isinstance(inputs, dict):
        value = _string_or_none(inputs.get("source_file")) or _string_or_none(inputs.get("input_file"))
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
        and "replace this guide text with your real source material before production." in normalized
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


def _requires_media_ready(settings: dict, *, cli_required: bool) -> bool:
    if cli_required:
        return True
    if settings.get("require_media_ready") is True:
        return True
    media_policy = settings.get("media_policy")
    return isinstance(media_policy, str) and media_policy.strip().lower() == "strict"


def _requires_template_ready(settings: dict, *, cli_required: bool) -> bool:
    if cli_required:
        return True
    value = settings.get("require_template_ready")
    if isinstance(value, bool):
        return value
    return False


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


def _v2_asset_provider_for_settings(settings: dict, system_settings):
    policy = settings.get("generation_policy")
    image_provider = None
    if policy is not None and policy.image.enabled:
        if not policy.image.model:
            raise click.ClickException("generation.image.model is required when generation.image.enabled is true")
        image_provider = FalImageProvider(
            client=FalSdkImageClient(
                api_key=system_settings.providers.fal.api_key,
                reference_argument=policy.image.reference_argument,
                reference_mode=policy.image.reference_mode,
            ),
            model=policy.image.model,
            reference_model=policy.image.reference_model,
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


def _v2_research_provider_for_settings(settings: dict, system_settings):
    research = settings.get("research")
    model_settings = _model_policy_settings(settings)
    model_research = _model_research_settings(model_settings)
    research_sources = research.get("sources") if isinstance(research, dict) and isinstance(research.get("sources"), dict) else {}
    research_limits = research.get("limits") if isinstance(research, dict) and isinstance(research.get("limits"), dict) else {}
    provider = None
    query = None
    max_results = 8
    search_depth = "advanced"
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
        provider = _string_or_none(research.get("engine")) or _string_or_none(research.get("provider"))
        query = _string_or_none(research.get("query"))
        report_type = _string_or_none(research.get("report_type")) or report_type
        tone = _string_or_none(research.get("tone"))
        custom_prompt = _string_or_none(research.get("custom_prompt"))
        profile = _string_or_none(research.get("profile"))
        freshness = _string_or_none(research.get("freshness"))
        report_format = _string_or_none(research.get("report_format"))
        source_urls = _string_tuple(research_sources.get("seed_urls") or research.get("source_urls"))
        document_urls = _string_tuple(research_sources.get("documents") or research.get("document_urls"))
        query_domains = _string_tuple(research_sources.get("trusted_domains") or research.get("query_domains"))
        raw_complement = _bool_or_none(research_sources.get("complement_seed_urls"))
        if raw_complement is None:
            raw_complement = _bool_or_none(research.get("complement_source_urls"))
        if raw_complement is not None:
            complement_source_urls = raw_complement
        timeout_sec = _bounded_int_setting(research_limits, "timeout_sec", minimum=30, maximum=3600)
        if timeout_sec is None:
            timeout_sec = _bounded_int_setting(research, "timeout_sec", minimum=30, maximum=3600)
        max_iterations = _bounded_int_setting(research_limits, "max_iterations", minimum=1, maximum=20)
        max_results_per_query = _bounded_int_setting(research_limits, "max_results_per_query", minimum=1, maximum=25)
        deep_research_breadth = _bounded_int_setting(
            research, "deep_research_breadth", minimum=1, maximum=12
        )
        deep_research_depth = _bounded_int_setting(research, "deep_research_depth", minimum=1, maximum=5)
        deep_research_concurrency = _bounded_int_setting(
            research, "deep_research_concurrency", minimum=1, maximum=8
        )
        total_words = _bounded_int_setting(research, "total_words", minimum=500, maximum=10000)
        raw_max = research.get("max_results")
        if isinstance(raw_max, int) and 1 <= raw_max <= 20:
            max_results = raw_max
        depth = _string_or_none(research.get("search_depth"))
        if depth in {"basic", "advanced"}:
            search_depth = depth
    provider = provider or _string_or_none(settings.get("research_provider"))
    if provider is None or provider == "manual":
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
            scanner_model=_configured_model_name(model_settings, model_research, "scanner", legacy_key="scanner_model"),
            reasoning_model=_configured_model_name(model_settings, model_research, "reasoning", legacy_key="reasoning_model"),
            synthesis_model=_configured_model_name(model_settings, model_research, "synthesis", legacy_key="synthesis_model"),
            embedding_model=_configured_model_name(model_settings, model_research, "embedding", legacy_key="embedding_model"),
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


def _v2_voiceover_provider_for_settings(settings: dict, system_settings, *, require_configured: bool = True):
    policy = settings.get("generation_policy")
    if policy is None or not policy.voice.enabled:
        return None
    if not policy.voice.voice_id:
        if not require_configured:
            return None
        raise click.ClickException("generation.voice.voice_id is required when generation.voice.enabled is true")
    if not policy.voice.model:
        if not require_configured:
            return None
        raise click.ClickException("generation.voice.model is required when generation.voice.enabled is true")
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
        "editorial",
        "script",
        "scene",
        "plan_quality",
        "voiceover_direction",
        "voiceover",
        "timing",
        "clip_planning",
        "template_direction",
        "copy",
        "visual",
        "character_reference",
        "continuity",
        "sound",
        "asset_decisions",
        "assets",
        "visual_quality",
        "visual_repair",
        "template",
        "template_readiness",
        "template_timing",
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


def _v2_agent_registry_for_settings(settings: dict, system_settings=None) -> AgentRegistry | None:
    registry = AgentRegistry(agents={})
    recommendations = settings.get("template_recommendations")
    if isinstance(recommendations, dict) and recommendations:
        registry = registry.with_agent(ConfiguredCreativeDirectorAgent(recommendations=recommendations))
    agents_config = settings.get("agents")
    if isinstance(agents_config, dict) and agents_config.get("enabled", True) is not False:
        registry = _with_model_backed_agents(registry, _merged_agent_config(settings, agents_config), system_settings)
    return registry if registry.agents else None


def _merged_agent_config(settings: dict, agents_config: dict) -> dict:
    merged = dict(agents_config)
    model_settings = _model_policy_settings(settings)
    provider = _model_default_provider(model_settings)
    if provider:
        merged["provider"] = provider
    creative_models = _model_creative_settings(model_settings)
    for key in ("model", "temperature", "base_url"):
        if key in creative_models and creative_models[key] is not None:
            merged[key] = creative_models[key]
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
    return _string_or_none(model_settings.get("default_provider")) or _string_or_none(model_settings.get("provider"))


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
    state = PipelineOrchestrator([VisualStage(agents=registry), AssetDecisionStage()]).run(context, state)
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
        raise click.ClickException("agent acceptance failed: producer did not return a ProductionBrief")
    if editorial is None:
        raise click.ClickException("agent acceptance failed: story editor did not return an EditorialPlan")
    if script is None:
        raise click.ClickException("agent acceptance failed: scene writer did not return a ScriptPlan")
    diagnostics = (
        tuple(brief.metadata.get("agent_diagnostics") or ())
        + tuple(editorial.metadata.get("agent_diagnostics") or ())
        + tuple(script.metadata.get("agent_diagnostics") or ())
    )
    if diagnostics:
        reasons = "; ".join(str(item.get("reason") or item.get("message")) for item in diagnostics if isinstance(item, dict))
        raise click.ClickException(f"agent acceptance failed: {reasons}")
    if brief.metadata.get("source") != "producer_agent":
        raise click.ClickException("agent acceptance failed: producer agent was not accepted")
    if editorial.metadata.get("source") != "story_editor_agent":
        raise click.ClickException("agent acceptance failed: story editor agent was not accepted")
    if script.metadata.get("source") != "scene_writer_agent":
        raise click.ClickException("agent acceptance failed: scene writer agent was not accepted")
    if not script.segments:
        raise click.ClickException("agent acceptance failed: scene writer returned no script segments")
    if not state.scenes:
        raise click.ClickException("agent acceptance failed: scene writer output did not become scenes")
    if assets is None or not assets.requests:
        raise click.ClickException("agent acceptance failed: visual director did not create AssetRequests")
    visual_requests = tuple(request for request in assets.requests if request.metadata.get("stage") == "visual")
    if not visual_requests:
        raise click.ClickException("agent acceptance failed: visual director produced no visual AssetRequests")
    if not any(request.metadata.get("visual_director_asset_action") for request in visual_requests):
        raise click.ClickException("agent acceptance failed: visual director structured asset action was not accepted")
    visual_diagnostics = tuple(assets.metadata.get("agent_diagnostics") or ())
    if visual_diagnostics:
        reasons = "; ".join(str(item.get("reason") or item.get("message")) for item in visual_diagnostics if isinstance(item, dict))
        raise click.ClickException(f"agent acceptance failed: visual director output rejected: {reasons}")
    if with_research:
        if state.research is None or not state.research.sources or not state.research.claims:
            raise click.ClickException("agent acceptance failed: research dossier was not supplied")
        if not any(beat.metadata.get("claim_ids") or beat.metadata.get("source_ids") for beat in editorial.beats):
            raise click.ClickException("agent acceptance failed: story editor beats did not normalize to research evidence IDs")
        if not any(segment.metadata.get("claim_ids") or segment.metadata.get("source_ids") for segment in script.segments):
            raise click.ClickException("agent acceptance failed: scene writer segments did not normalize to research evidence IDs")
        if not source_grounding_report.get("ready"):
            issues = source_grounding_report.get("issues") or ()
            reason = "; ".join(
                str(issue.get("message") or issue.get("code") or issue)
                for issue in issues
                if isinstance(issue, dict)
            )
            raise click.ClickException(f"agent acceptance failed: source-grounding proof failed: {reason}")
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
        *(("research: accepted", f"  sources: {len(state.research.sources)}", f"  claims: {len(state.research.claims)}") if with_research and state.research is not None else ()),
        "story_editor: accepted",
        f"  editorial_beats: {len(editorial.beats)}",
        f"  first_visual_anchor: {editorial.beats[0].metadata.get('visual_anchor') if editorial.beats else ''}",
        *(("  normalized_source_ids: " + ", ".join(_accepted_source_ids(editorial)),) if with_research else ()),
        *(("  normalized_claim_ids: " + ", ".join(_accepted_claim_ids(editorial)),) if with_research else ()),
        "scene_writer: accepted",
        f"  script_segments: {len(script.segments)}",
        f"  first_scene_visual_anchor: {script.segments[0].metadata.get('visual_anchor') if script.segments else ''}",
        *(("  script_source_ids: " + ", ".join(_accepted_script_source_ids(script)),) if with_research else ()),
        *(("  script_claim_ids: " + ", ".join(_accepted_script_claim_ids(script)),) if with_research else ()),
        f"  scenes: {len(state.scenes)}",
        "visual_director: accepted",
        f"  visual_requests: {len(visual_requests)}",
        f"  first_asset_action: {visual_requests[0].metadata.get('visual_director_asset_action')}",
        f"  first_generation_priority: {visual_requests[0].metadata.get('visual_director_generation_priority')}",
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
                            "template_role": "lower-third-safe",
                            "template_composition_hints": (
                                "subject on right third",
                                "leave lower-left space for lower-third",
                            ),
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
    result = PipelineOrchestrator([VisualStage(agents=registry), AssetDecisionStage()]).run(context, state)
    if result.assets is None or not result.assets.requests:
        raise click.ClickException("visual agent acceptance failed: no visual AssetRequests were created")
    request = result.assets.requests[0]
    diagnostics = tuple(result.assets.metadata.get("agent_diagnostics") or ())
    if diagnostics:
        reasons = "; ".join(str(item.get("reason") or item.get("message")) for item in diagnostics if isinstance(item, dict))
        raise click.ClickException(f"visual agent acceptance failed: visual director output rejected: {reasons}")
    action = request.metadata.get("visual_director_asset_action")
    if action not in {"generate", "import", "reuse_existing"}:
        raise click.ClickException("visual agent acceptance failed: structured asset_action was not accepted")
    if action in {"import", "reuse_existing"} and not request.metadata.get("source_path"):
        raise click.ClickException("visual agent acceptance failed: import/reuse action did not include source_path")
    return (
        "visual_director: accepted",
        f"  visual_requests: {len(result.assets.requests)}",
        f"  first_asset_action: {action}",
        f"  first_generation_priority: {request.metadata.get('visual_director_generation_priority')}",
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
                "source": state.production_brief.metadata.get("source") if state.production_brief else None,
                "research_need": state.production_brief.research_need if state.production_brief else None,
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


def _with_model_backed_agents(registry: AgentRegistry, agents_config: dict, system_settings) -> AgentRegistry:
    provider = _string_or_none(agents_config.get("provider")) or "openai"
    if provider not in {"openai", "anthropic", "claude"}:
        raise click.ClickException("ai.provider must be openai, anthropic, or claude")
    roles = _configured_agent_roles(agents_config)
    if not roles:
        return registry
    if system_settings is None:
        raise click.ClickException("configured model-backed agents require global settings")
    default_model = _string_or_none(agents_config.get("model"))
    if default_model is None:
        raise click.ClickException("models.creative.model is required when model-backed agents are enabled")
    temperature = _float_or_default(agents_config.get("temperature"), default=0.2)
    agent_class, client = _agent_provider_factory(provider, agents_config, system_settings)
    for role, role_config in roles.items():
        model = _string_or_none(role_config.get("model")) or default_model
        registry = registry.with_agent(
            agent_class(
                role=role,
                model=model,
                client=client,
                temperature=_float_or_default(role_config.get("temperature"), default=temperature),
                name=f"{provider}_{role}",
            )
        )
    return registry


def _agent_provider_factory(provider: str, agents_config: dict, system_settings):
    if provider == "openai":
        api_key = system_settings.providers.openai.api_key
        if not api_key:
            raise click.ClickException("configured model-backed agents require providers.openai.api_key in settings.yaml")
        return (
            OpenAICreativeAgent,
            OpenAIAgentProviderClient(
                api_key=api_key,
                base_url=_string_or_none(agents_config.get("base_url")),
            ),
        )
    api_key = system_settings.providers.anthropic.api_key
    if not api_key:
        raise click.ClickException("configured model-backed agents require providers.anthropic.api_key in settings.yaml")
    return AnthropicCreativeAgent, AnthropicAgentProviderClient(api_key=api_key)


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
    if role in {
        "producer",
        "story_editor",
        "scene_writer",
        "creative_director",
        "visual_director",
        "sound_director",
        "copy_director",
        "timing_director",
        "quality_reviewer",
        "publisher",
    }:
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


def _v2_renderers_for_cli(ctx: click.Context, *, execute_nexrender: bool):
    if not execute_nexrender:
        return None
    settings = (ctx.obj or {}).get("settings") if isinstance(ctx.obj, dict) else None
    return {
        "after_effects": AfterEffectsV2Renderer(
            executable=True,
            settings=settings,
            require_template_trust=True,
        )
    }


def _inspect_media_sources(project: Path, *, settings: dict | None = None):
    context = PipelineContext(project_root=project, episode_id=project.name, settings=_v2_project_settings(project))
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


def _media_source_report_payload(*, project: Path, sources: tuple[dict[str, str], ...], settings: dict) -> dict:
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
    execute_nexrender: bool,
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
    require_template_ready = _requires_template_ready(settings, cli_required=False) or readiness_policy.require_template_ready
    options = ProductionPipelineOptions(
        production_mode=settings["production_mode"],
        execute_render=execute_render,
        require_rendered_assembly=require_rendered_assembly,
        require_template_ready=require_template_ready,
        include_review=include_review,
        research_provider=_v2_research_provider_for_settings(settings, system_settings),
        asset_provider=_v2_asset_provider_for_settings(settings, system_settings),
        voiceover_provider=_v2_voiceover_provider_for_settings(
            settings,
            system_settings,
            require_configured=(
                _stop_after_reaches_stage(stop_after, "voiceover")
                if require_voiceover_provider is None
                else require_voiceover_provider
            ),
        ),
        visual_quality_reviewer=_v2_visual_quality_reviewer_for_settings(settings, system_settings, episode),
        visual_quality_enabled=_v2_visual_quality_enabled(settings),
        require_visual_quality_review=_v2_visual_quality_enforced(settings)
        or readiness_policy.require_visual_quality_review,
        enforce_quality_reviewer=readiness_policy.enforce_quality_reviewer,
        readiness_policy=readiness_policy,
        visual_repair_max_attempts=_v2_visual_repair_max_attempts(settings),
        agents=_v2_agent_registry_for_settings(settings, system_settings),
        renderers=_v2_renderers_for_cli(ctx, execute_nexrender=execute_nexrender),
        use_after_effects_renderer_shell=execute_nexrender,
        execute_after_effects_renderer=execute_nexrender,
    )
    return context, options


def _run_guided_until(
    context: PipelineContext,
    *,
    options: ProductionPipelineOptions,
    stop_after: str,
    label: str,
) -> PipelineState:
    try:
        return _run_production_until(context, options=options, stop_after=stop_after)
    except TemplateReadinessError as exc:
        click.secho(f"{label} failed: {exc}", fg="red")
        _print_template_readiness_summary(context)
        _print_template_readiness_failure_fixes(exc.report)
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
):
    stages = build_production_stages(options)
    stage_names = tuple(stage.name for stage in stages)
    if stop_after not in stage_names:
        click.secho(f"run failed: stage {stop_after!r} is not available in this run.", fg="red")
        raise SystemExit(1)
    stop_index = stage_names.index(stop_after)
    return PipelineOrchestrator(stages[: stop_index + 1]).run(context)


def _run_pipeline_or_exit(
    episode: Path,
    *,
    require_zero_warning_review: bool = False,
    failure_label: str = "run",
    production_mode: str | None = None,
    require_media_ready: bool = False,
    require_template_ready: bool = False,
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
        _requires_media_ready(settings, cli_required=require_media_ready) or readiness_policy.require_media_ready
    )
    template_ready_required = (
        _requires_template_ready(settings, cli_required=require_template_ready) or readiness_policy.require_template_ready
    )
    zero_warning_required = require_zero_warning_review or readiness_policy.require_zero_warning_review
    if media_ready_required:
        if require_media_ready:
            settings["require_media_ready"] = True
            settings["media_policy_source"] = "cli"
        context, _sources, payload, report_path = _inspect_media_sources(episode, settings=settings)
        _print_media_source_report_summary(context, report_path=report_path)
        if payload["issue_count"]:
            click.secho(f"{failure_label} failed: configured media sources are not ready.", fg="red")
            click.echo(f"media issues: {payload['issue_count']}")
            click.echo(f"media report: {context.project.relative_path(report_path)}")
            raise SystemExit(1)
    context = PipelineContext(project_root=episode, episode_id=episode.name, settings=settings)
    system_settings = project_settings(click.get_current_context())
    options = ProductionPipelineOptions(
        production_mode=settings["production_mode"],
        execute_render=True,
        require_rendered_assembly=True,
        require_template_ready=template_ready_required,
        include_review=True,
        asset_provider=_v2_asset_provider_for_settings(settings, system_settings),
        voiceover_provider=_v2_voiceover_provider_for_settings(settings, system_settings),
        visual_quality_reviewer=_v2_visual_quality_reviewer_for_settings(settings, system_settings, episode),
        visual_quality_enabled=_v2_visual_quality_enabled(settings),
        require_visual_quality_review=_v2_visual_quality_enforced(settings)
        or readiness_policy.require_visual_quality_review,
        enforce_quality_reviewer=readiness_policy.enforce_quality_reviewer,
        readiness_policy=readiness_policy,
        visual_repair_max_attempts=_v2_visual_repair_max_attempts(settings),
        agents=_v2_agent_registry_for_settings(settings, system_settings),
    )
    try:
        result = run_production_pipeline(context, options=options)
    except TemplateReadinessError as exc:
        click.secho(f"{failure_label} failed: {exc}", fg="red")
        _print_template_readiness_summary(context)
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
    click.echo(f"review: {'passed' if result.review.passed else 'failed'} warnings={warning_count} errors={error_count}")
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
    report_path = context.manifests.write_json(context.cache.review_artifact("research-backed-pilot"), payload)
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


def _write_produce_summary(context: PipelineContext, state: PipelineState, *, production_mode: str) -> Path:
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
        unresolved_issues = tuple(_produce_issue_payload(finding) for finding in state.review.findings)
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
    context = PipelineContext(project_root=episode, episode_id=episode.name, settings=_v2_project_settings(episode))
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
    click.echo(f"source grounding ready: {str(bool(summary['ready_for_source_grounding'])).lower()}")
    issues = tuple(summary.get("validation_issues") or ())
    if issues:
        click.echo("issues:")
        for issue in issues:
            click.echo(f"- {issue}")


def _produce_auto_repair_summary(state: PipelineState) -> dict:
    visual_metadata = state.visual_quality.metadata if state.visual_quality is not None else {}
    selected = visual_metadata.get("selected_asset_ids", {})
    copy_metadata = state.copy.metadata if state.copy is not None else {}
    assembly_metadata = state.assembly.metadata if state.assembly is not None else {}
    return {
        "visual_attempt_count": _int_metadata(visual_metadata.get("repair_attempt_count")),
        "selected_visual_repair_count": len(selected) if isinstance(selected, dict) else 0,
        "copy_repair_count": _int_metadata(copy_metadata.get("repair_count")),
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
            notes.append(f"Visual quality repair attempted {attempts} time(s); selected {selected_count} repaired asset(s).")
    if state.copy is not None:
        repair_count = _int_metadata(state.copy.metadata.get("repair_count"))
        if repair_count:
            notes.append(f"Template copy repaired {repair_count} weak text item(s).")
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
    if finding.category == "template":
        return "Let Obify choose a fallback template or fix the template slots."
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
    context = PipelineContext(project_root=episode, episode_id=episode.name, settings=_v2_project_settings(episode))
    _print_provider_asset_summary(context)
    _print_visual_quality_summary(context)
    _print_audio_mix_summary(context)
    _print_plan_summary(context, "review-report", label="review")
    if include_publish_gate:
        _print_publish_gate_summary(context)


@v2_group.command(name="inspect")
@click.argument("project", type=click.Path(exists=False, file_okay=False, path_type=Path))
def v2_inspect_cmd(project: Path) -> None:
    """Inspect persisted pipeline state and plan artifacts."""

    context = PipelineContext(project_root=project, episode_id=project.name, settings=_v2_project_settings(project))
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

    _print_plan_summary(context, "scene-plan", label="scene plan")
    _print_plan_summary(context, "plan-quality", label="plan quality")
    _print_media_source_report_summary(context)
    _print_media_source_summary(context)
    _print_provider_asset_summary(context)
    _print_visual_quality_summary(context)
    _print_plan_summary(context, "template-plan", label="template plan")
    _print_plan_summary(context, "render-plan", label="render plan")
    _print_plan_summary(context, "assembly-plan", label="assembly")
    _print_audio_mix_summary(context)
    _print_template_readiness_summary(context, include_fixes=True)
    _print_scene_template_contract_summary(context)
    _print_plan_summary(context, "review-report", label="review")
    _print_publish_gate_summary(context)
    _print_ae_handoff_summary(context)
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
    type=click.Choice(("ffmpeg", "after_effects", "hybrid")),
    default="ffmpeg",
    show_default=True,
    help="Renderer policy mode when the next stage needs template/render behavior.",
)
@click.option("--execute-render", is_flag=True, help="Execute render jobs if resume reaches the render stage.")
@click.option(
    "--require-rendered-assembly",
    is_flag=True,
    help="Only include rendered segment jobs if resume reaches the assembly stage.",
)
@click.option(
    "--require-template-ready",
    is_flag=True,
    help="Stop before render when template readiness is not ready during resume.",
)
@click.option(
    "--use-ae-renderer-shell",
    is_flag=True,
    help="Register the After Effects renderer shell for explicit AE handoff testing.",
)
@click.option(
    "--execute-nexrender",
    is_flag=True,
    help="Allow the After Effects renderer shell to execute the local Nexrender CLI.",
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
    require_template_ready: bool,
    use_ae_renderer_shell: bool,
    execute_nexrender: bool,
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
        click.secho(f"resume failed: no persisted state at {context.cache.pipeline_artifact('latest')}", fg="red")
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
    resume_options = ProductionPipelineOptions(
        production_mode=production_mode,
        execute_render=execute_render,
        require_rendered_assembly=require_rendered_assembly or readiness_policy.require_rendered_assembly,
        require_template_ready=_requires_template_ready(settings, cli_required=require_template_ready)
        or readiness_policy.require_template_ready,
        research_provider=_v2_research_provider_for_settings(settings, project_settings(ctx)),
        asset_provider=_v2_asset_provider_for_settings(settings, project_settings(ctx)),
        voiceover_provider=_v2_voiceover_provider_for_settings(settings, project_settings(ctx)),
        visual_quality_reviewer=_v2_visual_quality_reviewer_for_settings(settings, project_settings(ctx), project),
        visual_quality_enabled=_v2_visual_quality_enabled(settings),
        require_visual_quality_review=_v2_visual_quality_enforced(settings)
        or readiness_policy.require_visual_quality_review,
        enforce_quality_reviewer=readiness_policy.enforce_quality_reviewer,
        readiness_policy=readiness_policy,
        visual_repair_max_attempts=_v2_visual_repair_max_attempts(settings),
        agents=_v2_agent_registry_for_settings(settings, project_settings(ctx)),
        renderers=_v2_renderers_for_cli(ctx, execute_nexrender=execute_nexrender),
        use_after_effects_renderer_shell=use_ae_renderer_shell or execute_nexrender,
        execute_after_effects_renderer=execute_nexrender,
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
    except TemplateReadinessError as exc:
        click.secho(f"resume failed: {exc}", fg="red")
        _print_template_readiness_summary(context)
        _print_template_readiness_failure_fixes(exc.report)
        raise SystemExit(1) from exc
    except (VisualQualityError, VisualRepairError) as exc:
        click.secho(f"resume blocked by visual quality: {exc}", fg="red")
        raise SystemExit(1) from exc
    except TimingAlignmentError as exc:
        click.secho(f"resume blocked by voiceover timing: {exc}", fg="red")
        click.echo("inspect cache/plans/voiceover-alignment.json and cache/plans/timing-plan.json before rendering.")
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
    if use_ae_renderer_shell or execute_nexrender:
        click.echo(f"nexrender execution: {'enabled' if execute_nexrender else 'handoff'}")
    _print_template_readiness_summary(context, include_fixes=True)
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


@v2_templates_group.command(name="list")
@click.argument("project", type=click.Path(exists=False, file_okay=False, path_type=Path))
def v2_templates_list_cmd(project: Path) -> None:
    """List templates discovered for an episode or channel."""

    paths = discover_template_library_paths(project)
    if not paths:
        click.echo(f"template libraries: 0 ({project})")
        click.echo("templates: 0")
        return
    registry = _load_registry_or_exit(paths)
    click.echo(f"template libraries: {len(paths)}")
    for path in paths:
        click.echo(f"- {path}")
    click.echo(f"templates: {len(registry.templates)}")
    for spec in registry.templates:
        tags = ", ".join(spec.tags) or "-"
        click.echo(f"- {spec.template_id} [{spec.renderer}] tags: {tags}")


@v2_templates_group.command(name="validate")
@click.argument("project", type=click.Path(exists=False, file_okay=False, path_type=Path))
def v2_templates_validate_cmd(project: Path) -> None:
    """Validate template libraries discovered for an episode or channel."""

    paths = discover_template_library_paths(project)
    if not paths:
        click.secho(f"template library validation failed: no libraries found for {project}", fg="red")
        raise SystemExit(1)
    registry = _load_registry_or_exit(paths)
    click.secho("template library validation: OK", fg="green")
    click.echo(f"libraries: {len(paths)}")
    click.echo(f"templates: {len(registry.templates)}")


@v2_templates_group.command(name="install")
@click.argument("project", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.argument("template_id")
@click.option(
    "--renderer",
    type=click.Choice(("static", "ffmpeg", "after_effects", "remotion")),
    required=True,
    help="Renderer family for this template spec.",
)
@click.option("--name", default=None, help="Human-readable template name.")
@click.option("--tag", "tags", multiple=True, help="Template routing tag. Can be used multiple times.")
@click.option(
    "--slot",
    "slots",
    multiple=True,
    help="Slot in KIND:ID or KIND:ID:LABEL format. Can be used multiple times.",
)
@click.option("--package-path", default=None, help="Optional relative/absolute package path metadata.")
@click.option(
    "--metadata",
    "metadata_items",
    multiple=True,
    help="Metadata in key=value format. Can be used multiple times.",
)
@click.option("--episode", "supports_episode", is_flag=True, help="Template supports whole-episode use.")
@click.option("--scene/--no-scene", "supports_scene", default=True, help="Whether the template supports scene use.")
def v2_templates_install_cmd(
    project: Path,
    template_id: str,
    renderer: str,
    name: str | None,
    tags: tuple[str, ...],
    slots: tuple[str, ...],
    package_path: str | None,
    metadata_items: tuple[str, ...],
    supports_episode: bool,
    supports_scene: bool,
) -> None:
    """Register one template spec in PROJECT/templates/template.library.yaml."""

    try:
        metadata = _metadata_from_items(metadata_items)
        if package_path:
            metadata["package_path"] = package_path
        spec = TemplateSpec(
            template_id=template_id,
            name=name or template_id.replace("-", " ").title(),
            renderer=renderer,  # type: ignore[arg-type]
            slots=_slots_from_options(slots),
            tags=tuple(tags),
            supports_scene=supports_scene,
            supports_episode=supports_episode,
            metadata=metadata,
        )
        path = register_template_spec(default_template_library_path(project), spec)
        load_template_registry((path,))
    except TemplateLibraryLoadError as exc:
        click.secho(f"template install failed: {exc}", fg="red")
        raise SystemExit(1) from exc

    click.secho("template installed", fg="green")
    click.echo(f"library: {path}")
    click.echo(f"template: {template_id} [{renderer}]")


@v2_templates_group.command(name="preview")
@click.argument("project", type=click.Path(exists=False, file_okay=False, path_type=Path))
@click.option("--title", default=None, help="Episode title. Defaults to the project directory name.")
@click.option("--prompt", default=None, help="Source/editorial prompt to preview.")
@click.option(
    "--prompt-file",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="Read the source/editorial prompt from a text file.",
)
@click.option(
    "--production-mode",
    type=click.Choice(("ffmpeg", "after_effects", "hybrid")),
    default="ffmpeg",
    show_default=True,
    help="Renderer policy mode for template routing.",
)
@click.option(
    "--with-placeholder-assets",
    is_flag=True,
    help="Simulate visual/voiceover placeholder assets before routing templates.",
)
@click.option("--show-slot-details", is_flag=True, help="Print one line for every filled template slot.")
@click.option("--json", "json_output", is_flag=True, help="Print the preview as JSON for API/UI consumers.")
@click.option("--strict", is_flag=True, help="Exit non-zero when preview readiness is not ready.")
def v2_templates_preview_cmd(
    project: Path,
    title: str | None,
    prompt: str | None,
    prompt_file: Path | None,
    production_mode: str,
    with_placeholder_assets: bool,
    show_slot_details: bool,
    json_output: bool,
    strict: bool,
) -> None:
    """Preview scene-level template choices without rendering."""

    settings = _v2_project_settings(
        project,
        title=title,
        prompt=prompt,
        prompt_file=prompt_file,
        production_mode=production_mode,
    )
    production_mode = settings["production_mode"]
    context = PipelineContext(
        project_root=project,
        episode_id=project.name,
        settings=settings,
    )
    policy = production_policy_for_options(ProductionPipelineOptions(production_mode=production_mode), renderers={})
    try:
        state = PipelineOrchestrator(
            [
                EditorialStage(),
                ScriptStage(),
                SceneStage(),
            ],
            persist_state=False,
        ).run(context)
        if with_placeholder_assets:
            state = _with_preview_placeholder_assets(context, state, settings=settings)
        state = TemplateStage(
            renderer_preference=policy.renderer_preference,
            agents=_v2_agent_registry_for_settings(settings, project_settings(click.get_current_context())),
        ).run(context, state)
    except TemplateLibraryLoadError as exc:
        click.secho(f"template preview failed: {exc}", fg="red")
        raise SystemExit(1) from exc

    payload = _template_preview_payload(project, production_mode, with_placeholder_assets, state)
    readiness = payload["readiness"]
    if json_output:
        click.echo(json.dumps(payload, indent=2, ensure_ascii=False))
        _exit_for_preview_strictness(strict=strict, readiness=readiness, emit=False)
        return

    click.secho(f"template preview: {project.name}", fg="green")
    click.echo(f"production mode: {production_mode}")
    click.echo(f"placeholder assets: {str(with_placeholder_assets).lower()}")
    _print_preview_asset_summary(state)
    click.echo(f"scenes: {len(state.scenes)}")
    click.echo(f"assignments: {len(state.templates.assignments) if state.templates else 0}")
    _print_preview_scene_coverage(payload["scene_coverage"])
    _print_preview_slot_coverage(payload["slot_coverage"])
    _print_preview_asset_source_coverage(payload["asset_source_coverage"])
    if state.templates is None:
        _exit_for_preview_strictness(strict=strict, readiness=readiness)
        return
    _print_preview_readiness(readiness)
    _print_preview_fix_suggestions(readiness)
    for assignment in state.templates.assignments:
        score = assignment.metadata.get("route_score", 0)
        candidates = ", ".join(assignment.metadata.get("candidate_template_ids", ())) or "-"
        click.echo(
            f"- {assignment.scene_id}: {assignment.template_id} [{assignment.renderer}] "
            f"score={score} reason={assignment.reason}"
        )
        click.echo(f"  candidates: {candidates}")
        _print_preview_routing_explanation(assignment.metadata)
        _print_preview_slot_summary(assignment.metadata)
        if show_slot_details:
            _print_preview_slot_details(assignment, state)
        _print_preview_creative_director_summary(assignment.metadata)
        _print_preview_recommendation_warnings(assignment)
    _exit_for_preview_strictness(strict=strict, readiness=readiness)


def _load_registry_or_exit(paths: tuple[Path, ...]):
    try:
        return load_template_registry(paths)
    except TemplateLibraryLoadError as exc:
        click.secho(f"template library validation failed: {exc}", fg="red")
        raise SystemExit(1) from exc


def _slots_from_options(values: tuple[str, ...]) -> tuple[TemplateSlot, ...]:
    if not values:
        return (TemplateSlot(slot_id="image", kind="image", label="Main image"),)
    return tuple(_slot_from_option(value) for value in values)


def _slot_from_option(value: str) -> TemplateSlot:
    parts = value.split(":", 2)
    if len(parts) < 2:
        raise TemplateLibraryLoadError(f"slot {value!r} must use KIND:ID or KIND:ID:LABEL format.")
    kind, slot_id = parts[0].strip(), parts[1].strip()
    label = parts[2].strip() if len(parts) == 3 and parts[2].strip() else None
    allowed = {"text", "image", "video", "audio", "color", "data"}
    if kind not in allowed:
        raise TemplateLibraryLoadError(f"slot {value!r} has unsupported kind {kind!r}.")
    if not slot_id:
        raise TemplateLibraryLoadError(f"slot {value!r} is missing an id.")
    return TemplateSlot(slot_id=slot_id, kind=kind, label=label)  # type: ignore[arg-type]


def _metadata_from_items(values: tuple[str, ...]) -> dict[str, str]:
    metadata: dict[str, str] = {}
    for value in values:
        if "=" not in value:
            raise TemplateLibraryLoadError(f"metadata {value!r} must use key=value format.")
        key, item_value = value.split("=", 1)
        key = key.strip()
        if not key:
            raise TemplateLibraryLoadError(f"metadata {value!r} is missing a key.")
        metadata[key] = item_value.strip()
    return metadata


def _template_preview_payload(project: Path, production_mode: str, with_placeholder_assets: bool, state) -> dict:
    assignments = state.templates.assignments if state.templates is not None else ()
    readiness_report = build_template_readiness_report(state)
    return {
        "kind": "obify.v2.template_preview",
        "version": 1,
        "project": project.as_posix(),
        "production_mode": production_mode,
        "placeholder_assets": with_placeholder_assets,
        "scene_count": len(state.scenes),
        "assignment_count": len(assignments),
        "template_readiness": readiness_report,
        "warning_count": readiness_report["warning_count"],
        "warnings": readiness_report["warnings"],
        "scene_coverage": readiness_report["scene_coverage"],
        "slot_coverage": readiness_report["slot_coverage"],
        "asset_source_coverage": readiness_report["asset_source_coverage"],
        "readiness": readiness_report["readiness"],
        "preview_assets": _preview_asset_summary_payload(state),
        "assignments": [_template_preview_assignment_payload(assignment, state) for assignment in assignments],
    }


def _template_preview_assignment_payload(assignment, state) -> dict:
    metadata = assignment.metadata
    return {
        "assignment_id": assignment.assignment_id,
        "scene_id": assignment.scene_id,
        "template_id": assignment.template_id,
        "renderer": assignment.renderer,
        "score": metadata.get("route_score", 0),
        "reason": assignment.reason,
        "candidates": list(metadata.get("candidate_template_ids", ())),
        "routing_explanation": metadata.get("routing_explanation")
        if isinstance(metadata.get("routing_explanation"), dict)
        else {},
        "slots": {
            "required": list(_metadata_items(metadata, "required_slot_ids")),
            "optional": list(_metadata_items(metadata, "optional_slot_ids")),
            "filled": list(_metadata_items(metadata, "filled_slot_ids")),
            "missing_required": list(_metadata_items(metadata, "missing_required_slot_ids")),
            "missing_optional": list(_metadata_items(metadata, "missing_optional_slot_ids")),
            "fills": [_template_preview_slot_fill_payload(fill, state) for fill in assignment.slot_fills],
        },
        "creative_director": metadata.get("creative_director") if isinstance(metadata.get("creative_director"), dict) else {"used": False},
        "warnings": list(build_template_recommendation_warnings(assignment)),
        "readiness": build_template_assignment_readiness(assignment),
    }


def _print_preview_routing_explanation(metadata: dict) -> None:
    explanation = metadata.get("routing_explanation")
    if not isinstance(explanation, dict):
        return
    selection_kind = explanation.get("selection_kind") or metadata.get("selection_kind") or "scored"
    renderer_preference = ", ".join(_metadata_items(explanation, "renderer_preference")) or "-"
    click.echo(f"  selected by: {selection_kind}; renderer policy: {renderer_preference}")
    candidates = explanation.get("candidates")
    if not isinstance(candidates, (list, tuple)) or not candidates:
        return
    top = []
    for candidate in candidates[:3]:
        if not isinstance(candidate, dict):
            continue
        template_id = candidate.get("template_id") or "-"
        renderer = candidate.get("renderer") or "-"
        score = candidate.get("score", 0)
        top.append(f"{template_id}[{renderer}]={score}")
    if top:
        click.echo(f"  ranked: {', '.join(top)}")


def _template_preview_slot_fill_payload(fill, state) -> dict:
    asset_by_id = {
        asset.asset_id: asset
        for asset in (state.assets.assets if state.assets is not None else ())
    }
    return {
        "slot_id": fill.slot_id,
        "kind": fill.kind,
        "value": fill.value,
        "asset_id": fill.asset_id,
        "source": slot_fill_source(fill, asset_by_id),
        "confidence": fill.confidence,
    }


def _preview_asset_summary_payload(state) -> dict:
    assets = state.assets.assets if state.assets is not None else ()
    preview_assets = tuple(asset for asset in assets if asset.metadata.get("preview") is True)
    creator_media_count = sum(1 for asset in preview_assets if asset.metadata.get("creator_media") is True)
    synthetic_count = sum(1 for asset in preview_assets if asset.metadata.get("synthetic_placeholder") is True)
    return {
        "visual": len(preview_assets),
        "creator_media": creator_media_count,
        "synthetic": synthetic_count,
    }


def _with_preview_placeholder_assets(context: PipelineContext, state, *, settings: dict):
    timing = _preview_timing_plan(state)
    state = TimingStage().run(context, state.with_timing(timing))
    agents = _v2_agent_registry_for_settings(settings, project_settings(click.get_current_context()))
    state = ClipPlanningStage(agents=agents).run(context, state)
    state = VisualStage(agents=agents).run(context, state)
    if state.assets is None:
        return state
    preview_assets = tuple(_preview_asset_for_request(request) for request in state.assets.requests)
    return state.with_assets(
        AssetPlan(
            requests=state.assets.requests,
            assets=(*state.assets.assets, *preview_assets),
            metadata={
                **state.assets.metadata,
                "preview_placeholder_assets": True,
                "preview_placeholder_asset_count": len(preview_assets),
                "preview_creator_media_count": sum(
                    1 for asset in preview_assets if asset.metadata.get("creator_media") is True
                ),
                "preview_synthetic_media_count": sum(
                    1 for asset in preview_assets if asset.metadata.get("synthetic_placeholder") is True
                ),
            },
        )
    )


def _preview_timing_plan(state) -> TimingPlan:
    duration_sec = round(
        sum(scene.estimated_duration_sec or 3.0 for scene in state.scenes),
        2,
    )
    voiceover = VoiceoverPlan(
        asset_id="voiceover-main",
        path="cache/assets/voiceover/voiceover.preview.txt",
        duration_sec=duration_sec,
        provider="preview",
        voice_id="preview",
        metadata={"preview": True, "placeholder": True},
    )
    return TimingPlan(
        duration_sec=duration_sec,
        source="estimate",
        voiceover=voiceover,
        metadata={"stage": "preview", "preview": True},
    )


def _preview_asset_for_request(request) -> AssetRef:
    suffix = ".mp4" if request.kind == "video" else ".png"
    source_path = _preview_request_source_path(request)
    is_creator_media = source_path is not None
    return AssetRef(
        asset_id=request.request_id,
        kind=request.kind,
        path=source_path or f"cache/assets/{request.kind}/{request.request_id}.preview{suffix}",
        scene_id=request.scene_id,
        beat_id=request.beat_id,
        status="selected",
        duration_sec=request.duration_sec,
        metadata={
            "preview": True,
            "placeholder": True,
            "creator_media": is_creator_media,
            "synthetic_placeholder": not is_creator_media,
            "source": "creator_media" if is_creator_media else "template_preview",
            **({"source_path": source_path} if source_path else {}),
            "prompt": request.prompt,
        },
    )


def _preview_request_source_path(request) -> str | None:
    for key in ("source_path", "local_path", "image_path", "video_path"):
        value = request.metadata.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _print_preview_asset_summary(state) -> None:
    assets = state.assets.assets if state.assets is not None else ()
    preview_assets = tuple(asset for asset in assets if asset.metadata.get("preview") is True)
    if not preview_assets:
        return
    creator_media_count = sum(1 for asset in preview_assets if asset.metadata.get("creator_media") is True)
    synthetic_count = sum(1 for asset in preview_assets if asset.metadata.get("synthetic_placeholder") is True)
    click.echo(
        "preview assets: "
        f"visual={len(preview_assets)} creator_media={creator_media_count} synthetic={synthetic_count}"
    )


def _exit_for_preview_strictness(*, strict: bool, readiness: dict, emit: bool = True) -> None:
    if not strict or readiness.get("status") == "ready":
        return
    if emit:
        click.secho(f"template preview strict gate failed: {readiness.get('status', 'unknown')}", fg="red")
        for action in readiness.get("actions") or ():
            click.echo(f"required action: {action}")
    raise SystemExit(1)


def _print_preview_readiness(readiness: dict) -> None:
    click.echo(
        "readiness: "
        f"{readiness['status']} blockers={readiness['blocker_count']} "
        f"warnings={readiness['warning_count']} actions={readiness['action_count']}"
    )


def _print_preview_scene_coverage(coverage: dict) -> None:
    click.echo(
        "scene coverage: "
        f"{coverage['status']} scenes={coverage['scene_count']} assigned={coverage['assigned_scene_count']} "
        f"missing={coverage['missing_count']} duplicate={coverage['duplicate_count']} "
        f"orphaned={coverage['orphaned_count']}"
    )
    if coverage["missing_scene_ids"]:
        click.echo(f"missing scenes: {', '.join(coverage['missing_scene_ids'])}")
    if coverage["duplicate_scene_ids"]:
        click.echo(f"duplicate scenes: {', '.join(coverage['duplicate_scene_ids'])}")
    if coverage["orphaned_scene_ids"]:
        click.echo(f"orphaned assignments: {', '.join(coverage['orphaned_scene_ids'])}")


def _print_preview_slot_coverage(coverage: dict) -> None:
    click.echo(
        "slot coverage: "
        f"required={coverage['required_count']} filled={coverage['filled_required_count']} "
        f"missing_required={coverage['missing_required_count']} optional_missing={coverage['missing_optional_count']}"
    )
    for kind in slot_coverage_kind_order():
        item = coverage["by_kind"].get(kind)
        if item is None:
            continue
        click.echo(
            "  "
            f"{kind}: required={item['required']} filled_required={item['filled_required']} "
            f"missing_required={item['missing_required']} optional_missing={item['missing_optional']}"
        )


def _print_preview_asset_source_coverage(coverage: dict) -> None:
    by_source = coverage["by_source"]
    click.echo(
        "asset source coverage: "
        f"filled={coverage['filled_slot_count']} "
        f"creator_media={by_source.get('creator_media', {}).get('count', 0)} "
        f"synthetic_preview={by_source.get('synthetic_preview', {}).get('count', 0)} "
        f"voiceover={by_source.get('voiceover', {}).get('count', 0)} "
        f"text={by_source.get('text', {}).get('count', 0)} "
        f"literal={by_source.get('literal', {}).get('count', 0)}"
    )


def _print_preview_fix_suggestions(readiness: dict) -> None:
    for fix in readiness.get("fixes") or ():
        scene_id = fix.get("scene_id") or "-"
        template_id = fix.get("template_id") or "-"
        slot_id = fix.get("slot_id") or "-"
        click.echo(
            "fix: "
            f"{fix.get('kind', 'unknown')} scene={scene_id} template={template_id} "
            f"slot={slot_id} - {fix.get('message', '')}"
        )


def _print_preview_creative_director_summary(metadata: dict) -> None:
    creative = metadata.get("creative_director") if isinstance(metadata.get("creative_director"), dict) else {}
    if creative.get("used") is not True:
        return
    preferred_template_id = creative.get("preferred_template_id") or "-"
    preferred_tags = ", ".join(creative.get("preferred_tags") or ()) or "-"
    avoided = ", ".join(creative.get("avoid_template_ids") or ()) or "-"
    click.echo(
        "  creative director: "
        f"template={preferred_template_id} tags={preferred_tags} avoided={avoided}"
    )


def _print_preview_recommendation_warnings(assignment) -> None:
    for warning in build_template_recommendation_warnings(assignment):
        click.echo(f"  recommendation warning: {warning['code']} - {warning['message']}")


def _print_preview_slot_summary(metadata: dict) -> None:
    required = _metadata_items(metadata, "required_slot_ids")
    optional = _metadata_items(metadata, "optional_slot_ids")
    filled = _metadata_items(metadata, "filled_slot_ids")
    missing_required = _metadata_items(metadata, "missing_required_slot_ids")
    missing_optional = _metadata_items(metadata, "missing_optional_slot_ids")
    click.echo(
        "  slots: "
        f"required={len(required)} optional={len(optional)} filled={len(filled)} "
        f"missing_required={len(missing_required)} missing_optional={len(missing_optional)}"
    )
    if missing_required:
        click.echo(f"  missing required: {', '.join(missing_required)}")
    if missing_optional:
        click.echo(f"  missing optional: {', '.join(missing_optional)}")


def _print_preview_slot_details(assignment, state) -> None:
    asset_by_id = {
        asset.asset_id: asset
        for asset in (state.assets.assets if state.assets is not None else ())
    }
    if not assignment.slot_fills:
        click.echo("  slot details: none")
        return
    for fill in assignment.slot_fills:
        source = slot_fill_source(fill, asset_by_id)
        asset_id = fill.asset_id or "-"
        value = _short_preview_value(fill.value)
        click.echo(
            f"  slot {fill.slot_id} [{fill.kind}]: source={source} "
            f"asset={asset_id} value={value}"
        )


def _short_preview_value(value: str) -> str:
    text = str(value).replace("\n", " ").strip()
    if len(text) <= 80:
        return text
    return f"{text[:77]}..."


def _metadata_items(metadata: dict, key: str) -> tuple[str, ...]:
    value = metadata.get(key)
    if isinstance(value, (list, tuple)):
        return tuple(str(item) for item in value)
    return ()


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
    elif plan_name == "template-plan":
        click.echo(f"{label}: {len(data.get('assignments', []))} assignment(s)")
        _print_creative_director_template_summary(data)
        _print_persisted_template_routing_summary(data)
    elif plan_name == "plan-quality":
        _print_plan_quality_command_summary(data, label=label)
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


def _print_plan_quality_command_summary(plan_quality: dict, *, label: str = "plan quality") -> None:
    if not isinstance(plan_quality, dict) or not plan_quality:
        click.echo(f"{label}: missing")
        return
    status = plan_quality.get("status") or "unknown"
    findings = plan_quality.get("findings") if isinstance(plan_quality.get("findings"), list) else []
    error_count = sum(1 for item in findings if isinstance(item, dict) and item.get("severity") == "error")
    warning_count = sum(1 for item in findings if isinstance(item, dict) and item.get("severity") == "warning")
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


def _print_creative_director_template_summary(template_plan: dict) -> None:
    metadata = template_plan.get("metadata") if isinstance(template_plan.get("metadata"), dict) else {}
    used_count = int(metadata.get("creative_director_used_count") or 0)
    recommended_count = int(metadata.get("creative_director_recommended_count") or 0)
    avoided_count = int(metadata.get("creative_director_avoided_template_count") or 0)
    if not any((used_count, recommended_count, avoided_count)):
        return
    click.echo(
        "creative director templates: "
        f"used={used_count}, recommended={recommended_count}, avoided={avoided_count}"
    )


def _print_persisted_template_routing_summary(template_plan: dict) -> None:
    assignments = template_plan.get("assignments")
    if not isinstance(assignments, list):
        return
    for assignment in assignments[:5]:
        if not isinstance(assignment, dict):
            continue
        metadata = assignment.get("metadata") if isinstance(assignment.get("metadata"), dict) else {}
        explanation = metadata.get("routing_explanation") if isinstance(metadata.get("routing_explanation"), dict) else {}
        if not explanation:
            continue
        scene_id = assignment.get("scene_id") or "-"
        template_id = explanation.get("selected_template_id") or assignment.get("template_id") or "-"
        renderer = explanation.get("selected_renderer") or assignment.get("renderer") or "-"
        selection_kind = explanation.get("selection_kind") or metadata.get("selection_kind") or "scored"
        score = explanation.get("selected_score", metadata.get("route_score", 0))
        policy = ", ".join(_metadata_items(explanation, "renderer_preference")) or "-"
        click.echo(
            f"template route: scene={scene_id} template={template_id} "
            f"renderer={renderer} selected_by={selection_kind} score={score} policy={policy}"
        )
        candidates = explanation.get("candidates")
        if isinstance(candidates, list) and candidates:
            top = []
            for candidate in candidates[:3]:
                if not isinstance(candidate, dict):
                    continue
                top.append(
                    f"{candidate.get('template_id', '-')}[{candidate.get('renderer', '-')}]="
                    f"{candidate.get('score', 0)}"
                )
            if top:
                click.echo(f"template route candidates: {', '.join(top)}")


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
    placeholder_count = sum(1 for asset in media_assets if _metadata(asset).get("placeholder") is True)
    fallback_count = sum(1 for asset in media_assets if _metadata(asset).get("import_fallback_reason"))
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
        source_path = metadata.get("source_path") or _metadata(request).get("source_path") or request.get("source_path")
        consumed_by = ", ".join(consumers.get(asset_id, ())) or "-"
        provider = metadata.get("provider") or "-"
        click.echo(
            f"- {asset_id} [{kind}] {status} provider={provider} "
            f"cache={cached_path} source={source_path or '-'} consumed_by={consumed_by}"
        )


def _print_media_source_report_summary(context: PipelineContext, *, report_path: Path | None = None) -> None:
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
    selected = metadata.get("selected_asset_ids") if isinstance(metadata.get("selected_asset_ids"), dict) else {}
    click.echo(
        "visual quality: "
        f"decisions={len(decisions)} statuses={_format_counts(statuses)} "
        f"reviewer={metadata.get('reviewer', '-')} repairs={metadata.get('repair_attempt_count', 0)} "
        f"selected_repairs={len(selected)}"
    )
    unresolved = [
        str(item.get("asset_id") or "-")
        for item in decisions
        if item.get("status") not in {"approved"} and str(item.get("asset_id") or "").split("--repair-", 1)[0] not in selected
    ]
    if unresolved:
        click.echo(f"visual quality unresolved: {', '.join(unresolved[:8])}")


def _print_audio_mix_summary(context: PipelineContext) -> None:
    path = context.cache.review_artifact("audio-mix")
    if not path.exists():
        return
    data = _read_json(path)
    inputs = [item for item in data.get("inputs", []) if isinstance(item, dict)]
    kinds = _counts(item.get("kind", "unknown") for item in inputs)
    layers = _counts(item.get("sound_layer", "unknown") for item in inputs if item.get("sound_layer"))
    click.echo(
        "audio mix: "
        f"status={data.get('status', 'unknown')} inputs={len(inputs)} kinds={_format_counts(kinds)} "
        f"layers={_format_counts(layers) if layers else '-'} "
        f"output={context.project.relative_path(Path(str(data.get('output_path')))) if data.get('output_path') else '-'}"
    )


def _print_publish_gate_summary(context: PipelineContext) -> None:
    path = context.cache.review_artifact("human-approval")
    data = _read_json(path) if path.exists() else {}
    decision = data.get("decision") if data.get("decision") in {"approve", "approve_with_notes", "revision_requested"} else None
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
    failed = report.get("failed_required_checks") if isinstance(report.get("failed_required_checks"), (list, tuple)) else ()
    for check in list(failed)[:5]:
        if isinstance(check, dict):
            click.echo(f"- failed: {check.get('label', check.get('id', '-'))} ({check.get('detail', '-')})")


def _print_scene_template_contract_summary(context: PipelineContext) -> None:
    path = context.cache.plan_artifact("scene-template-contract")
    if not path.exists():
        return
    data = _read_json(path)
    click.echo(
        "scene-template contract: "
        f"{data.get('scene_count', 0)} scene(s), "
        f"issues={data.get('issue_count', 0)}, "
        f"ready={str(bool(data.get('ready'))).lower()}, "
        f"report={context.project.relative_path(path)}"
    )


def _print_template_readiness_summary(context: PipelineContext, *, include_fixes: bool = False) -> None:
    path = context.cache.plan_artifact("template-readiness")
    if not path.exists():
        return
    data = _read_json(path)
    readiness = data.get("readiness") if isinstance(data.get("readiness"), dict) else {}
    click.echo(
        "template readiness: "
        f"{readiness.get('status', 'unknown')}, "
        f"actions={readiness.get('action_count', 0)}, "
        f"warnings={data.get('warning_count', 0)}, "
        f"report={context.project.relative_path(path)}"
    )
    scene_coverage = data.get("scene_coverage") if isinstance(data.get("scene_coverage"), dict) else {}
    if scene_coverage:
        click.echo(
            "template scene coverage: "
            f"{scene_coverage.get('status', 'unknown')} "
            f"scenes={scene_coverage.get('scene_count', 0)} "
            f"assigned={scene_coverage.get('assigned_scene_count', 0)} "
            f"missing={scene_coverage.get('missing_count', 0)} "
            f"duplicate={scene_coverage.get('duplicate_count', 0)} "
            f"orphaned={scene_coverage.get('orphaned_count', 0)}"
        )
    slot_coverage = data.get("slot_coverage") if isinstance(data.get("slot_coverage"), dict) else {}
    if slot_coverage:
        click.echo(
            "template slot coverage: "
            f"{slot_coverage.get('status', 'unknown')} "
            f"required={slot_coverage.get('required_count', 0)} "
            f"filled={slot_coverage.get('filled_required_count', 0)} "
            f"missing_required={slot_coverage.get('missing_required_count', 0)} "
            f"optional_missing={slot_coverage.get('missing_optional_count', 0)}"
        )
    source_coverage = data.get("asset_source_coverage") if isinstance(data.get("asset_source_coverage"), dict) else {}
    by_source = source_coverage.get("by_source") if isinstance(source_coverage.get("by_source"), dict) else {}
    if source_coverage:
        click.echo(
            "template asset sources: "
            f"filled={source_coverage.get('filled_slot_count', 0)} "
            f"creator_media={by_source.get('creator_media', {}).get('count', 0)} "
            f"synthetic_preview={by_source.get('synthetic_preview', {}).get('count', 0)} "
            f"voiceover={by_source.get('voiceover', {}).get('count', 0)} "
            f"text={by_source.get('text', {}).get('count', 0)} "
            f"literal={by_source.get('literal', {}).get('count', 0)}"
        )
    if include_fixes and readiness.get("status") != "ready":
        _print_template_readiness_failure_fixes(data)


def _print_template_readiness_failure_fixes(report: dict) -> None:
    readiness = report.get("readiness") if isinstance(report.get("readiness"), dict) else {}
    fixes = readiness.get("fixes") if isinstance(readiness.get("fixes"), list) else []
    if not fixes:
        return
    click.echo("template readiness fixes:")
    for fix in fixes[:8]:
        if not isinstance(fix, dict):
            continue
        scene_id = fix.get("scene_id") or "-"
        template_id = fix.get("template_id") or "-"
        slot_id = fix.get("slot_id") or "-"
        message = fix.get("message") or "Template readiness fix is required."
        click.echo(
            "template fix: "
            f"{fix.get('kind', 'unknown')} scene={scene_id} template={template_id} "
            f"slot={slot_id} - {message}"
        )
    remaining = len(fixes) - 8
    if remaining > 0:
        click.echo(f"template fix: {remaining} more fix(es) in template-readiness.json")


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


def _print_ae_handoff_summary(context: PipelineContext) -> None:
    handoffs = _ae_handoff_files(context)
    if not handoffs:
        return
    click.echo(f"ae handoffs: {len(handoffs)}")
    for path in handoffs:
        try:
            data = _read_json(path)
        except (OSError, json.JSONDecodeError):
            click.echo(f"- {context.project.relative_path(path)}: unreadable")
            continue
        job_id = data.get("job_id") or "-"
        scene_id = data.get("scene_id") or "-"
        template_id = data.get("template_id") or "-"
        status = data.get("status") or "-"
        slot_count = len(data.get("template_slots", ())) if isinstance(data.get("template_slots"), list) else 0
        click.echo(
            f"- {context.project.relative_path(path)}: "
            f"job={job_id} scene={scene_id} template={template_id} status={status} slots={slot_count}"
        )


def _ae_handoff_files(context: PipelineContext) -> tuple[Path, ...]:
    if not context.project.renders_dir.exists():
        return ()
    return tuple(sorted(context.project.renders_dir.glob("*.handoff.json")))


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
        "episode": "episode-plan.json",
        "editorial": "editorial-plan.json",
        "script": "script-plan.json",
        "scene": "scene-plan.json",
        "plan_quality": "plan-quality.json",
        "voiceover": "timing-plan.json",
        "timing": "timing-plan.json",
        "clip_planning": "clip-plan.json",
        "template_direction": "template-direction-plan.json",
        "visual": "asset-plan.json",
        "continuity": "continuity-plan.json",
        "sound": "asset-plan.json",
        "asset_decisions": "asset-decision-plan.json",
        "assets": "asset-plan.json",
        "visual_quality": "visual-quality-plan.json",
        "visual_repair": "visual-quality-plan.json",
        "template": "template-plan.json",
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
    if stage_name is None:
        return "no next stage is available; run `obify inspect` to confirm completion."
    flags = resume_option_flags_for_stage(stage_name)
    if flags:
        return f"retry the recommended command with {' '.join(flags)} if the stage should execute now."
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
        "editorial",
        "script",
        "timing",
        "assets",
        "templates",
        "render",
        "assembly",
        "review",
    ):
        if getattr(state, name) is not None:
            names.append(name)
    if state.scenes:
        names.append("scenes")
    return ", ".join(names) if names else "empty"
