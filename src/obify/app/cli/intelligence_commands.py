"""YouTube intelligence and strategy CLI commands."""

from __future__ import annotations

import json
import re
from dataclasses import asdict

from pathlib import Path
from typing import Callable, TypeVar

import click
import yaml

from obify.agents.runtime import agent_fallback_policy, agent_timeout_sec
from obify.app.cli.root import cli, project_settings
from obify.app.projects import agent_prompt_override, load_project_config
from obify.app.settings import default_settings_path
from obify.intelligence import (
    EXPERIMENT_CATEGORIES,
    EXPERIMENT_METRICS,
    ChannelStrategyValidationError,
    DiscoveryInputError,
    ExperimentError,
    IntelligenceHardeningError,
    IntelligenceResourceLimitError,
    MemoryDocumentValidationError,
    OpportunityPreviewStoreError,
    PreviewSelectionError,
    OpportunityScoringError,
    PostmortemError,
    RecommendationError,
    RecommendationOptions,
    RecommendationQueueError,
    StrategyLessonStoreError,
    YouTubeCsvImportError,
    audit_intelligence_channel,
    build_episode_postmortem,
    build_pilot_readiness_report,
    build_strategy_quality_report,
    channel_memory_summary,
    conclude_experiment,
    configured_opportunity_weights,
    create_experiment,
    decide_strategy_lesson,
    import_youtube_studio_csv,
    latest_video_snapshot,
    load_channel_memory,
    load_discovery_result,
    load_experiments,
    load_next_video_queue,
    load_opportunity_previews,
    is_market_preview_candidate,
    load_performance_snapshots,
    load_strategy_lessons,
    migrate_intelligence_documents,
    next_video_queue_path,
    opportunity_preview_path,
    parse_variant,
    recover_intelligence_store,
    refresh_learning_lifecycle,
    select_next_video_opportunity,
    select_previewed_opportunity,
    select_topic_opportunity,
    strategy_quality_payload,
    write_episode_postmortem,
    write_opportunity_previews,
)
from obify.intelligence.youtube.owner import (
    GoogleOwnerYouTubeAuthorizer,
    KeyringOwnerCredentialStore,
    OwnerAnalyticsApiError,
    OwnerAnalyticsSyncError,
    OwnerAnalyticsSyncOptions,
    OwnerConnectionError,
    OwnerCredentialStoreError,
    OwnerOAuthError,
    build_owner_analytics_api,
    connect_owner_youtube,
    disconnect_owner_youtube,
    load_latest_owner_geography,
    load_owner_sync_state,
    load_reusable_owner_sync,
    owner_connection_status,
    require_owner_credential_session,
    sync_owner_analytics,
)
from obify.intelligence.market import (
    MarketComplianceError,
    MarketOpportunityDecisionError,
    OpportunityPreviewError,
    OpportunityPreviewOptions,
    build_opportunity_previews,
    load_market_evidence_map,
    load_market_profile,
    load_market_signal_set,
    resolve_market_analysis_access,
)
from obify.intelligence.strategy.recommendation_service import build_channel_recommendations

from obify.intelligence.market.collection.store import (
    MarketStoreError,
)
from obify.storage import ChannelRef

T = TypeVar("T")

_CLI_ERRORS = (
    ChannelStrategyValidationError,
    DiscoveryInputError,
    ExperimentError,
    IntelligenceHardeningError,
    IntelligenceResourceLimitError,
    MarketComplianceError,
    MarketOpportunityDecisionError,
    MarketStoreError,
    MemoryDocumentValidationError,
    OpportunityPreviewError,
    OpportunityPreviewStoreError,
    PreviewSelectionError,
    OpportunityScoringError,
    OwnerAnalyticsApiError,
    OwnerAnalyticsSyncError,
    OwnerConnectionError,
    OwnerCredentialStoreError,
    OwnerOAuthError,
    PostmortemError,
    RecommendationError,
    RecommendationQueueError,
    StrategyLessonStoreError,
    YouTubeCsvImportError,
    OSError,
    UnicodeError,
    ValueError,
)


def _friendly(action: Callable[[], T]) -> T:
    try:
        return action()
    except _CLI_ERRORS as exc:
        raise click.ClickException(str(exc)) from exc


def _channel_ref(ctx: click.Context, channel_id: str) -> ChannelRef:
    slug = channel_id.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", slug):
        raise click.BadParameter("channel id must be a simple folder name")
    root = project_settings(ctx).content_root / "channels" / slug
    if not root.exists():
        raise click.ClickException(
            f"channel does not exist: {root}. Run: obify init channel {slug}"
        )
    return ChannelRef(root=root, channel_id=slug)


def _channel_memory(ctx: click.Context, channel_id: str):
    channel = _channel_ref(ctx, channel_id)
    config = load_project_config(channel.root / "videos" / "__strategy__").channel_config
    intelligence = config.get("intelligence")
    strategy_path = intelligence.get("strategy_path") if isinstance(intelligence, dict) else None
    memory = _friendly(
        lambda: load_channel_memory(
            channel,
            strategy_path=strategy_path if isinstance(strategy_path, str) else None,
        )
    )
    if memory is None:
        raise click.ClickException(f"channel strategy is missing: {channel.default_strategy_path}")
    return channel, memory


@cli.group(name="youtube")
def youtube_group() -> None:
    """Connect and import creator-owned YouTube evidence."""


def _owner_authorizer():
    return GoogleOwnerYouTubeAuthorizer()


def _owner_credential_store():
    return KeyringOwnerCredentialStore()


def _owner_analytics_api(credential_json: str, *, num_retries: int):
    return build_owner_analytics_api(credential_json, num_retries=num_retries)


