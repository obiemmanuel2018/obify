"""Compliance-gated approved market-signal commands."""

from __future__ import annotations

import json
import re
from dataclasses import asdict
from datetime import datetime, timezone

import click

from obify.app.cli.root import cli, project_settings
from obify.intelligence.market import (
    MarketComplianceError,
    MarketProfileError,
    load_market_profile,
    resolve_market_analysis_access,
)
from obify.intelligence.market.analysis.evidence_store import load_market_evidence_map
from obify.intelligence.market.analysis.signal_store import write_market_signal_set
from obify.intelligence.market.analysis.signals import (
    SUPPORTED_MARKET_METRIC_FAMILIES,
    MarketSignalError,
    build_market_signal_set,
)
from obify.intelligence.market.collection.store import MarketStoreError, load_fresh_market_catalog
from obify.storage import ChannelRef


def _discover_group() -> click.Group:
    group = cli.commands.get("discover")
    if not isinstance(group, click.Group):
        raise RuntimeError(
            "discover command group must be registered before market-signal commands"
        )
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


@_discover_group().command(name="market-signals")
@click.argument("channel_id")
@click.option(
    "--profile",
    "profile_path",
    default=None,
    help="Channel-relative market profile path. Defaults to strategy/market-profile.yaml.",
)
@click.option(
    "--metric",
    "metric_families",
    multiple=True,
    type=click.Choice(SUPPORTED_MARKET_METRIC_FAMILIES),
    help="Approved metric family to calculate. Repeat to request several.",
)
@click.option(
    "--generated-at",
    default=None,
    help="Deterministic ISO 8601 analysis timestamp. Defaults to now.",
)
@click.option("--json", "as_json", is_flag=True, help="Print the signal set as JSON.")
@click.pass_context
def discover_market_signals_cmd(
    ctx: click.Context,
    channel_id: str,
    profile_path: str | None,
    metric_families: tuple[str, ...],
    generated_at: str | None,
    as_json: bool,
) -> None:
    """Calculate approved Obify-derived diagnostics from a fresh evidence map."""

    channel = _channel_ref(ctx, channel_id)
    try:
        loaded = load_market_profile(channel, profile_path=profile_path)
    except (MarketProfileError, ValueError, OSError, UnicodeError) as exc:
        raise click.ClickException(str(exc)) from exc
    if loaded is None:
        path = channel.strategy_path(profile_path or "strategy/market-profile.yaml")
        raise click.ClickException(f"market profile is missing: {path}")

    now = generated_at or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    try:
        parsed_now = _timestamp(now)
        public = project_settings(ctx).youtube.public
        access = resolve_market_analysis_access(public.approval_path, as_of=parsed_now.date())
        catalog = load_fresh_market_catalog(
            channel,
            profile_source_sha256=loaded.source_sha256,
            as_of=now,
        )
        if catalog is None:
            raise click.ClickException(
                f"No fresh matching market catalog exists. Run: obify discover market {channel_id}"
            )
        evidence_map = load_market_evidence_map(channel)
        if evidence_map is None:
            raise click.ClickException(
                f"No market evidence map exists. Run: obify discover market-map {channel_id}"
            )
        if evidence_map.scan_id != catalog.scan_id:
            raise click.ClickException(
                "The current evidence map belongs to an older scan. Run: "
                f"obify discover market-map {channel_id}"
            )
        signal_set = build_market_signal_set(
            catalog,
            evidence_map,
            profile=loaded.profile,
            access=access,
            metric_families=metric_families,
            generated_at=now,
        )
        path = write_market_signal_set(channel, signal_set)
    except click.ClickException:
        raise
    except (
        MarketComplianceError,
        MarketSignalError,
        MarketStoreError,
        OSError,
        UnicodeError,
        ValueError,
    ) as exc:
        raise click.ClickException(str(exc)) from exc

    if as_json:
        click.echo(
            json.dumps(
                {"signal_set": asdict(signal_set), "signal_set_path": str(path)},
                indent=2,
                sort_keys=True,
            )
        )
        return
    available = sum(signal.status == "available" for signal in signal_set.signals)
    insufficient = len(signal_set.signals) - available
    click.secho(f"approved market signals created: {signal_set.signal_set_id}", fg="green")
    click.echo(f"approval: {signal_set.youtube_derived_metrics_approval_id}")
    click.echo(f"API project: {signal_set.youtube_api_project_id}")
    click.echo(f"metric families: {', '.join(signal_set.metric_families)}")
    click.echo(f"signals: {available} available, {insufficient} insufficient evidence")
    click.echo("disclosure: Obify-derived diagnostics; not YouTube metrics")
    click.echo("recommendation behavior changed: no")
    click.echo(f"source evidence expires: {signal_set.expires_at}")
    click.echo(f"derived statistics delete by: {signal_set.delete_by}")
    click.echo(f"signal set: {path}")
    for warning in signal_set.warnings:
        click.echo(f"warning: {warning}")


def _timestamp(value: str) -> datetime:
    candidate = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise click.ClickException("generated-at must use ISO 8601") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)
