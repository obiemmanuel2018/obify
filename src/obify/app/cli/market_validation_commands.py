"""Historical replay and calibration commands for market decisions."""

from __future__ import annotations

import json
import re
from dataclasses import asdict
from datetime import datetime, timezone

import click

from obify.app.cli.root import cli, project_settings
from obify.intelligence.market import (
    SUPPORTED_OUTCOME_METRICS,
    MarketValidationError,
    build_market_calibration_report,
    build_market_pilot_outcome,
    build_market_stability_report,
    build_market_validation_report,
    capture_market_decision_replay,
    load_market_evidence_map,
    load_market_opportunity_decision,
    load_market_pilot_outcomes,
    load_market_replay_fixture,
    load_market_signal_set,
    verify_market_decision_replay,
    write_market_calibration_report,
    write_market_pilot_outcome,
    write_market_replay_fixture,
    write_market_validation_report,
)
from obify.intelligence.market.collection.store import MarketStoreError
from obify.intelligence.channel.performance import (
    YouTubeCsvImportError,
    load_performance_snapshots,
)
from obify.intelligence.strategy.recommendation_queue import (
    RecommendationQueueError,
    load_next_video_queue,
)
from obify.storage import ChannelRef


def _strategy_group() -> click.Group:
    group = cli.commands.get("strategy")
    if not isinstance(group, click.Group):
        raise RuntimeError("strategy command group must be registered before validation commands")
    return group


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


@_strategy_group().command(name="market-validate")
@click.argument("channel_id")
@click.option(
    "--perturbation",
    type=click.FloatRange(0.01, 0.50),
    default=0.10,
    show_default=True,
    help="Symmetric decision-weight change used only for stability evaluation.",
)
@click.option(
    "--replay-id",
    default=None,
    help="Reopen one historical replay fixture instead of capturing the current decision.",
)
@click.option("--generated-at", default=None, help="Deterministic ISO 8601 report timestamp.")
@click.option("--json", "as_json", is_flag=True, help="Print the complete validation report.")
@click.pass_context
def strategy_market_validate_cmd(
    ctx: click.Context,
    channel_id: str,
    perturbation: float,
    replay_id: str | None,
    generated_at: str | None,
    as_json: bool,
) -> None:
    """Freeze and stress-test the current market opportunity decision."""

    channel = _channel_ref(ctx, channel_id)
    generated = generated_at or _now()

    def validate():
        replay = load_market_replay_fixture(channel, replay_id) if replay_id else None
        artifact = load_market_opportunity_decision(
            channel, replay.decision_id if replay is not None else None
        )
        evidence_map = load_market_evidence_map(
            channel, replay.scan_id if replay is not None else None
        )
        signal_set = load_market_signal_set(
            channel, replay.signal_set_id if replay is not None else None
        )
        if artifact is None:
            raise MarketValidationError(
                f"No market decision exists. Run: obify strategy recommend {channel_id}"
            )
        if evidence_map is None:
            raise MarketValidationError(
                f"No market evidence map exists. Run: obify discover market-map {channel_id}"
            )
        if signal_set is None:
            raise MarketValidationError(
                f"No approved market signals exist. Run: obify discover market-signals {channel_id}"
            )
        if replay is None:
            replay = capture_market_decision_replay(
                artifact,
                evidence_map,
                signal_set,
                captured_at=generated,
            )
        else:
            failures = verify_market_decision_replay(
                replay, artifact, evidence_map, signal_set
            )
            if failures:
                raise MarketValidationError(" ".join(failures))
        stability = build_market_stability_report(
            replay,
            perturbation_fraction=perturbation,
            generated_at=generated,
        )
        calibration = build_market_calibration_report(
            load_market_pilot_outcomes(channel),
            generated_at=generated,
        )
        report = build_market_validation_report(
            replay,
            stability,
            calibration,
            generated_at=generated,
        )
        replay_path = write_market_replay_fixture(channel, replay)
        write_market_calibration_report(channel, calibration)
        report_path = write_market_validation_report(channel, report)
        return report, replay_path, report_path

    report, replay_path, report_path = _friendly(validate)
    if as_json:
        click.echo(json.dumps(asdict(report), indent=2, sort_keys=True))
        return
    click.secho(f"market validation: {channel.channel_id}", fg="green")
    click.echo(f"replay: {report.replay.replay_match_status} ({report.replay.replay_id})")
    click.echo(
        f"stability: {report.stability.status} "
        f"leader={report.stability.leader_retention_rate:.0%} "
        f"decision={report.stability.decision_status_retention_rate:.0%}"
    )
    click.echo(
        f"calibration: {report.calibration.status} "
        f"resolved={report.calibration.resolved_outcomes} "
        f"channels={report.calibration.channel_count}"
    )
    click.echo("weights changed: no")
    click.echo("production triggered: no")
    click.echo("publishing triggered: no")
    click.echo(f"replay path: {replay_path}")
    click.echo(f"report path: {report_path}")