@youtube_group.command(name="connect")
@click.argument("channel_id")
@click.option(
    "--client-secrets",
    type=click.Path(dir_okay=False, path_type=Path),
    default=None,
    help="Override the global Google OAuth desktop client JSON path.",
)
@click.option("--replace", is_flag=True, help="Replace an existing or incomplete connection.")
@click.pass_context
def youtube_connect_cmd(
    ctx: click.Context,
    channel_id: str,
    client_secrets: Path | None,
    replace: bool,
) -> None:
    """Connect a creator-owned YouTube channel through Google OAuth."""

    channel = _channel_ref(ctx, channel_id)
    loaded_profile = _friendly(lambda: load_market_profile(channel))
    if loaded_profile is None or loaded_profile.profile.own_channel_id is None:
        raise click.ClickException(
            "Set own_channel_id in strategy/market-profile.yaml before connecting YouTube."
        )
    settings = project_settings(ctx)
    client_file = (
        client_secrets
        or settings.youtube.owner.client_secrets_file
        or _discover_owner_client_secrets(ctx)
    )
    if client_file is None:
        expected_path = _owner_config_directory(ctx) / "youtube-oauth-client.json"
        raise click.ClickException(
            "No Google OAuth Desktop client JSON was found. Download it to "
            f"{expected_path}, configure youtube.owner.client_secrets_file, or pass "
            "--client-secrets."
        )

    click.echo("Opening Google authorization in your browser...")
    connection = _friendly(
        lambda: connect_owner_youtube(
            channel,
            expected_channel_id=loaded_profile.profile.own_channel_id or "",
            client_secrets_file=client_file,
            authorizer=_owner_authorizer(),
            credential_store=_owner_credential_store(),
            replace_existing=replace,
        )
    )
    click.secho(f"Connected YouTube channel: {connection.channel_title}", fg="green")
    click.echo(f"channel id: {connection.youtube_channel_id}")
    click.echo("access: read-only analytics")
    click.echo("credential: Windows Credential Manager")


def _discover_owner_client_secrets(ctx: click.Context) -> Path | None:
    directory = _owner_config_directory(ctx)
    preferred = directory / "youtube-oauth-client.json"
    try:
        if preferred.is_file():
            if _is_google_desktop_oauth_client(preferred):
                return preferred
            raise click.ClickException(
                f"{preferred} is not a valid Google OAuth Desktop client JSON."
            )
        candidates = tuple(
            sorted(
                path
                for path in directory.glob("*.json")
                if path.is_file() and _is_google_desktop_oauth_client(path)
            )
        )
    except OSError as exc:
        raise click.ClickException(
            f"Could not inspect the Obify config directory {directory}: {exc}"
        ) from exc
    if len(candidates) == 1:
        return candidates[0]
    if len(candidates) > 1:
        names = ", ".join(path.name for path in candidates)
        raise click.ClickException(
            "Multiple Google OAuth Desktop client files were found in "
            f"{directory}: {names}. Rename the intended file to "
            "youtube-oauth-client.json or pass --client-secrets."
        )
    return None


def _owner_config_directory(ctx: click.Context) -> Path:
    configured = ctx.find_root().params.get("settings_path")
    settings_path = Path(configured) if configured is not None else default_settings_path()
    return settings_path.expanduser().resolve().parent


def _is_google_desktop_oauth_client(path: Path) -> bool:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeError):
        return False
    installed = payload.get("installed") if isinstance(payload, dict) else None
    if not isinstance(installed, dict):
        return False
    required = ("client_id", "client_secret", "auth_uri", "token_uri")
    return all(
        isinstance(installed.get(key), str) and installed[key].strip()
        for key in required
    )


@youtube_group.command(name="sync")
@click.argument("channel_id")
@click.option(
    "--days",
    type=click.IntRange(1, 3650),
    default=None,
    help="Override the configured rolling lookback window.",
)
@click.option("--start-date", default=None, help="Custom window start in YYYY-MM-DD.")
@click.option("--end-date", default=None, help="Custom window end in YYYY-MM-DD.")
@click.option("--refresh", is_flag=True, help="Download the current window again.")
@click.option("--json", "as_json", is_flag=True, help="Print a prompt-free JSON result.")
@click.pass_context
def youtube_sync_cmd(
    ctx: click.Context,
    channel_id: str,
    days: int | None,
    start_date: str | None,
    end_date: str | None,
    refresh: bool,
    as_json: bool,
) -> None:
    """Synchronize read-only performance data for the owned channel."""

    channel = _channel_ref(ctx, channel_id)
    settings = project_settings(ctx)
    credential_store = _owner_credential_store()
    session = _friendly(
        lambda: require_owner_credential_session(
            channel,
            credential_store=credential_store,
        )
    )
    options = OwnerAnalyticsSyncOptions(
        lookback_days=days or settings.youtube.owner.lookback_days,
        reporting_lag_days=settings.youtube.owner.reporting_lag_days,
        max_videos=settings.youtube.owner.max_videos,
        start_date=start_date,
        end_date=end_date,
        refresh=refresh,
    )
    result = _friendly(
        lambda: load_reusable_owner_sync(
            channel,
            connection=session.connection,
            options=options,
        )
    )
    if result is None:
        api = _friendly(
            lambda: _owner_analytics_api(
                session.credential_json,
                num_retries=settings.youtube.max_retries,
            )
        )
        progress = None if as_json else lambda message: click.echo(f"- {message}")
        try:
            result = _friendly(
                lambda: sync_owner_analytics(
                    channel,
                    connection=session.connection,
                    api=api,
                    options=options,
                    progress=progress,
                )
            )
            _friendly(
                lambda: credential_store.set(
                    session.connection.credential_username,
                    api.credential_json(),
                )
            )
        finally:
            api.close()

    payload = {
        "status": "reused" if result.reused else "synced",
        "channel_id": channel.channel_id,
        "youtube_channel_id": session.connection.youtube_channel_id,
        "sync_id": result.sync_id,
        "captured_at": result.captured_at,
        "start_date": result.start_date,
        "end_date": result.end_date,
        "observation_window": result.observation_window,
        "video_count": len(result.snapshots),
        "country_count": len(result.geography.countries),
        "manifest_path": channel.relative_path(result.manifest_path),
    }
    if as_json:
        click.echo(json.dumps(payload, indent=2, sort_keys=True))
        return
    action = "reused" if result.reused else "synchronized"
    click.secho(f"YouTube owner analytics {action}: {channel.channel_id}", fg="green")
    click.echo(f"window: {result.start_date} through {result.end_date}")
    click.echo(f"videos: {len(result.snapshots)}")
    click.echo(f"countries: {len(result.geography.countries)}")
    click.echo(f"manifest: {result.manifest_path}")


