"""Opt-in operational controls for public YouTube market intelligence."""

from __future__ import annotations

import json
import re
from dataclasses import asdict

import click

from obify.app.cli.root import cli, project_settings
from obify.intelligence.market import (
    MarketComplianceError,
    MarketProfileError,
    build_market_research_plan,
    load_market_profile,
    resolve_market_analysis_access,
)
from obify.intelligence.market.operations.service import (
    MarketOperationsError,
    apply_market_watchlist,
    build_market_operations_event,
    build_market_operations_status,
    cleanup_expired_market_data,
    configure_market_operations_policy,
    default_market_operations_policy,
    set_market_watch_entry,
)
from obify.intelligence.market.operations.store import (
    load_market_operations_policy,
    write_market_operations_event,
    write_market_operations_export,
    write_market_operations_policy,
    write_market_operations_status,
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


def _strategy_group() -> click.Group:
    group = cli.commands.get("strategy")
    if not isinstance(group, click.Group):
        raise RuntimeError("strategy command group must be registered before market operations")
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


@_strategy_group().group(name="market-ops")
def strategy_market_operations_group() -> None:
    """Observe and operate opt-in public-market refresh infrastructure."""


@strategy_market_operations_group.command(name="configure")
@click.argument("channel_id")
@click.option(
    "--schedule/--no-schedule", default=None, help="Explicitly enable or disable due scans."
)
@click.option("--refresh-hours", type=click.IntRange(min=1), default=None)
@click.option("--daily-search-budget", type=click.IntRange(min=1), default=None)
@click.option("--daily-data-budget", type=click.IntRange(min=1), default=None)
@click.option(
    "--auto-cleanup/--no-auto-cleanup",
    default=None,
    help="Explicitly enable or disable expired-data cleanup during a due scan.",
)
@click.pass_context
def strategy_market_operations_configure_cmd(
    ctx: click.Context,
    channel_id: str,
    schedule: bool | None,
    refresh_hours: int | None,
    daily_search_budget: int | None,
    daily_data_budget: int | None,
    auto_cleanup: bool | None,
) -> None:
    """Create or update the optional operations policy."""

    channel = _channel_ref(ctx, channel_id)

    def configure():
        current = load_market_operations_policy(channel)
        policy = configure_market_operations_policy(
            current,
            channel_id=channel.channel_id,
            scheduling_enabled=schedule,
            refresh_interval_hours=refresh_hours,
            daily_search_request_budget=daily_search_budget,
            daily_data_request_budget=daily_data_budget,
            automatic_expiry_cleanup_enabled=auto_cleanup,
        )
        path = write_market_operations_policy(
            channel,
            policy,
            expected_version=current.document_version if current is not None else 0,
        )
        event = build_market_operations_event(
            channel.channel_id,
            action="configure",
            mode="enabled" if policy.scheduling_enabled else "disabled",
            outcome="policy_written",
            artifact_ids=(str(policy.document_version),),
        )
        write_market_operations_event(channel, event)
        return policy, path

    policy, path = _friendly(configure)
    click.secho(f"market operations configured: {channel.channel_id}", fg="green")
    click.echo(f"scheduled refresh: {'enabled' if policy.scheduling_enabled else 'disabled'}")
    click.echo(f"refresh interval: {policy.refresh_interval_hours} hours")
    click.echo(
        f"daily budget: search={policy.daily_search_request_budget} "
        f"data={policy.daily_data_request_budget}"
    )
    click.echo(
        "automatic expiry cleanup: "
        + ("enabled" if policy.automatic_expiry_cleanup_enabled else "disabled")
    )
    click.echo("production trigger: none")
    click.echo("publishing trigger: none")
    click.echo(f"path: {path}")


@strategy_market_operations_group.command(name="watch")
@click.argument("channel_id")
@click.option("--kind", type=click.Choice(("topic", "query", "channel")), required=True)
@click.option("--value", required=True)
@click.option("--enable/--disable", default=True)
@click.pass_context
def strategy_market_operations_watch_cmd(
    ctx: click.Context,
    channel_id: str,
    kind: str,
    value: str,
    enable: bool,
) -> None:
    """Add, enable, or disable one source for future due scans."""

    channel = _channel_ref(ctx, channel_id)

    def update():
        current = load_market_operations_policy(channel)
        if current is None:
            current = default_market_operations_policy(channel.channel_id)
            expected_version = 0
        else:
            expected_version = current.document_version
        policy = set_market_watch_entry(current, kind=kind, value=value, enabled=enable)
        entry = next(
            item for item in policy.watchlist if item.kind == kind and item.value == value.strip()
        )
        path = write_market_operations_policy(
            channel,
            policy,
            expected_version=expected_version,
        )
        event = build_market_operations_event(
            channel.channel_id,
            action="watchlist_update",
            mode="enable" if enable else "disable",
            outcome="policy_written",
            artifact_ids=(entry.entry_id,),
        )
        write_market_operations_event(channel, event)
        return policy, path, entry

    policy, path, entry = _friendly(update)
    click.secho(
        f"market watch {'enabled' if entry.enabled else 'disabled'}: {entry.entry_id}", fg="green"
    )
    click.echo(f"{entry.kind}: {entry.value}")
    click.echo(f"scheduled refresh: {'enabled' if policy.scheduling_enabled else 'disabled'}")
    click.echo(f"path: {path}")


@strategy_market_operations_group.command(name="status")
@click.argument("channel_id")
@click.option("--as-of", default=None, help="Deterministic ISO 8601 audit timestamp.")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def strategy_market_operations_status_cmd(
    ctx: click.Context,
    channel_id: str,
    as_of: str | None,
    as_json: bool,
) -> None:
    """Audit schedule, quota, expiry, approval, and policy state without network access."""

    channel = _channel_ref(ctx, channel_id)
    policy = _friendly(lambda: load_market_operations_policy(channel))
    status = _friendly(
        lambda: build_market_operations_status(
            channel,
            policy,
            approval_path=project_settings(ctx).youtube.public.approval_path,
            as_of=as_of,
        )
    )
    _friendly(lambda: write_market_operations_status(channel, status))
    if as_json:
        click.echo(json.dumps(asdict(status), indent=2, sort_keys=True))
        return
    _print_status(status)


@strategy_market_operations_group.command(name="run")
@click.argument("channel_id")
@click.option("--captured-at", default=None, help="Deterministic ISO 8601 scan timestamp.")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def strategy_market_operations_run_cmd(
    ctx: click.Context,
    channel_id: str,
    captured_at: str | None,
    as_json: bool,
) -> None:
    """Run one due, budgeted, scan-only refresh when scheduling is enabled."""

    channel = _channel_ref(ctx, channel_id)
    settings = project_settings(ctx)
    public = settings.youtube.public

    def run():
        policy = load_market_operations_policy(channel)
        if policy is None or not policy.scheduling_enabled:
            raise MarketOperationsError(
                f"Scheduled refresh is disabled. Run: obify strategy market-ops configure "
                f"{channel_id} --schedule"
            )
        loaded = load_market_profile(channel)
        if loaded is None:
            raise MarketOperationsError(
                f"Market profile is missing: {channel.strategy_path('strategy/market-profile.yaml')}"
            )
        profile = apply_market_watchlist(loaded.profile, policy)
        access = resolve_market_analysis_access(public.approval_path)
        plan = build_market_research_plan(
            profile,
            profile_source_path=loaded.source_path,
            profile_source_sha256=loaded.source_sha256,
            access=access,
            public_api_key_configured=bool(public.api_key),
            public_record_ttl_days=public.record_ttl_days,
            search_request_limit=min(
                public.search_request_limit, policy.daily_search_request_budget
            ),
            data_request_limit=min(public.data_request_limit, policy.daily_data_request_budget),
            max_results_per_query=public.max_results_per_query,
            max_pages_per_query=public.max_pages_per_query,
        )
        estimated_data = plan.quota.estimated_total_requests - plan.quota.search_requests
        status = build_market_operations_status(
            channel,
            policy,
            approval_path=public.approval_path,
            estimated_search_requests=plan.quota.search_requests,
            estimated_data_requests=estimated_data,
            as_of=captured_at,
        )
        write_market_operations_status(channel, status)
        if status.refresh_job.status != "ready":
            raise MarketOperationsError(status.refresh_job.reason)
        if not public.api_key:
            raise MarketOperationsError(
                "youtube.public.api_key or OBIFY_YOUTUBE_PUBLIC_API_KEY is required."
            )
        cleanup = None
        if policy.automatic_expiry_cleanup_enabled:
            cleanup = cleanup_expired_market_data(
                channel,
                as_of=status.evaluated_at,
                apply=True,
                approval_revoked=status.approval_status == "revoked",
            )
        api = build_public_youtube_api(
            public.api_key,
            num_retries=settings.youtube.max_retries,
        )
        result = scan_public_youtube_market(
            channel,
            plan=plan,
            tracked_channel_ids=profile.tracked_channel_ids,
            own_channel_id=profile.own_channel_id,
            api=api,
            options=MarketScanOptions(
                captured_at=status.evaluated_at,
                record_ttl_days=plan.public_record_ttl_days,
                max_results_per_page=public.max_results_per_query,
                max_pages_per_query=public.max_pages_per_query,
                search_request_limit=min(
                    public.search_request_limit,
                    status.refresh_job.remaining_search_budget,
                ),
                data_request_limit=min(
                    public.data_request_limit,
                    status.refresh_job.remaining_data_budget,
                ),
                refresh=True,
            ),
        )
        event = build_market_operations_event(
            channel.channel_id,
            action="scheduled_refresh",
            mode="scan_only",
            outcome="completed",
            occurred_at=status.evaluated_at,
            artifact_ids=(result.catalog.scan_id,),
        )
        write_market_operations_event(channel, event)
        return result, cleanup

    result, cleanup = _friendly(run)
    payload = {
        "scan_id": result.catalog.scan_id,
        "reused": result.reused,
        "quota": asdict(result.quota),
        "cleanup": asdict(cleanup) if cleanup is not None else None,
        "scan_only": True,
        "production_triggered": False,
        "publishing_triggered": False,
    }
    if as_json:
        click.echo(json.dumps(payload, indent=2, sort_keys=True))
        return
    click.secho(f"scheduled market refresh complete: {result.catalog.scan_id}", fg="green")
    click.echo(f"quota: search={result.quota.search_requests} data={result.quota.data_requests}")
    click.echo("downstream map/signals/decision: unchanged")
    click.echo("production triggered: no")
    click.echo("publishing triggered: no")


@strategy_market_operations_group.command(name="prune")
@click.argument("channel_id")
@click.option("--as-of", default=None, help="Deterministic ISO 8601 cleanup timestamp.")
@click.option("--apply", is_flag=True, help="Delete only listed expired market artifacts.")
@click.option("--yes", is_flag=True, help="Confirm an applied cleanup without prompting.")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def strategy_market_operations_prune_cmd(
    ctx: click.Context,
    channel_id: str,
    as_of: str | None,
    apply: bool,
    yes: bool,
    as_json: bool,
) -> None:
    """Preview or explicitly apply bounded expiry and revocation cleanup."""

    channel = _channel_ref(ctx, channel_id)
    if apply and not yes:
        raise click.ClickException("Applied cleanup requires both --apply and --yes.")
    policy = _friendly(lambda: load_market_operations_policy(channel))
    status = _friendly(
        lambda: build_market_operations_status(
            channel,
            policy,
            approval_path=project_settings(ctx).youtube.public.approval_path,
            as_of=as_of,
        )
    )
    report = _friendly(
        lambda: cleanup_expired_market_data(
            channel,
            as_of=status.evaluated_at,
            apply=apply,
            approval_revoked=status.approval_status == "revoked",
        )
    )
    event = build_market_operations_event(
        channel.channel_id,
        action="prune",
        mode="apply" if apply else "dry_run",
        outcome=f"{len(report.actions)}_actions",
        occurred_at=status.evaluated_at,
        artifact_ids=(report.cleanup_id,),
    )
    _friendly(lambda: write_market_operations_event(channel, event))
    if as_json:
        click.echo(json.dumps(asdict(report), indent=2, sort_keys=True))
        return
    mode = "applied" if apply else "dry-run"
    click.secho(f"market cleanup: {channel.channel_id} ({mode})", fg="green")
    click.echo(f"actions: {len(report.actions)}")
    for item in report.actions:
        click.echo(f"- {item.action}: {item.relative_path} ({item.reason})")
    click.echo("production triggered: no")
    click.echo("publishing triggered: no")


@strategy_market_operations_group.command(name="export")
@click.argument("channel_id")
@click.option("--as-of", default=None)
@click.pass_context
def strategy_market_operations_export_cmd(
    ctx: click.Context,
    channel_id: str,
    as_of: str | None,
) -> None:
    """Write a credential-free operational status and cleanup preview."""

    channel = _channel_ref(ctx, channel_id)
    policy = _friendly(lambda: load_market_operations_policy(channel))
    effective = policy or default_market_operations_policy(channel.channel_id)
    status = _friendly(
        lambda: build_market_operations_status(
            channel,
            policy,
            approval_path=project_settings(ctx).youtube.public.approval_path,
            as_of=as_of,
        )
    )
    cleanup = _friendly(
        lambda: cleanup_expired_market_data(
            channel,
            as_of=status.evaluated_at,
            apply=False,
            approval_revoked=status.approval_status == "revoked",
        )
    )
    path = _friendly(
        lambda: write_market_operations_export(
            channel,
            policy=effective,
            status=status,
            cleanup=cleanup,
        )
    )
    event = build_market_operations_event(
        channel.channel_id,
        action="export",
        mode="sanitized",
        outcome="written",
        occurred_at=status.evaluated_at,
        artifact_ids=(path.name,),
    )
    _friendly(lambda: write_market_operations_event(channel, event))
    click.secho(f"market operations export: {channel.channel_id}", fg="green")
    click.echo("public records included: no")
    click.echo("credentials included: no")
    click.echo(f"path: {path}")


def _print_status(status) -> None:
    color = "red" if any(item.severity == "error" for item in status.alerts) else "green"
    click.secho(f"market operations: {status.channel_id}", fg=color)
    click.echo(f"scheduled refresh: {'enabled' if status.scheduling_enabled else 'disabled'}")
    click.echo(f"refresh job: {status.refresh_job.status} ({status.refresh_job.reason})")
    click.echo(
        f"quota: search={status.quota.search_requests}/{status.quota.search_request_budget} "
        f"data={status.quota.data_requests}/{status.quota.data_request_budget}"
    )
    click.echo(f"approval: {status.approval_mode} ({status.approval_status or '-'})")
    click.echo(f"watchlist: {status.enabled_watchlist_count}/{status.watchlist_count} enabled")
    for item in status.alerts:
        click.echo(f"- [{item.severity}] {item.code}: {item.message}")
        click.echo(f"  next: {item.remediation}")
    click.echo("production triggered: no")
    click.echo("publishing triggered: no")


def _friendly(action):
    try:
        return action()
    except (
        MarketComplianceError,
        MarketOperationsError,
        MarketProfileError,
        MarketScanError,
        MarketScanQuotaExceeded,
        MarketStoreError,
        PublicYouTubeApiError,
        OSError,
        UnicodeError,
        ValueError,
    ) as exc:
        raise click.ClickException(str(exc)) from exc
