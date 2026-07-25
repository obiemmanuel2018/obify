"""Pre-channel niche-angle discovery and approved channel creation commands."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

import click
import yaml

from obify.app.cli.root import cli, project_settings
from obify.domain.market_intelligence import MarketAnalysisAccess
from obify.domain.niche_discovery import NicheDiscoveryBrief, NicheDiscoveryReport
from obify.intelligence.market.collection.query_plan import build_market_research_plan
from obify.intelligence.market.collection.scan import (
    MarketScanError,
    MarketScanOptions,
    MarketScanQuotaExceeded,
    scan_public_youtube_market,
)
from obify.intelligence.market.collection.store import MarketStoreError
from obify.intelligence.market.operations.service import (
    MarketOperationsError,
    cleanup_expired_market_data,
)
from obify.intelligence.niche import (
    NicheDiscoveryError,
    NicheDiscoveryOptions,
    NicheDiscoveryStoreError,
    build_niche_market_profile,
    generate_niche_angles,
    load_niche_discovery_report,
    niche_discovery_run_root,
    review_niche_evidence,
    write_niche_discovery_report,
)
from obify.intelligence.youtube import PublicYouTubeApiError, build_public_youtube_api
from obify.storage import ChannelRef


@cli.group(name="niche")
def niche_group() -> None:
    """Discover channel angles before creating a channel."""


@niche_group.command(name="discover")
@click.argument("interest")
@click.option("--audience", required=True, help="The specific viewer the channel should serve.")
@click.option("--region", "regions", multiple=True, help="ISO country code; repeat as needed.")
@click.option(
    "--format",
    "formats",
    type=click.Choice(("long_form", "shorts", "live")),
    multiple=True,
    default=("long_form",),
    show_default=True,
)
@click.option("--language", default="en", show_default=True)
@click.option("--horizon-days", type=click.IntRange(7, 730), default=180, show_default=True)
@click.option("--constraint", "constraints", multiple=True)
@click.option("--candidate-count", type=click.IntRange(3, 8), default=5, show_default=True)
@click.option("--queries-per-angle", type=click.IntRange(1, 3), default=2, show_default=True)
@click.option("--max-results", type=click.IntRange(1, 50), default=10, show_default=True)
@click.option(
    "--model",
    default="openai:gpt-4.1-mini",
    show_default=True,
    help="Planning model; provider:model overrides the default provider.",
)
@click.option(
    "--dry-run", is_flag=True, help="Generate angles and print the zero-network scan plan."
)
@click.option("--captured-at", default=None, help="Deterministic ISO 8601 timestamp.")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def discover_niche_cmd(
    ctx: click.Context,
    interest: str,
    audience: str,
    regions: tuple[str, ...],
    formats: tuple[str, ...],
    language: str,
    horizon_days: int,
    constraints: tuple[str, ...],
    candidate_count: int,
    queries_per_angle: int,
    max_results: int,
    model: str,
    dry_run: bool,
    captured_at: str | None,
    as_json: bool,
) -> None:
    """Turn a broad interest into source-linked channel recommendations."""

    settings = project_settings(ctx)
    try:
        _cleanup_expired_niche_scan_data(settings.content_root)
        agent = _configured_niche_strategist(ctx, model=model)
        draft = generate_niche_angles(
            NicheDiscoveryBrief(
                interest=interest.strip(),
                audience=audience.strip(),
                language=language.strip(),
                regions=tuple(dict.fromkeys(region.strip().upper() for region in regions)),
                formats=tuple(dict.fromkeys(formats)),
                horizon_days=horizon_days,
                constraints=tuple(value.strip() for value in constraints if value.strip()),
            ),
            agent=agent,
            options=NicheDiscoveryOptions(
                candidate_count=candidate_count,
                queries_per_angle=queries_per_angle,
                generated_at=captured_at or "",
            ),
        )
        write_niche_discovery_report(settings.content_root, draft)
        profile = build_niche_market_profile(draft)
        profile_material = json.dumps(asdict(profile), sort_keys=True, separators=(",", ":"))
        public = settings.youtube.public
        plan = build_market_research_plan(
            profile,
            profile_source_path=f"niche-discovery/{draft.run_id}",
            profile_source_sha256=hashlib.sha256(profile_material.encode("utf-8")).hexdigest(),
            access=MarketAnalysisAccess(
                mode="catalog",
                reason="Niche discovery uses qualitative catalog evidence only.",
            ),
            public_api_key_configured=bool(public.api_key),
            public_record_ttl_days=public.record_ttl_days,
            search_request_limit=public.search_request_limit,
            data_request_limit=public.data_request_limit,
            max_results_per_query=max_results,
            max_pages_per_query=1,
        )
        if dry_run:
            _print_niche_dry_run(draft, plan, as_json=as_json)
            return
        if not public.api_key:
            raise click.ClickException(
                "youtube.public.api_key or OBIFY_YOUTUBE_PUBLIC_API_KEY is required for a live niche scan."
            )
        run_root = niche_discovery_run_root(settings.content_root, draft.run_id)
        run_root.mkdir(parents=True, exist_ok=True)
        scan = scan_public_youtube_market(
            ChannelRef(root=run_root, channel_id=draft.run_id),
            plan=plan,
            tracked_channel_ids=(),
            api=build_public_youtube_api(
                public.api_key,
                num_retries=settings.youtube.max_retries,
            ),
            options=MarketScanOptions(
                captured_at=captured_at or "",
                record_ttl_days=plan.public_record_ttl_days,
                max_results_per_page=max_results,
                max_pages_per_query=1,
                search_request_limit=public.search_request_limit,
                data_request_limit=public.data_request_limit,
            ),
        )
        report = review_niche_evidence(
            draft,
            catalog=scan.catalog,
            research_plan=plan,
            agent=agent,
            warnings=scan.manifest.warnings if scan.manifest else (),
        )
        report_path = write_niche_discovery_report(settings.content_root, report)
    except click.ClickException:
        raise
    except (
        NicheDiscoveryError,
        NicheDiscoveryStoreError,
        MarketScanError,
        MarketScanQuotaExceeded,
        MarketStoreError,
        MarketOperationsError,
        PublicYouTubeApiError,
        OSError,
        UnicodeError,
        ValueError,
    ) as exc:
        raise click.ClickException(str(exc)) from exc
    _print_niche_report(report, report_path=report_path, as_json=as_json)


@niche_group.command(name="show")
@click.argument("run_id", required=False)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def show_niche_cmd(ctx: click.Context, run_id: str | None, as_json: bool) -> None:
    """Show the current or specified niche discovery report."""

    try:
        report = load_niche_discovery_report(project_settings(ctx).content_root, run_id)
    except (NicheDiscoveryStoreError, OSError, UnicodeError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    if report is None:
        raise click.ClickException("no niche discovery report exists yet")
    report_path = (
        niche_discovery_run_root(project_settings(ctx).content_root, report.run_id) / "report.json"
    )
    _print_niche_report(report, report_path=report_path, as_json=as_json)


@niche_group.command(name="create-channel")
@click.argument("channel_id")
@click.option("--run-id", default=None, help="Discovery run; defaults to the current report.")
@click.option(
    "--angle",
    "angle_id",
    default=None,
    help="Choose a specific angle; defaults to the report recommendation.",
)
@click.option("--name", default=None, help="Channel name; defaults to the first suggested name.")
@click.option(
    "--force", is_flag=True, help="Overwrite scaffold configuration in an existing folder."
)
@click.pass_context
def create_niche_channel_cmd(
    ctx: click.Context,
    channel_id: str,
    run_id: str | None,
    angle_id: str | None,
    name: str | None,
    force: bool,
) -> None:
    """Create a normal Obify channel from an explicitly accepted niche angle."""

    from obify.app.cli.commands import (
        _channel_config,
        _clean_workspace_slug,
        _create_channel_workspace,
        _write_channel_yaml_if_missing,
    )

    settings = project_settings(ctx)
    try:
        report = load_niche_discovery_report(settings.content_root, run_id)
        if report is None:
            raise NicheDiscoveryStoreError("no niche discovery report exists yet")
        if _report_is_expired(report):
            raise NicheDiscoveryError(
                "this niche report is expired; run obify niche discover again before creating a channel"
            )
        selected_id = angle_id or report.recommended_angle_id
        if selected_id is None:
            raise NicheDiscoveryError(
                "this report has no recommendation; pass --angle to make an explicit creator choice"
            )
        angle = report.angle(selected_id)
        if angle is None:
            raise NicheDiscoveryError(f"unknown niche angle: {selected_id}")
        slug = _clean_workspace_slug(channel_id, label="channel id")
        channel_root = settings.content_root / "channels" / slug
        if channel_root.exists() and not force:
            raise NicheDiscoveryError(
                f"channel already exists: {channel_root}. Pass --force to replace its scaffold configuration."
            )
        channel_name = (name or angle.suggested_channel_names[0]).strip()
        if not channel_name:
            raise NicheDiscoveryError("channel name cannot be empty")
        _create_channel_workspace(
            channel_root,
            channel_id=slug,
            name=channel_name,
            force=force,
        )
        config = _channel_config(channel_id=slug, name=channel_name)
        config["audience"] = angle.target_audience
        config["agents"]["roles"]["niche_strategist"] = True
        _write_channel_yaml_if_missing(
            channel_root / "channel.yaml",
            config,
            force=True,
        )
        _write_yaml(
            channel_root / "strategy" / "channel-strategy.yaml",
            _channel_strategy(slug, angle, formats=report.brief.formats),
        )
        _write_yaml(
            channel_root / "strategy" / "market-profile.yaml",
            _market_profile(slug, report, angle),
        )
        _write_json(
            channel_root / "cache" / "intelligence" / "niche-origin.json",
            {
                "schema_version": 1,
                "run_id": report.run_id,
                "angle_id": angle.angle_id,
                "report_status": report.status,
                "creator_selected": True,
                "source_report": str(
                    niche_discovery_run_root(settings.content_root, report.run_id) / "report.json"
                ),
            },
        )
    except click.ClickException:
        raise
    except (
        NicheDiscoveryError,
        NicheDiscoveryStoreError,
        OSError,
        UnicodeError,
        ValueError,
    ) as exc:
        raise click.ClickException(str(exc)) from exc
    click.secho(f"channel created from niche angle: {slug}", fg="green")
    click.echo(f"angle: {angle.angle_id} - {angle.name}")
    click.echo(f"channel: {channel_root}")
    click.echo(f"strategy: {channel_root / 'strategy' / 'channel-strategy.yaml'}")
    click.echo(f"market profile: {channel_root / 'strategy' / 'market-profile.yaml'}")


def _configured_niche_strategist(ctx: click.Context, *, model: str):
    from obify.app.cli.commands import _v2_agent_registry_for_settings

    provider = model.split(":", 1)[0].strip().lower() if ":" in model else "openai"
    provider = "anthropic" if provider == "claude" else provider
    config = {
        "models": {
            "default_provider": provider,
            "creative": {
                "provider": provider,
                "planning": {"model": model, "temperature": 0.2},
            },
        },
        "agents": {
            "enabled": True,
            "fallback_policy": "block",
            "roles": {"niche_strategist": True},
        },
    }
    registry = _v2_agent_registry_for_settings(config, project_settings(ctx))
    agent = registry.get("niche_strategist") if registry else None
    if agent is None:
        raise click.ClickException("could not configure the niche_strategist agent")
    return agent


def _cleanup_expired_niche_scan_data(content_root: Path) -> None:
    runs_root = content_root / "niche-discovery" / "runs"
    if not runs_root.exists():
        return
    for path in runs_root.iterdir():
        if not path.is_dir() or not path.name.startswith("niche-run-"):
            continue
        cleanup_expired_market_data(
            ChannelRef(root=path, channel_id=path.name),
            apply=True,
        )


def _report_is_expired(report: NicheDiscoveryReport) -> bool:
    if report.expires_at is None:
        return False
    candidate = report.expires_at.strip().replace("Z", "+00:00")
    expires = datetime.fromisoformat(candidate)
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    return expires.astimezone(timezone.utc) <= datetime.now(timezone.utc)


def _channel_strategy(channel_id: str, angle, *, formats: tuple[str, ...]) -> dict:
    return {
        "schema_version": 1,
        "document_version": 1,
        "channel_id": channel_id,
        "channel_promise": angle.channel_promise,
        "target_audience": angle.target_audience,
        "content_pillars": list(angle.content_pillars),
        "exclusions": [],
        "preferred_formats": list(formats),
        "duration_bands_sec": [],
        "voice_principles": [],
        "evidence_principles": ["Separate sourced facts from inference and creative judgment."],
        "visual_principles": [],
        "packaging_principles": [],
        "retention_principles": [],
        "goals": ["Build a consistent library around the selected channel promise."],
        "priorities": list(angle.content_pillars),
        "selected_opportunity_id": None,
        "opportunities": [],
    }


def _market_profile(channel_id: str, report: NicheDiscoveryReport, angle) -> dict:
    return {
        "schema_version": 1,
        "channel_id": channel_id,
        "niche": angle.niche,
        "audience": angle.target_audience,
        "language": report.brief.language,
        "regions": list(report.brief.regions),
        "formats": list(report.brief.formats),
        "horizon_days": report.brief.horizon_days,
        "seed_topics": list(angle.content_pillars),
        "seed_queries": list(angle.seed_queries),
        "exclusions": list(report.brief.constraints),
        "own_channel_id": None,
        "tracked_channel_ids": [],
        "objectives": ["Find current source-rich opportunities within the selected angle."],
        "max_queries": 20,
    }


def _write_yaml(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(value, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )


def _write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + "\n",
        encoding="utf-8",
    )


def _print_niche_dry_run(report, plan, *, as_json: bool) -> None:
    if as_json:
        click.echo(
            json.dumps(
                {"report": asdict(report), "research_plan": asdict(plan)},
                indent=2,
                sort_keys=True,
            )
        )
        return
    click.secho(f"niche discovery draft: {report.run_id}", fg="green")
    for angle in report.angles:
        click.echo(f"- {angle.angle_id}: {angle.name}")
        for query in angle.seed_queries:
            click.echo(f"  query: {query}")
    click.echo(f"planned YouTube searches: {plan.quota.search_requests}")
    click.echo("live requests: 0")


def _print_niche_report(report, *, report_path: Path, as_json: bool) -> None:
    if as_json:
        click.echo(
            json.dumps(
                {"report": asdict(report), "report_path": str(report_path)},
                indent=2,
                sort_keys=True,
            )
        )
        return
    click.secho(f"niche discovery: {report.run_id}", fg="green")
    click.echo(f"status: {report.status}")
    if report.recommended_angle_id:
        winner = report.angle(report.recommended_angle_id)
        click.echo(f"recommended: {winner.name if winner else report.recommended_angle_id}")
        if winner:
            click.echo(f"promise: {winner.channel_promise}")
            click.echo(f"suggested channel: {winner.suggested_channel_names[0]}")
    click.echo(f"rationale: {report.rationale or 'No final recommendation was made.'}")
    click.echo("alternatives:")
    for angle in report.angles:
        marker = "*" if angle.angle_id == report.recommended_angle_id else "-"
        click.echo(f"{marker} {angle.angle_id}: {angle.name}")
    click.echo("creator approval required: yes")
    click.echo(f"report: {report_path}")