@youtube_group.command(name="status")
@click.argument("channel_id")
@click.option("--json", "as_json", is_flag=True, help="Print connection status as JSON.")
@click.pass_context
def youtube_status_cmd(ctx: click.Context, channel_id: str, as_json: bool) -> None:
    """Show the local owner-channel OAuth connection status."""

    channel = _channel_ref(ctx, channel_id)
    status = _friendly(
        lambda: owner_connection_status(
            channel,
            credential_store=_owner_credential_store(),
        )
    )
    sync_state = _friendly(lambda: load_owner_sync_state(channel))
    if as_json:
        payload = asdict(status)
        payload["analytics_sync"] = asdict(sync_state) if sync_state is not None else None
        click.echo(json.dumps(payload, indent=2, sort_keys=True))
        return
    color = "green" if status.state == "connected" else "yellow"
    click.secho(f"YouTube owner connection: {status.state}", fg=color)
    if status.connection is not None:
        click.echo(f"channel: {status.connection.channel_title}")
        click.echo(f"channel id: {status.connection.youtube_channel_id}")
        click.echo(f"connected: {status.connection.connected_at}")
    click.echo(status.detail)
    if sync_state is None:
        click.echo("analytics sync: never")
    else:
        click.echo(f"analytics sync: {sync_state.synced_at}")
        click.echo(
            f"last window: {sync_state.start_date} through {sync_state.end_date} "
            f"({sync_state.video_count} videos)"
        )


@youtube_group.command(name="disconnect")
@click.argument("channel_id")
@click.option("--yes", is_flag=True, help="Disconnect without an interactive confirmation.")
@click.pass_context
def youtube_disconnect_cmd(ctx: click.Context, channel_id: str, yes: bool) -> None:
    """Remove the channel OAuth credential without deleting analytics history."""

    channel = _channel_ref(ctx, channel_id)
    if not yes:
        click.confirm(
            f"Disconnect owner analytics for {channel.channel_id}?",
            default=False,
            abort=True,
        )
    result = _friendly(
        lambda: disconnect_owner_youtube(
            channel,
            credential_store=_owner_credential_store(),
        )
    )
    if result.changed:
        click.secho(f"YouTube owner connection removed: {channel.channel_id}", fg="green")
    else:
        click.echo(f"YouTube owner connection was already absent: {channel.channel_id}")
    click.echo("Existing analytics imports and learning history were not deleted.")


@youtube_group.command(name="import-csv")
@click.argument("channel_id")
@click.argument("source_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--captured-at", default=None, help="ISO 8601 capture timestamp. Defaults to now.")
@click.option(
    "--observation-window",
    default=None,
    help="Comparable window such as first_7_days. Overrides a CSV column.",
)
@click.pass_context
def youtube_import_csv_cmd(
    ctx: click.Context,
    channel_id: str,
    source_file: Path,
    captured_at: str | None,
    observation_window: str | None,
) -> None:
    channel = _channel_ref(ctx, channel_id)
    result = _friendly(
        lambda: import_youtube_studio_csv(
            channel,
            source_file,
            captured_at=captured_at,
            observation_window=observation_window,
        )
    )
    click.secho(
        f"youtube CSV {'reused' if result.reused else 'imported'}: {channel.channel_id}",
        fg="green",
    )
    click.echo(f"source: {result.source_sha256}")
    click.echo(f"snapshots: {len(result.snapshots)}")
    for snapshot in result.snapshots:
        click.echo(
            f"- {snapshot.video_id}: {snapshot.snapshot_id} "
            f"window={snapshot.observation_window} completeness={snapshot.completeness}"
        )
    click.echo(f"raw: {result.raw_import_path}")
    click.echo(f"manifest: {result.manifest_path}")


@cli.group(name="strategy")
def strategy_group() -> None:
    """Inspect, improve, and maintain channel intelligence."""


@strategy_group.group(name="market-profile")
def strategy_market_profile_group() -> None:
    """Create and maintain the channel's public-market intelligence profile."""


@strategy_market_profile_group.command(name="init")
@click.argument("channel_id")
@click.option("--niche", required=True, help="The channel niche to investigate.")
@click.option("--audience", required=True, help="The audience this channel serves.")
@click.option(
    "--topic", "seed_topics", multiple=True, help="Seed topic. Repeat for several topics."
)
@click.option(
    "--query", "seed_queries", multiple=True, help="Seed search query. Repeat for several queries."
)
@click.option(
    "--region",
    "regions",
    multiple=True,
    help="Two-letter target region. Repeat for several regions.",
)
@click.option(
    "--format", "formats", multiple=True, type=click.Choice(("long_form", "shorts", "live", "all"))
)
@click.option(
    "--exclude",
    "exclusions",
    multiple=True,
    help="Topic or claim boundary. Repeat for several exclusions.",
)
@click.option(
    "--objective",
    "objectives",
    multiple=True,
    help="Strategy objective. Repeat for several objectives.",
)
@click.option("--horizon-days", type=click.IntRange(min=1, max=3650), default=90, show_default=True)
@click.option("--max-queries", type=click.IntRange(min=1, max=100), default=20, show_default=True)
@click.option(
    "--own-channel-id",
    default=None,
    help="Public YouTube channel ID for this Obify channel's own uploads.",
)
@click.option("--force", is_flag=True, help="Replace the existing market profile.")
@click.pass_context
def strategy_market_profile_init_cmd(
    ctx: click.Context,
    channel_id: str,
    niche: str,
    audience: str,
    seed_topics: tuple[str, ...],
    seed_queries: tuple[str, ...],
    regions: tuple[str, ...],
    formats: tuple[str, ...],
    exclusions: tuple[str, ...],
    objectives: tuple[str, ...],
    horizon_days: int,
    max_queries: int,
    own_channel_id: str | None,
    force: bool,
) -> None:
    """Write a validated market profile from guided channel inputs."""

    channel = _channel_ref(ctx, channel_id)
    if not seed_topics and not seed_queries:
        raise click.UsageError("provide at least one --topic or --query")
    path = channel.strategy_path("strategy/market-profile.yaml")
    if path.exists() and not force:
        raise click.ClickException(
            f"market profile already exists: {path}. Use --force to replace it."
        )
    profile = {
        "schema_version": 1,
        "channel_id": channel.channel_id,
        "niche": niche.strip(),
        "audience": audience.strip(),
        "language": "en",
        "regions": [value.strip().upper() for value in regions],
        "formats": list(formats) or ["long_form"],
        "horizon_days": horizon_days,
        "seed_topics": [value.strip() for value in seed_topics],
        "seed_queries": [value.strip() for value in seed_queries],
        "exclusions": [value.strip() for value in exclusions],
        "own_channel_id": own_channel_id.strip() if own_channel_id else None,
        "tracked_channel_ids": [],
        "objectives": [value.strip() for value in objectives],
        "max_queries": max_queries,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(profile, sort_keys=False, allow_unicode=True), encoding="utf-8")
    click.secho(f"market profile ready: {channel.channel_id}", fg="green")
    click.echo(f"path: {path}")
    click.echo(f"next: obify discover market {channel.channel_id} --dry-run")
    """Inspect, improve, and maintain channel intelligence."""