@_strategy_group().command(name="market-outcome")
@click.argument("channel_id")
@click.option("--opportunity-id", required=True, help="Explicitly selected opportunity ID.")
@click.option("--video-id", required=True, help="Produced YouTube video ID.")
@click.option("--snapshot-id", default=None, help="Imported snapshot; defaults to latest.")
@click.option(
    "--metric",
    "primary_metric",
    type=click.Choice(SUPPORTED_OUTCOME_METRICS),
    default="views",
    show_default=True,
)
@click.option(
    "--material-delta",
    type=click.FloatRange(0.01, 1.0),
    default=0.10,
    show_default=True,
    help="Relative difference required for an above/below-baseline verdict.",
)
@click.option("--recorded-at", default=None, help="Deterministic ISO 8601 outcome timestamp.")
@click.option("--json", "as_json", is_flag=True, help="Print the complete outcome record.")
@click.pass_context
def strategy_market_outcome_cmd(
    ctx: click.Context,
    channel_id: str,
    opportunity_id: str,
    video_id: str,
    snapshot_id: str | None,
    primary_metric: str,
    material_delta: float,
    recorded_at: str | None,
    as_json: bool,
) -> None:
    """Record one controlled selected-video outcome against a comparable baseline."""

    channel = _channel_ref(ctx, channel_id)
    recorded = recorded_at or _now()

    def record():
        artifact = load_market_opportunity_decision(channel)
        queue = load_next_video_queue(channel)
        if artifact is None:
            raise MarketValidationError(
                f"No market decision exists. Run: obify strategy recommend {channel_id}"
            )
        if queue is None:
            raise MarketValidationError("No next-video queue exists for the selected opportunity.")
        outcome = build_market_pilot_outcome(
            artifact,
            queue,
            load_performance_snapshots(channel),
            opportunity_id=opportunity_id,
            video_id=video_id,
            primary_metric=primary_metric,
            snapshot_id=snapshot_id,
            material_delta=material_delta,
            recorded_at=recorded,
        )
        path = write_market_pilot_outcome(channel, outcome)
        calibration = build_market_calibration_report(
            load_market_pilot_outcomes(channel),
            generated_at=recorded,
        )
        write_market_calibration_report(channel, calibration)
        return outcome, calibration, path

    outcome, calibration, path = _friendly(record)
    if as_json:
        click.echo(json.dumps(asdict(outcome), indent=2, sort_keys=True))
        return
    click.secho(f"market outcome recorded: {outcome.outcome_id}", fg="green")
    click.echo(f"verdict: {outcome.verdict}")
    click.echo(f"relative delta: {outcome.relative_delta:+.1%}")
    click.echo(f"baseline sample: {outcome.baseline_sample_size}")
    click.echo(f"calibration: {calibration.status}")
    click.echo("weights changed: no")
    click.echo("lesson promotion: none")
    click.echo(f"path: {path}")


@_strategy_group().command(name="market-calibration")
@click.argument("channel_id", required=False)
@click.option("--generated-at", default=None, help="Deterministic ISO 8601 report timestamp.")
@click.option("--json", "as_json", is_flag=True, help="Print the complete calibration report.")
@click.pass_context
def strategy_market_calibration_cmd(
    ctx: click.Context,
    channel_id: str | None,
    generated_at: str | None,
    as_json: bool,
) -> None:
    """Aggregate confidence outcomes for one channel or the whole content root."""

    generated = generated_at or _now()
    channels = (
        (_channel_ref(ctx, channel_id),)
        if channel_id
        else _existing_channels(ctx)
    )
    outcomes = tuple(
        outcome
        for channel in channels
        for outcome in _friendly(lambda channel=channel: load_market_pilot_outcomes(channel))
    )
    report = _friendly(
        lambda: build_market_calibration_report(outcomes, generated_at=generated)
    )
    if channel_id:
        write_market_calibration_report(channels[0], report)
    if as_json:
        click.echo(json.dumps(asdict(report), indent=2, sort_keys=True))
        return
    scope = channel_id or "all channels"
    click.secho(f"market calibration: {scope} ({report.status})", fg="green")
    click.echo(f"outcomes: {report.total_outcomes} ({report.resolved_outcomes} resolved)")
    click.echo(f"channels: {report.channel_count}")
    click.echo(f"brier score: {report.brier_score if report.brier_score is not None else '-'}")
    click.echo(f"next: {report.recommended_action}")
    click.echo("weights changed: no")


def _existing_channels(ctx: click.Context) -> tuple[ChannelRef, ...]:
    root = project_settings(ctx).content_root / "channels"
    if not root.exists():
        return ()
    return tuple(
        ChannelRef(root=path, channel_id=path.name)
        for path in sorted(root.iterdir(), key=lambda item: item.name.casefold())
        if path.is_dir() and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", path.name)
    )


def _friendly(action):
    try:
        return action()
    except (
        MarketStoreError,
        MarketValidationError,
        RecommendationQueueError,
        YouTubeCsvImportError,
        OSError,
        UnicodeError,
        ValueError,
    ) as exc:
        raise click.ClickException(str(exc)) from exc


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
