"""Public YouTube market-intelligence commands."""

from __future__ import annotations

import json
import re
from dataclasses import asdict

import click

from obify.app.cli.root import cli, project_settings
from obify.domain.market_intelligence import MarketAnalysisAccess
from obify.intelligence.market import (
    MarketComplianceError,
    MarketProfileError,
    build_market_research_plan,
    load_market_profile,
    resolve_market_analysis_access,
)
from obify.intelligence.market.collection.scan import (
    MarketScanError,
    MarketScanOptions,
    MarketScanQuotaExceeded,
    scan_public_youtube_market,
)
from obify.intelligence.market.collection.store import MarketStoreError
from obify.intelligence.youtube import PublicYouTubeApiError, build_public_youtube_api
from obify.storage import ChannelRef


def _discover_group() -> click.Group:
    group = cli.commands.get("discover")
    if not isinstance(group, click.Group):
        raise RuntimeError("discover command group must be registered before market commands")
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


@_discover_group().command(name="market")
@click.argument("channel_id")
@click.option(
    "--profile",
    "profile_path",
    default=None,
    help="Channel-relative market profile path. Defaults to strategy/market-profile.yaml.",
)
@click.option(
    "--dry-run",
    is_flag=True,
    help="Validate the profile and print the zero-network query and request plan.",
)
@click.option("--refresh", is_flag=True, help="Ignore a fresh matching catalog and scan again.")
@click.option(
    "--catalog-only",
    is_flag=True,
    help="Record catalog mode even when an approved analytics record is configured.",
)
@click.option(
    "--captured-at",
    default=None,
    help="Deterministic ISO 8601 retrieval timestamp. Defaults to now.",
)
@click.option(
    "--max-pages",
    type=click.IntRange(min=1, max=10),
    default=None,
    help="Override the per-query and tracked-upload page cap.",
)
@click.option("--json", "as_json", is_flag=True, help="Print the complete result as JSON.")
@click.pass_context
def discover_market_cmd(
    ctx: click.Context,
    channel_id: str,
    profile_path: str | None,
    dry_run: bool,
    refresh: bool,
    catalog_only: bool,
    captured_at: str | None,
    max_pages: int | None,
    as_json: bool,
) -> None:
    """Plan or explicitly run public YouTube market collection."""

    channel = _channel_ref(ctx, channel_id)
    try:
        loaded = load_market_profile(channel, profile_path=profile_path)
    except (MarketProfileError, ValueError, OSError, UnicodeError) as exc:
        raise click.ClickException(str(exc)) from exc
    if loaded is None:
        path = channel.strategy_path(profile_path or "strategy/market-profile.yaml")
        raise click.ClickException(
            f"market profile is missing: {path}. Create it before planning a market scan."
        )

    settings = project_settings(ctx)
    public = settings.youtube.public
    try:
        access = resolve_market_analysis_access(public.approval_path)
    except (MarketComplianceError, OSError, UnicodeError) as exc:
        raise click.ClickException(str(exc)) from exc
    if catalog_only:
        access = MarketAnalysisAccess(
            mode="catalog",
            reason="Catalog mode was explicitly requested for this scan.",
            approval=access.approval,
        )
    resolved_max_pages = max_pages or public.max_pages_per_query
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
        max_pages_per_query=resolved_max_pages,
    )
    if dry_run:
        _print_plan(plan, as_json=as_json)
        return
    if not public.api_key:
        raise click.ClickException(
            "youtube.public.api_key or OBIFY_YOUTUBE_PUBLIC_API_KEY is required for a live scan."
        )

    try:
        api = build_public_youtube_api(
            public.api_key,
            num_retries=settings.youtube.max_retries,
        )
        result = scan_public_youtube_market(
            channel,
            plan=plan,
            tracked_channel_ids=loaded.profile.tracked_channel_ids,
            own_channel_id=loaded.profile.own_channel_id,
            api=api,
            options=MarketScanOptions(
                captured_at=captured_at or "",
                record_ttl_days=plan.public_record_ttl_days,
                max_results_per_page=public.max_results_per_query,
                max_pages_per_query=resolved_max_pages,
                search_request_limit=public.search_request_limit,
                data_request_limit=public.data_request_limit,
                refresh=refresh,
            ),
        )
    except (
        MarketScanError,
        MarketScanQuotaExceeded,
        MarketStoreError,
        PublicYouTubeApiError,
        OSError,
        UnicodeError,
        ValueError,
    ) as exc:
        raise click.ClickException(str(exc)) from exc
    _print_scan_result(result, as_json=as_json)


def _print_plan(plan, *, as_json: bool) -> None:
    if as_json:
        click.echo(json.dumps(asdict(plan), indent=2, sort_keys=True))
        return
    click.secho(f"market research plan: {plan.channel_id}", fg="green")
    click.echo(f"profile: {plan.profile_source_path}")
    click.echo(f"analysis mode: {plan.analysis_mode}")
    click.echo(f"mode reason: {plan.analysis_reason}")
    click.echo(
        "public API key: " + ("configured" if plan.public_api_key_configured else "not configured")
    )
    click.echo(f"public record TTL: {plan.public_record_ttl_days} day(s)")
    click.echo(f"queries: {len(plan.queries)}")
    for query in plan.queries:
        dimensions = "/".join((query.region or "global", query.content_format))
        click.echo(f"- {query.query_id} [{dimensions}] {query.text}")
    click.echo(f"search requests: {plan.quota.search_requests}/{plan.quota.search_request_limit}")
    click.echo(f"data request limit: {plan.quota.data_request_limit}")
    click.echo(f"estimated total API requests: {plan.quota.estimated_total_requests}")
    click.echo("live requests: 0")
    for warning in plan.warnings:
        click.echo(f"warning: {warning}")


def _print_scan_result(result, *, as_json: bool) -> None:
    if as_json:
        payload = {
            "reused": result.reused,
            "catalog": asdict(result.catalog),
            "manifest": asdict(result.manifest) if result.manifest else None,
            "quota": asdict(result.quota),
            "manifest_path": str(result.manifest_path),
            "catalog_path": str(result.catalog_path),
        }
        click.echo(json.dumps(payload, indent=2, sort_keys=True))
        return
    action = "reused" if result.reused else "completed"
    click.secho(f"market scan {action}: {result.catalog.scan_id}", fg="green")
    click.echo(f"mode: {result.catalog.analysis_mode}")
    click.echo(f"videos: {len(result.catalog.videos)}")
    click.echo(f"channels: {len(result.catalog.channels)}")
    click.echo(
        f"requests: search={result.quota.search_requests}/"
        f"{result.quota.search_request_limit}, data={result.quota.data_requests}/"
        f"{result.quota.data_request_limit}"
    )
    click.echo(f"expires: {result.catalog.expires_at}")
    click.echo("derived market metrics: none")
    click.echo(f"catalog: {result.catalog_path}")
    click.echo(f"manifest: {result.manifest_path}")
    if result.manifest:
        for warning in result.manifest.warnings:
            click.echo(f"warning: {warning}")