@strategy_group.command(name="postmortem")
@click.argument("episode", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option(
    "--video-id", default=None, help="Imported YouTube video ID. Defaults to the episode ID."
)
@click.option("--snapshot-id", default=None, help="Use a specific imported snapshot.")
@click.option("--created-at", default=None, help="ISO date recorded on the postmortem.")
def strategy_postmortem_cmd(
    episode: Path, video_id: str | None, snapshot_id: str | None, created_at: str | None
) -> None:
    channel = ChannelRef.from_episode_root(episode)
    if channel is None:
        raise click.ClickException("episode must use the supported channel/videos/episode layout")
    resolved_video_id = video_id or episode.name

    def build():
        snapshot = latest_video_snapshot(channel, resolved_video_id, snapshot_id=snapshot_id)
        postmortem = build_episode_postmortem(channel, episode, snapshot, created_at=created_at)
        path, reused = write_episode_postmortem(channel, postmortem)
        return postmortem, path, reused

    postmortem, path, reused = _friendly(build)
    click.secho(
        f"postmortem {'reused' if reused else 'created'}: {postmortem.postmortem_id}",
        fg="green",
    )
    click.echo(f"video: {postmortem.video_id}")
    click.echo(f"snapshot: {postmortem.snapshot_id}")
    if postmortem.baseline is None:
        click.echo("baseline: unavailable for this observation window")
    else:
        click.echo(
            f"baseline: {postmortem.baseline.sample_size} comparable video(s), "
            f"window={postmortem.baseline.observation_window}"
        )
    for item in postmortem.strengths:
        click.echo(f"+ {item}")
    for item in postmortem.cautions:
        click.echo(f"- {item}")
    click.echo(f"candidate lessons: {len(postmortem.candidate_lessons)}")
    for lesson in postmortem.candidate_lessons:
        click.echo(f"  {lesson.lesson_id}: {lesson.statement}")
    click.echo(f"path: {path}")
    if postmortem.candidate_lessons:
        click.echo(f"next: obify strategy lessons {channel.channel_id}")


@strategy_group.command(name="lessons")
@click.argument("channel_id")
@click.option("--json", "as_json", is_flag=True, help="Print the complete learning store as JSON.")
@click.pass_context
def strategy_lessons_cmd(ctx: click.Context, channel_id: str, as_json: bool) -> None:
    channel = _channel_ref(ctx, channel_id)
    collection = _friendly(lambda: load_strategy_lessons(channel))
    if collection is None:
        click.echo("strategy lessons: none")
        return
    if as_json:
        click.echo(json.dumps(asdict(collection), indent=2, sort_keys=True))
        return
    click.secho(f"strategy lessons: {channel.channel_id}", fg="green")
    click.echo(f"version: {collection.document_version}")
    for lesson in collection.lessons:
        click.echo(
            f"- {lesson.lesson_id} [{lesson.status}/{lesson.category}] "
            f"confidence={lesson.confidence:.2f} sample={lesson.sample_size}"
        )
        click.echo(f"  {lesson.statement}")


@strategy_group.command(name="lesson")
@click.argument("channel_id")
@click.argument("lesson_id")
@click.option(
    "--status",
    required=True,
    type=click.Choice(("accepted", "rejected", "superseded")),
    help="Explicit human decision.",
)
@click.option("--superseded-by", default=None, help="Replacement lesson ID for superseded status.")
@click.option("--reviewed-at", default=None, help="ISO review date. Defaults to today.")
@click.pass_context
def strategy_lesson_cmd(
    ctx: click.Context,
    channel_id: str,
    lesson_id: str,
    status: str,
    superseded_by: str | None,
    reviewed_at: str | None,
) -> None:
    channel = _channel_ref(ctx, channel_id)
    collection = _friendly(
        lambda: decide_strategy_lesson(
            channel,
            lesson_id,
            status=status,
            superseded_by=superseded_by,
            reviewed_at=reviewed_at,
        )
    )
    lesson = next(item for item in collection.lessons if item.lesson_id == lesson_id)
    click.secho(f"lesson {lesson.status}: {lesson.lesson_id}", fg="green")
    click.echo(f"version: {collection.document_version}")
    click.echo(f"path: {channel.strategy_lessons_path}")
    if lesson.status == "accepted":
        click.echo("effect: included in future channel-memory projections")


@strategy_group.group(name="experiment")
def strategy_experiment_group() -> None:
    """Create and conclude controlled creative experiments."""


@strategy_experiment_group.command(name="create")
@click.argument("channel_id")
@click.option("--hypothesis", required=True, help="The creative claim being tested.")
@click.option("--category", required=True, type=click.Choice(EXPERIMENT_CATEGORIES))
@click.option("--metric", "primary_metric", required=True, type=click.Choice(EXPERIMENT_METRICS))
@click.option("--video-id", required=True, help="YouTube video ID used for the deployed variant.")
@click.option(
    "--pattern-key", default=None, help="Shared key used to aggregate comparable experiments."
)
@click.option(
    "--expected-direction", default="increase", type=click.Choice(("increase", "decrease"))
)
@click.option("--lesson-id", default=None, help="Existing lesson this experiment should test.")
@click.option(
    "--variant",
    "variant_values",
    multiple=True,
    required=True,
    help="Repeat KIND:ID=VALUE at least twice; kinds are title, thumbnail, hook, or format.",
)
@click.option("--deployed-variant", required=True, help="Variant ID actually used for this video.")
@click.option(
    "--baseline-video-id",
    "baseline_video_ids",
    multiple=True,
    help="Optional comparable baseline video ID; repeat to constrain the baseline.",
)
@click.option("--created-at", default=None, help="Experiment start date (YYYY-MM-DD).")
@click.pass_context
def strategy_experiment_create_cmd(
    ctx: click.Context,
    channel_id: str,
    hypothesis: str,
    category: str,
    primary_metric: str,
    video_id: str,
    pattern_key: str | None,
    expected_direction: str,
    lesson_id: str | None,
    variant_values: tuple[str, ...],
    deployed_variant: str,
    baseline_video_ids: tuple[str, ...],
    created_at: str | None,
) -> None:
    channel = _channel_ref(ctx, channel_id)
    experiment = _friendly(
        lambda: create_experiment(
            channel,
            hypothesis=hypothesis,
            category=category,
            primary_metric=primary_metric,
            video_id=video_id,
            variants=tuple(
                parse_variant(value, deployed_variant_id=deployed_variant)
                for value in variant_values
            ),
            pattern_key=pattern_key,
            expected_direction=expected_direction,
            linked_lesson_id=lesson_id,
            created_at=created_at,
            baseline_video_ids=baseline_video_ids,
        )
    )
    click.secho(f"experiment running: {experiment.experiment_id}", fg="green")
    click.echo(f"pattern: {experiment.pattern_key}")
    click.echo(f"video: {experiment.video_id}")
    click.echo(f"metric: {experiment.primary_metric} ({experiment.expected_direction})")
    click.echo(f"path: {channel.experiments_path}")


@strategy_experiment_group.command(name="list")
@click.argument("channel_id")
@click.option("--json", "as_json", is_flag=True, help="Print the complete registry as JSON.")
@click.pass_context
def strategy_experiment_list_cmd(ctx: click.Context, channel_id: str, as_json: bool) -> None:
    channel = _channel_ref(ctx, channel_id)
    collection = _friendly(lambda: load_experiments(channel))
    if collection is None:
        click.echo("experiments: none")
        return
    if as_json:
        click.echo(json.dumps(asdict(collection), indent=2, sort_keys=True))
        return
    click.secho(f"experiments: {channel.channel_id}", fg="green")
    for experiment in collection.experiments:
        verdict = experiment.outcome.verdict if experiment.outcome else "pending"
        click.echo(
            f"- {experiment.experiment_id} [{experiment.status}/{verdict}] "
            f"pattern={experiment.pattern_key} video={experiment.video_id}"
        )


@strategy_experiment_group.command(name="conclude")
@click.argument("channel_id")
@click.argument("experiment_id")
@click.option(
    "--snapshot-id",
    default=None,
    help="Snapshot to evaluate. Defaults to the latest for the video.",
)
@click.option("--concluded-at", default=None, help="Conclusion date (YYYY-MM-DD).")
@click.pass_context
def strategy_experiment_conclude_cmd(
    ctx: click.Context,
    channel_id: str,
    experiment_id: str,
    snapshot_id: str | None,
    concluded_at: str | None,
) -> None:
    channel = _channel_ref(ctx, channel_id)
    experiment, report = _friendly(
        lambda: conclude_experiment(
            channel, experiment_id, snapshot_id=snapshot_id, concluded_at=concluded_at
        )
    )
    assert experiment.outcome is not None
    outcome = experiment.outcome
    click.secho(f"experiment concluded: {experiment.experiment_id}", fg="green")
    click.echo(f"verdict: {outcome.verdict}")
    click.echo(f"effect: {outcome.expected_effect:+.1%}")
    click.echo(f"baseline sample: {outcome.baseline_sample_size}")
    click.echo(f"learning updates: {len(report.updated_lesson_ids)}")
    click.echo("promotion: human review required")


@strategy_group.command(name="learn")
@click.argument("channel_id")
@click.option("--as-of", default=None, help="Lifecycle evaluation date (YYYY-MM-DD).")
@click.option("--stale-after-days", type=click.IntRange(min=1), default=180, show_default=True)
@click.option("--json", "as_json", is_flag=True, help="Print the complete learning report as JSON.")
@click.pass_context
def strategy_learn_cmd(
    ctx: click.Context,
    channel_id: str,
    as_of: str | None,
    stale_after_days: int,
    as_json: bool,
) -> None:
    channel = _channel_ref(ctx, channel_id)
    report = _friendly(
        lambda: refresh_learning_lifecycle(channel, as_of=as_of, stale_after_days=stale_after_days)
    )
    if as_json:
        click.echo(json.dumps(asdict(report), indent=2, sort_keys=True))
        return
    click.secho(f"learning refreshed: {channel.channel_id}", fg="green")
    click.echo(f"patterns: {len(report.patterns)}")
    click.echo(f"lesson updates: {len(report.updated_lesson_ids)}")
    for pattern in report.patterns:
        click.echo(
            f"- {pattern.pattern_key} [{pattern.state}] confidence={pattern.confidence:.2f} "
            f"support={pattern.supported_count} contradictions={pattern.contradicted_count}"
        )
        click.echo(f"  next: {pattern.recommended_next_action}")


@strategy_group.command(name="validate")
@click.argument("channel_id")
@click.pass_context
def strategy_validate_cmd(ctx: click.Context, channel_id: str) -> None:
    _, memory = _channel_memory(ctx, channel_id)
    summary = channel_memory_summary(memory)
    click.secho(f"strategy valid: {summary['channel_id']}", fg="green")
    click.echo(f"memory version: {summary['memory_version']}")
    click.echo(f"sources: {len(summary['sources'])}")
    for source in summary["sources"]:
        item_count = source["item_count"] if source["item_count"] is not None else "-"
        click.echo(
            f"  {source['source_path']} version={source['document_version']} items={item_count}"
        )
    counts = summary["counts"]
    click.echo(
        f"memory: topics={counts['topics']} packaging={counts['packaging_patterns']} "
        f"retention={counts['retention_lessons']} questions={counts['audience_questions']}"
    )


@strategy_group.command(name="inspect")
@click.argument("channel_id")
@click.option(
    "--max-chars",
    type=click.IntRange(256, 50_000),
    default=12_000,
    show_default=True,
    help="Maximum serialized size of the creative prompt projection.",
)
@click.option("--json", "as_json", is_flag=True, help="Print the complete summary as JSON.")
@click.pass_context
def strategy_inspect_cmd(
    ctx: click.Context, channel_id: str, max_chars: int, as_json: bool
) -> None:
    _, memory = _channel_memory(ctx, channel_id)
    summary = channel_memory_summary(memory, max_chars=max_chars)
    if as_json:
        click.echo(json.dumps(summary, indent=2, sort_keys=True))
        return
    click.secho(f"channel strategy: {summary['channel_id']}", fg="green")
    click.echo(f"promise: {summary['channel_promise'] or '-'}")
    click.echo(f"audience: {summary['target_audience'] or '-'}")
    click.echo(f"selected opportunity: {summary['selected_opportunity_id'] or 'none'}")
    counts = summary["counts"]
    click.echo(
        f"accepted memory: packaging={counts['accepted_packaging_patterns']} "
        f"retention={counts['accepted_retention_lessons']} "
        f"questions={counts['accepted_audience_questions']}"
    )
    click.echo(f"projection: {summary['projection_chars']}/{summary['projection_max_chars']} chars")
    click.echo(json.dumps(summary["projection"], indent=2, sort_keys=True))


@strategy_group.command(name="review")
@click.argument("channel_id")
@click.option(
    "--opportunity-id", default=None, help="Review this opportunity instead of the selected one."
)
@click.option(
    "--stale-after-days",
    type=click.IntRange(1, 3650),
    default=180,
    show_default=True,
    help="Age after which dated strategy evidence is considered stale.",
)
@click.option("--json", "as_json", is_flag=True, help="Print the complete report as JSON.")
@click.pass_context
def strategy_review_cmd(
    ctx: click.Context,
    channel_id: str,
    opportunity_id: str | None,
    stale_after_days: int,
    as_json: bool,
) -> None:
    _, memory = _channel_memory(ctx, channel_id)
    selected = _friendly(lambda: select_topic_opportunity(memory, requested_id=opportunity_id))
    report = build_strategy_quality_report(
        memory, opportunity=selected, stale_after_days=stale_after_days
    )
    payload = strategy_quality_payload(report)
    if as_json:
        click.echo(json.dumps(payload, indent=2, sort_keys=True))
        return
    click.secho(
        f"strategy quality: {report.channel_id} ({report.status})",
        fg="green" if report.status == "ready" else "yellow",
    )
    click.echo(f"opportunity: {report.opportunity_id or 'channel only'}")
    click.echo(
        "checks: "
        + " ".join(
            f"{name}={'pass' if passed else 'review'}" for name, passed in report.checks.items()
        )
    )
    counts = payload["counts"]
    click.echo(
        f"provenance: facts={counts['fact']} inference={counts['inference']} "
        f"creative={counts['creative_judgment']} missing={counts['missing_evidence']}"
    )
    if not report.findings:
        click.echo("findings: none")
        return
    click.echo("findings:")
    for item in report.findings:
        click.echo(f"- [{item.dimension}] {item.message}")
        if item.recommendation:
            click.echo(f"  next: {item.recommendation}")


@strategy_group.command(name="recommend")
@click.argument("channel_id")
@click.option(
    "--limit",
    type=click.IntRange(1, 50),
    default=10,
    show_default=True,
    help="Maximum number of eligible opportunities to shortlist.",
)
@click.option(
    "--duplicate-threshold",
    type=click.FloatRange(0.5, 1.0),
    default=0.82,
    show_default=True,
    help="Similarity at which an existing topic is rejected as a duplicate.",
)
@click.option(
    "--market/--no-market",
    default=True,
    show_default=True,
    help="Use a fresh approved market map when one exists.",
)
@click.option(
    "--generated-at",
    default=None,
    help="Deterministic ISO 8601 market-decision timestamp. Defaults to now.",
)
@click.pass_context
def strategy_recommend_cmd(
    ctx: click.Context,
    channel_id: str,
    limit: int,
    duplicate_threshold: float,
    market: bool,
    generated_at: str | None,
) -> None:
    channel, memory = _channel_memory(ctx, channel_id)
    config = load_project_config(channel.root / "videos" / "__strategy__").channel_config
    intelligence = config.get("intelligence")
    intelligence = intelligence if isinstance(intelligence, dict) else {}

    def recommend():
        result = build_channel_recommendations(
            channel,
            memory,
            evidence_map=load_market_evidence_map(channel) if market else None,
            signal_set=load_market_signal_set(channel) if market else None,
            access=resolve_market_analysis_access(
                project_settings(ctx).youtube.public.approval_path
            ),
            performance_snapshots=load_performance_snapshots(channel),
            owner_geography=load_latest_owner_geography(channel),
            discovery=load_discovery_result(channel),
            market=market,
            generated_at=generated_at,
            options=RecommendationOptions(
                shortlist_size=limit,
                max_candidates=max(50, limit),
                duplicate_threshold=duplicate_threshold,
                weights=configured_opportunity_weights(intelligence.get("opportunity_weights")),
            ),
        )
        return (
            result.queue,
            result.decision_artifact,
            result.decision_path,
            result.mode,
        )

    persisted, decision_artifact, decision_path, recommendation_mode = _friendly(recommend)
    click.secho(f"next-video queue: {channel.channel_id}", fg="green")
    if recommendation_mode == "catalog_qualitative":
        click.secho("market evidence: catalog-only qualitative shortlist", fg="yellow")
        click.echo("derived YouTube metrics: none")
        qualitative_status = persisted.metadata.get("qualitative_decision_status")
        click.echo(f"qualitative decision: {qualitative_status}")
        if persisted.metadata.get("own_channel_id"):
            click.echo(
                "own-channel grounding: "
                f"{persisted.metadata.get('own_channel_video_count', 0)} public uploads "
                f"from {persisted.metadata['own_channel_id']}"
            )
        leader = next(
            (item for item in persisted.opportunities if item.status == "shortlisted"),
            None,
        )
        if leader is not None:
            label = (
                "qualitative leader"
                if qualitative_status == "recommended"
                else "top review candidate"
            )
            click.echo(f"{label}: {leader.opportunity_id}: {leader.topic}")
    if decision_artifact is not None:
        decision = decision_artifact.decision
        click.secho(
            f"market decision: {decision.status}",
            fg="green" if decision.status == "recommended" else "yellow",
        )
        click.echo(f"decision id: {decision.decision_id}")
        click.echo(f"reason: {decision.rationale}")
        click.echo("selection changed: no")
        click.echo(f"decision path: {decision_path}")
    for item in persisted.opportunities:
        if item.status not in {"selected", "shortlisted"}:
            continue
        marker = "*" if item.status == "selected" else " "
        click.echo(
            f"{marker} #{item.metadata.get('rank', '-')} {item.opportunity_id} "
            f"score={(item.overall_score or 0):.3f} confidence={(item.confidence or 0):.3f}"
        )
        click.echo(f"    {item.topic}")
        if item.rationale:
            click.echo(f"    {item.rationale}")
        scorecard = item.metadata.get("scorecard", {})
        if scorecard.get("coverage_classification") == "adjacent":
            terms = ", ".join(scorecard.get("coverage_differentiation_terms") or ())
            suffix = f"; distinct angle: {terms}" if terms else ""
            click.echo(
                "    coverage: adjacent to "
                f"{scorecard.get('coverage_reference_id')}"
                f" ({scorecard.get('coverage_overlap', 0):.2f}){suffix}"
            )
    click.echo(
        f"queue: version={persisted.document_version} "
        f"candidates={persisted.metadata.get('candidate_count', 0)} "
        f"duplicates={persisted.metadata.get('duplicate_count', 0)}"
    )
    click.echo(f"path: {next_video_queue_path(channel)}")
    click.echo(f"selected: {persisted.selected_opportunity_id or 'none'}")
    if not persisted.selected_opportunity_id:
        click.echo(f"next: obify strategy select {channel.channel_id} <opportunity-id>")


@strategy_group.command(name="preview")
@click.argument("channel_id")
@click.option(
    "--limit",
    type=click.IntRange(1, 5),
    default=3,
    show_default=True,
    help="Number of shortlisted opportunities to compare.",
)
@click.option(
    "--agent/--no-agent",
    default=True,
    show_default=True,
    help="Use the configured opportunity_strategist agent for creator-ready previews.",
)
@click.option(
    "--agent-fallback",
    type=click.Choice(("block", "warn")),
    default=None,
    help="Override the configured agent fallback policy.",
)
@click.option(
    "--generated-at",
    default=None,
    help="Deterministic ISO 8601 preview timestamp. Defaults to now.",
)
@click.option("--json", "as_json", is_flag=True, help="Print the complete preview set as JSON.")
@click.pass_context
def strategy_preview_cmd(
    ctx: click.Context,
    channel_id: str,
    limit: int,
    agent: bool,
    agent_fallback: str | None,
    generated_at: str | None,
    as_json: bool,
) -> None:
    """Create pre-selection title, thumbnail, hook, and evidence comparisons."""

    channel, memory = _channel_memory(ctx, channel_id)
    queue = _friendly(lambda: load_next_video_queue(channel))
    if queue is None:
        raise click.ClickException(
            f"No recommendation queue exists. Run: obify strategy recommend {channel_id}"
        )
    evidence_map = _friendly(lambda: load_market_evidence_map(channel))
    if evidence_map is None:
        raise click.ClickException(
            f"No market evidence map exists. Run: obify discover market-map {channel_id}"
        )
    config = load_project_config(channel.root / "videos" / "__strategy_preview__").channel_config
    strategist = None
    if agent:
        # Imported here to avoid the commands.py registration cycle.
        from obify.app.cli.commands import _v2_agent_registry_for_settings

        registry = _v2_agent_registry_for_settings(config, project_settings(ctx))
        strategist = registry.get("opportunity_strategist") if registry else None
        if strategist is None:
            raise click.ClickException(
                "--agent requires agents.roles.opportunity_strategist to be enabled in channel.yaml."
            )
    existing = _friendly(lambda: load_opportunity_previews(channel))
    previews = _friendly(
        lambda: build_opportunity_previews(
            queue,
            evidence_map,
            memory=memory,
            agent=strategist,
            options=OpportunityPreviewOptions(
                limit=limit,
                generated_at=generated_at or "",
                agent_timeout_sec=agent_timeout_sec(config),
                agent_fallback=agent_fallback or agent_fallback_policy(config),
                role_direction=agent_prompt_override(config, "opportunity_strategist"),
            ),
        )
    )
    persisted = _friendly(
        lambda: write_opportunity_previews(
            channel,
            previews,
            expected_version=existing.document_version if existing else 0,
        )
    )
    if as_json:
        click.echo(json.dumps(asdict(persisted), indent=2, sort_keys=True))
        return
    ready_count = sum(item.status == "ready" for item in persisted.previews)
    click.secho(f"opportunity previews: {persisted.channel_id}", fg="green")
    click.echo(
        f"artifact: version={persisted.document_version} previews={len(persisted.previews)} "
        f"ready={ready_count}"
    )
    click.echo(
        f"agent: {persisted.agent_trace.get('status', 'unknown')} "
        f"({persisted.agent_trace.get('agent_model') or persisted.agent_trace.get('fallback') or 'no model'})"
    )
    click.echo(f"selection changed: no ({queue.selected_opportunity_id or 'none'})")
    for item in persisted.previews:
        click.echo(f"\n#{item.rank} {item.topic} [{item.status}]")
        click.echo(f"  select because: {item.selection_case}")
        click.echo(f"  selection risk: {item.selection_risk}")
        click.echo(f"  viewer promise: {item.viewer_promise}")
        click.echo(f"  hook: {item.opening_hook}")
        click.echo("  titles:")
        for title in item.title_directions:
            click.echo(f"    - {title}")
        click.echo("  thumbnails:")
        for thumbnail in item.thumbnail_concepts:
            click.echo(f"    - {thumbnail.overlay_text}: {thumbnail.visual_direction}")
        click.echo(f"  differentiation: {item.differentiation}")
        click.echo("  evidence needed:")
        for requirement in item.evidence_requirements:
            click.echo(f"    - {requirement}")
    for warning in persisted.warnings:
        click.echo(f"warning: {warning}")
    click.echo(f"\npath: {opportunity_preview_path(channel)}")
    click.echo(f"next: obify strategy select {channel_id} <opportunity-id>")


@strategy_group.command(name="select")
@click.argument("channel_id")
@click.argument("opportunity_id")
@click.pass_context
def strategy_select_cmd(ctx: click.Context, channel_id: str, opportunity_id: str) -> None:
    channel, _ = _channel_memory(ctx, channel_id)
    current_queue = _friendly(lambda: load_next_video_queue(channel))
    if current_queue is None:
        raise click.ClickException(f"No next-video queue exists for {channel_id!r}.")
    target = next(
        (item for item in current_queue.opportunities if item.opportunity_id == opportunity_id),
        None,
    )
    if target is None:
        raise click.ClickException(f"Unknown opportunity {opportunity_id!r}.")
    preview_handoff = is_market_preview_candidate(target)
    if preview_handoff:
        evidence_map = _friendly(lambda: load_market_evidence_map(channel))
        if evidence_map is None:
            raise click.ClickException(
                "No current market evidence map exists. Run a market scan and preview first."
            )
        queue = _friendly(
            lambda: select_previewed_opportunity(
                channel,
                opportunity_id,
                current_evidence_map_id=evidence_map.evidence_map_id,
            )
        )
    else:
        queue = _friendly(lambda: select_next_video_opportunity(channel, opportunity_id))
    selected = next(
        item for item in queue.opportunities if item.opportunity_id == queue.selected_opportunity_id
    )
    click.secho(f"opportunity selected: {selected.opportunity_id}", fg="green")
    click.echo(f"topic: {selected.topic}")
    click.echo(f"score: {(selected.overall_score or 0):.3f}")
    click.echo(f"queue version: {queue.document_version}")
    click.echo("preview handoff: " + ("applied" if preview_handoff else "not required"))
    click.echo(f"path: {next_video_queue_path(channel)}")


def _print_maintenance(result) -> None:
    mode = "dry-run" if result.dry_run else "applied"
    click.secho(f"strategy {result.operation}: {result.channel_id} ({mode})", fg="green")
    click.echo(f"actions: {len(result.actions)}")
    for item in result.actions:
        target = f" -> {item.target_path}" if item.target_path else ""
        click.echo(f"- {item.action}: {item.source_path}{target}")
        if item.reason:
            click.echo(f"  {item.reason}")
    for warning in result.warnings:
        click.echo(f"warning: {warning}")


@strategy_group.command(name="audit")
@click.argument("channel_id")
@click.option("--json", "as_json", is_flag=True, help="Print the complete audit as JSON.")
@click.pass_context
def strategy_audit_cmd(ctx: click.Context, channel_id: str, as_json: bool) -> None:
    channel = _channel_ref(ctx, channel_id)
    audit = _friendly(lambda: audit_intelligence_channel(channel))
    if as_json:
        click.echo(json.dumps(asdict(audit), indent=2, sort_keys=True))
        return
    click.secho(
        f"strategy audit: {channel.channel_id} ({'ready' if audit.ready else 'action required'})",
        fg="green" if audit.ready else "yellow",
    )
    click.echo("counts: " + " ".join(f"{name}={value}" for name, value in audit.counts.items()))
    click.echo(f"evidence bytes: {audit.total_evidence_bytes}")
    if not audit.findings:
        click.echo("findings: none")
        return
    click.echo("findings:")
    for item in audit.findings:
        location = f" ({item.path})" if item.path else ""
        click.echo(f"- [{item.severity}] {item.code}{location}: {item.message}")


@strategy_group.command(name="migrate")
@click.argument("channel_id")
@click.option("--apply", is_flag=True, help="Apply the migration plan. The default is dry-run.")
@click.pass_context
def strategy_migrate_cmd(ctx: click.Context, channel_id: str, apply: bool) -> None:
    channel = _channel_ref(ctx, channel_id)
    _print_maintenance(_friendly(lambda: migrate_intelligence_documents(channel, apply=apply)))


@strategy_group.command(name="recover")
@click.argument("channel_id")
@click.option("--apply", is_flag=True, help="Apply the recovery plan. The default is dry-run.")
@click.pass_context
def strategy_recover_cmd(ctx: click.Context, channel_id: str, apply: bool) -> None:
    channel = _channel_ref(ctx, channel_id)
    _print_maintenance(_friendly(lambda: recover_intelligence_store(channel, apply=apply)))


@strategy_group.command(name="pilot")
@click.argument("channel_id")
@click.option("--generated-at", default=None, help="Deterministic ISO report timestamp.")
@click.option("--json", "as_json", is_flag=True, help="Print the complete pilot report as JSON.")
@click.pass_context
def strategy_pilot_cmd(
    ctx: click.Context, channel_id: str, generated_at: str | None, as_json: bool
) -> None:
    channel = _channel_ref(ctx, channel_id)
    report = _friendly(
        lambda: build_pilot_readiness_report(channel, generated_at=generated_at, persist=True)
    )
    if as_json:
        click.echo(json.dumps(asdict(report), indent=2, sort_keys=True))
        return
    click.secho(
        f"strategy pilot: {channel.channel_id} ({'ready' if report.ready else 'not ready'})",
        fg="green" if report.ready else "yellow",
    )
    click.echo(f"pilot: {report.pilot_id}")
    for name, passed in report.gates.items():
        click.echo(f"- {name}: {'pass' if passed else 'review'}")
    click.echo(
        "measurements: "
        + " ".join(f"{name}={value}" for name, value in report.measurements.items())
    )
    click.echo(f"report: {report.report_path}")
    for action in report.next_actions:
        click.echo(f"next: {action}")
