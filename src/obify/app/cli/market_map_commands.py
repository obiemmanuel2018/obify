"""Source-linked public-market evidence-map commands."""

from __future__ import annotations

import json
import re
from dataclasses import asdict
from datetime import datetime, timezone

import click

from obify.agents.runtime import agent_fallback_policy, agent_timeout_sec
from obify.app.cli.root import cli, project_settings
from obify.app.projects import agent_prompt_override, load_project_config
from obify.intelligence.market import (
    MarketComplianceError,
    MarketProfileError,
    MarketEvidenceBatchCache,
    build_market_research_plan,
    load_market_profile,
    resolve_market_analysis_access,
)
from obify.intelligence.market.analysis.discovery_adapter import (
    evidence_map_to_discovery_result,
    write_market_discovery_result,
)
from obify.intelligence.market.analysis.evidence_store import write_market_evidence_map
from obify.intelligence.market.collection.store import MarketStoreError, load_fresh_market_catalog
from obify.intelligence.market.analysis.topic_clustering import (
    TopicClusteringError,
    TopicClusteringOptions,
    build_market_evidence_map,
)
from obify.storage import ChannelRef


def _discover_group() -> click.Group:
    group = cli.commands.get("discover")
    if not isinstance(group, click.Group):
        raise RuntimeError("discover command group must be registered before market-map commands")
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


@_discover_group().command(name="market-map")
@click.argument("channel_id")
@click.option(
    "--profile",
    "profile_path",
    default=None,
    help="Channel-relative market profile path. Defaults to strategy/market-profile.yaml.",
)
@click.option(
    "--agent/--no-agent",
    default=False,
    help="Use the configured market_researcher agent instead of deterministic clustering.",
)
@click.option(
    "--agent-fallback",
    type=click.Choice(("block", "warn")),
    default=None,
    help="Override the configured agent fallback policy.",
)
@click.option(
    "--max-records",
    type=click.IntRange(min=1, max=1000),
    default=200,
    show_default=True,
    help="Maximum records to interpret; remaining records stay explicitly unclustered.",
)
@click.option(
    "--generated-at",
    default=None,
    help="Deterministic ISO 8601 interpretation timestamp. Defaults to now.",
)
@click.option(
    "--export-discovery",
    is_flag=True,
    help="Write a separate market-evidence discovery artifact for later creator review.",
)
@click.option("--json", "as_json", is_flag=True, help="Print the evidence map as JSON.")
@click.pass_context
def discover_market_map_cmd(
    ctx: click.Context,
    channel_id: str,
    profile_path: str | None,
    agent: bool,
    agent_fallback: str | None,
    max_records: int,
    generated_at: str | None,
    export_discovery: bool,
    as_json: bool,
) -> None:
    """Turn a fresh market catalog into a source-linked editorial evidence map."""

    channel = _channel_ref(ctx, channel_id)
    try:
        loaded = load_market_profile(channel, profile_path=profile_path)
    except (MarketProfileError, ValueError, OSError, UnicodeError) as exc:
        raise click.ClickException(str(exc)) from exc
    if loaded is None:
        path = channel.strategy_path(profile_path or "strategy/market-profile.yaml")
        raise click.ClickException(f"market profile is missing: {path}")

    settings = project_settings(ctx)
    public = settings.youtube.public
    try:
        access = resolve_market_analysis_access(public.approval_path)
        plan = build_market_research_plan(
            loaded.profile,
            profile_source_path=loaded.source_path,
            profile_source_sha256=loaded.source_sha256,
            access=access,
            public_api_key_configured=bool(public.api_key),
            public_record_ttl_days=public.record_ttl_days,
            search_request_limit=public.search_request_limit,
            data_request_limit=public.data_request_limit,
            max_results_per_query=public.max_results_per_query,
            max_pages_per_query=public.max_pages_per_query,
        )
        now = generated_at or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        catalog = load_fresh_market_catalog(
            channel,
            profile_source_sha256=loaded.source_sha256,
            as_of=now,
        )
        if catalog is None:
            raise click.ClickException(
                f"No fresh matching market catalog exists. Run: obify discover market {channel_id}"
            )
        config = load_project_config(channel.root / "videos" / "__market_map__").channel_config
        researcher = _configured_market_researcher(ctx, config) if agent else None
        fallback = agent_fallback or agent_fallback_policy(config)
        evidence_map = build_market_evidence_map(
            catalog,
            profile=loaded.profile,
            research_plan=plan,
            agent=researcher,
            options=TopicClusteringOptions(
                generated_at=now,
                max_records=max_records,
                agent_timeout_sec=agent_timeout_sec(config),
                agent_fallback=fallback,
                batch_cache=MarketEvidenceBatchCache(channel, catalog.scan_id),
                role_direction=agent_prompt_override(config, "market_researcher"),
            ),
        )
        evidence_map_path = write_market_evidence_map(channel, evidence_map)
        discovery_path = None
        if export_discovery:
            result = evidence_map_to_discovery_result(evidence_map, catalog=catalog)
            discovery_path = write_market_discovery_result(channel, result)
    except click.ClickException:
        raise
    except (
        MarketComplianceError,
        MarketStoreError,
        TopicClusteringError,
        OSError,
        UnicodeError,
        ValueError,
    ) as exc:
        raise click.ClickException(str(exc)) from exc

    if as_json:
        payload = {
            "evidence_map": asdict(evidence_map),
            "evidence_map_path": str(evidence_map_path),
            "discovery_path": str(discovery_path) if discovery_path else None,
        }
        click.echo(json.dumps(payload, indent=2, sort_keys=True))
        return
    click.secho(f"market evidence map created: {evidence_map.evidence_map_id}", fg="green")
    click.echo(f"scan: {evidence_map.scan_id}")
    agent_status = evidence_map.agent_trace.get("status")
    if agent_status == "accepted":
        interpretation = "market_researcher agent"
    elif agent_status == "partial":
        interpretation = "market_researcher agent with deterministic batch fallback"
    else:
        interpretation = "deterministic"
        if agent:
            interpretation += " (agent fallback)"
    click.echo(f"interpretation: {interpretation}")
    click.echo(f"topics: {len(evidence_map.clusters)}")
    click.echo(f"source records: {len(evidence_map.evidence_items)}")
    click.echo(f"unclustered records: {len(evidence_map.unclustered_record_ids)}")
    click.echo("derived market metrics: none")
    click.echo(f"evidence map: {evidence_map_path}")
    if discovery_path:
        click.echo(f"market discovery export: {discovery_path}")
    for warning in evidence_map.warnings:
        click.echo(f"warning: {warning}")


def _configured_market_researcher(ctx: click.Context, config: dict):
    # Imported after command registration to avoid a circular dependency with commands.py.
    from obify.app.cli.commands import _v2_agent_registry_for_settings

    registry = _v2_agent_registry_for_settings(config, project_settings(ctx))
    researcher = registry.get("market_researcher") if registry else None
    if researcher is None:
        raise click.ClickException(
            "--agent requires agents.roles.market_researcher to be enabled in channel.yaml."
        )
    return researcher
