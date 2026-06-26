from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlparse

import click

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
from obify.templates.ae_v2 import AETemplateError, approve_trust, assess_security, load_package, validate_mapping


v2_group = cli


@v2_group.group(name="templates")
def v2_templates_group() -> None:
    """Inspect template libraries."""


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


@v2_group.group(name="review")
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
        suffix = " with research dossier" if with_research else ""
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
    click.echo(f"errors: {report.metadata.get('error_count', 0)}")
    for finding in report.findings:
        artifact = f" artifact={finding.artifact}" if finding.artifact else ""
        click.echo(f"- {finding.severity}: {finding.message}{artifact}")
        if finding.fix_hint:
            click.echo(f"  fix: {finding.fix_hint}")
    if not report.passed:
        raise SystemExit(1)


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
    """Discover a source-grounding dossier with Tavily."""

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
        click.echo("next: obify research normalize <episode>")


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
@click.option("--report-type", default="research_report", show_default=True)
@click.option("--tone", default=None, help="Optional GPT Researcher report tone.")
@click.option("--timeout-sec", type=click.IntRange(30, 3600), default=None, help="Optional deep research timeout.")
@click.pass_context
def v2_research_deep_cmd(
    ctx: click.Context,
    episode: Path,
    query: str | None,
    report_type: str,
    tone: str | None,
    timeout_sec: int | None,
) -> None:
    """Run GPT Researcher and persist a deep-research intermediate dossier."""

    system_settings = project_settings(ctx)
    settings = _v2_project_settings(episode)
    provider = GPTResearcherProvider(
        query=query,
        report_type=report_type,
        tone=tone,
        timeout_sec=timeout_sec,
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
        voiceover_provider=_v2_voiceover_provider_for_settings(settings, system_settings),
        visual_quality_reviewer=_v2_visual_quality_reviewer_for_settings(settings, system_settings, episode),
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
        "pipeline: research -> production_brief -> editorial -> script -> scene -> voiceover -> timing -> clip_planning -> template_direction -> visual -> character_reference -> continuity -> sound "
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
    selected_title = title or _string_or_none(config.get("title")) or project.name
    selected_prompt = (
        prompt_text
        or _string_or_none(v2_config.get("prompt"))
        or _string_or_none(config.get("prompt"))
        or _project_story_text(project)
        or selected_title
    )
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
        "research_need",
        "source_constraints",
        "target_duration_sec",
        "tone",
        "visual_style",
        "research",
        "research_dossier",
        "agents",
        "clip_planning",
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


def _project_story_text(project: Path) -> str | None:
    story_path = project / "story.md"
    if not story_path.exists():
        return None
    text = story_path.read_text(encoding="utf-8").strip()
    return text or None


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
    if policy is not None and policy.image.model:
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
    provider = None
    query = None
    max_results = 8
    search_depth = "advanced"
    report_type = "research_report"
    tone = None
    timeout_sec = None
    if isinstance(research, dict):
        provider = _string_or_none(research.get("provider"))
        query = _string_or_none(research.get("query"))
        report_type = _string_or_none(research.get("report_type")) or report_type
        tone = _string_or_none(research.get("tone"))
        raw_timeout = research.get("timeout_sec")
        if isinstance(raw_timeout, int) and raw_timeout >= 30:
            timeout_sec = raw_timeout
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
            timeout_sec=timeout_sec,
            openai_api_key=system_settings.providers.openai.api_key,
            anthropic_api_key=system_settings.providers.anthropic.api_key,
            tavily_api_key=system_settings.providers.tavily.api_key,
        )
    if provider != "tavily":
        raise click.ClickException(f"unsupported research.provider: {provider}")
    return TavilyResearchProvider(
        api_key=system_settings.providers.tavily.api_key,
        query=query,
        max_results=max_results,
        search_depth=search_depth,
    )


def _v2_voiceover_provider_for_settings(settings: dict, system_settings):
    policy = settings.get("generation_policy")
    if policy is None or not policy.voice.voice_id or not policy.voice.model:
        return None
    return ElevenLabsVoiceoverProvider(
        client=ElevenLabsHttpVoiceClient(api_key=system_settings.providers.elevenlabs.api_key),
        voice_id=policy.voice.voice_id,
        model=policy.voice.model,
    )


def _v2_visual_quality_reviewer_for_settings(settings: dict, system_settings, project: Path):
    policy = settings.get("generation_policy")
    if policy is None or policy.visual_quality.provider != "openai" or not policy.visual_quality.model:
        return None
    return OpenAIVisionQualityReviewer(
        client=OpenAIResponsesVisionClient(api_key=system_settings.providers.openai.api_key),
        model=policy.visual_quality.model,
        project_root=project,
    )


def _v2_visual_quality_enforced(settings: dict) -> bool:
    policy = settings.get("generation_policy")
    return bool(policy and policy.visual_quality.enforce)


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
        registry = _with_model_backed_agents(registry, agents_config, system_settings)
    return registry if registry.agents else None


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
        raise click.ClickException("agents.provider must be openai, anthropic, or claude")
    roles = _configured_agent_roles(agents_config)
    if not roles:
        return registry
    if system_settings is None:
        raise click.ClickException("configured model-backed agents require global settings")
    default_model = _string_or_none(agents_config.get("model"))
    if default_model is None:
        raise click.ClickException("agents.model is required when model-backed agents are enabled")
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
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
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
):
    settings = _v2_project_settings(episode, production_mode=production_mode)
    readiness_policy = load_readiness_policy(settings)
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
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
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
        click.echo(json.dumps(payload, indent=2))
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
    click.echo(
        "audio mix: "
        f"status={data.get('status', 'unknown')} inputs={len(inputs)} kinds={_format_counts(kinds)} "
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
        "episode": "episode-plan.json",
        "editorial": "editorial-plan.json",
        "script": "script-plan.json",
        "scene": "scene-plan.json",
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
