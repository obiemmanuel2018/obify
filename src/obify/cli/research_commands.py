from __future__ import annotations

import asyncio
from pathlib import Path

import click

from obify.cli.root import _resolve_story_path, cli
from obify.core.settings import Settings
from obify.planning.development.story import parse_story_file
from obify.research import ResearchRequest, ResearchService
from obify.research.providers import (
    GPTResearcherProvider,
    check_gpt_researcher_readiness,
)


@cli.group(name="research")
def research_cmd() -> None:
    """Run and inspect upstream research providers."""


@research_cmd.command(name="readiness")
@click.pass_context
def research_readiness_cmd(ctx: click.Context) -> None:
    """Check research provider configuration without running network research."""
    settings: Settings = ctx.obj["settings"]
    issues = _research_readiness(settings)
    if issues:
        click.secho("Research readiness: blocked", fg="red")
        for issue in issues:
            click.secho(f"- {issue.message}", fg="red")
        raise click.ClickException("research provider is not ready")
    click.secho("Research readiness: ready", fg="green")
    click.echo(f"provider: {settings.research.provider}")
    click.echo(f"depth: {settings.research.depth}")


@research_cmd.command(name="run")
@click.argument("story_path", type=click.Path(path_type=Path))
@click.option("--provider", "provider_override", default=None, help="Research provider override.")
@click.option("--query", default=None, help="Override the query derived from story.md.")
@click.pass_context
def research_run_cmd(
    ctx: click.Context,
    story_path: Path,
    provider_override: str | None,
    query: str | None,
) -> None:
    """Run research for a story/video and persist raw + normalized artifacts."""
    settings: Settings = ctx.obj["settings"]
    selected_provider = provider_override or settings.research.provider
    if selected_provider != "gpt_researcher":
        raise click.UsageError("research run currently supports provider 'gpt_researcher'")
    issues = _research_readiness(settings)
    if issues:
        for issue in issues:
            click.secho(f"blocked: {issue.message}", fg="red")
        raise click.ClickException("research provider is not ready")

    story = _resolve_story_path(story_path, settings)
    request = parse_story_file(story)
    research_request = ResearchRequest(
        query=query or request.topic or request.title or request.body[:240],
        content_path=request.path,
        reporting_cutoff=request.reporting_cutoff,
        content_mode=request.content_mode,
        format_profile=request.format_profile,
        metadata=request.metadata,
    )
    click.echo(f"Research: {story}")
    click.echo(f"provider: {selected_provider}")
    service = ResearchService(GPTResearcherProvider(settings.research))
    dossier = asyncio.run(service.research(research_request))
    click.secho("Research complete", fg="green")
    click.echo(f"sources: {len(dossier.sources)}")
    click.echo(f"claims: {len(dossier.claims)}")
    click.echo(f"media candidates: {len(dossier.media_candidates)}")
    click.echo(f"dossier: {story.parent / 'cache' / 'research' / 'dossier.json'}")


def _research_readiness(settings: Settings):
    if settings.research.provider == "manual":
        return ()
    if settings.research.provider == "gpt_researcher":
        return check_gpt_researcher_readiness(settings.research)
    return ()
