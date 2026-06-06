from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path

import click

from obify.cli.research_commands import (
    _research_readiness,
    _research_settings_for_story,
    _utc_reporting_cutoff,
    _write_story_frontmatter_value,
)
from obify.cli.root import _resolve_story_path, cli
from obify.core.settings import Settings
from obify.planning.development.story import parse_story_file
from obify.research import ResearchRequest, ResearchService
from obify.research.providers import GPTResearcherProvider
from obify.services.discovery import write_discovery_result
from obify.services.scripts import with_channel_context


@cli.group(name="discover")
def discover_cmd() -> None:
    """Discover episode angles for recurring channels."""


@discover_cmd.command(name="episode")
@click.argument("story_path", type=click.Path(path_type=Path))
@click.option("--provider", "provider_override", default=None, help="Research provider override.")
@click.option("--query", default=None, help="Override the query derived from story.md.")
@click.option(
    "--write-story",
    is_flag=True,
    help="Write the discovery result into story.md as a Discovery Result section.",
)
@click.pass_context
def discover_episode_cmd(
    ctx: click.Context,
    story_path: Path,
    provider_override: str | None,
    query: str | None,
    write_story: bool,
) -> None:
    """Run discovery research and write a reusable discovery summary."""
    settings: Settings = ctx.obj["settings"]
    selected_provider = provider_override or settings.research.provider
    if selected_provider != "gpt_researcher":
        raise click.UsageError("discover episode currently supports provider 'gpt_researcher'")
    issues = _research_readiness(settings)
    if issues:
        for issue in issues:
            click.secho(f"blocked: {issue.message}", fg="red")
        raise click.ClickException("research provider is not ready")

    story = _resolve_story_path(story_path, settings)
    request = with_channel_context(parse_story_file(story))
    generated_cutoff = None
    if request.content_mode == "news" and not request.reporting_cutoff:
        generated_cutoff = _utc_reporting_cutoff()
        request = replace(
            request,
            reporting_cutoff=generated_cutoff,
            frontmatter={**request.frontmatter, "reporting_cutoff": generated_cutoff},
        )

    research_request = ResearchRequest(
        query=query or request.topic or request.title or request.body[:240],
        content_path=request.path,
        reporting_cutoff=request.reporting_cutoff,
        content_mode=request.content_mode,
        format_profile=request.format_profile,
        metadata=request.metadata,
    )
    click.echo(f"Discover: {story}")
    click.echo(f"provider: {selected_provider}")
    service = ResearchService(GPTResearcherProvider(_research_settings_for_story(settings, story)))
    dossier = asyncio.run(service.research(research_request))
    if generated_cutoff:
        _write_story_frontmatter_value(story, "reporting_cutoff", generated_cutoff)
    result = write_discovery_result(dossier, story_path=story, write_story=write_story)
    click.secho("Discovery complete", fg="green")
    if generated_cutoff:
        click.echo(f"reporting_cutoff: {generated_cutoff}")
    click.echo(f"sources: {len(dossier.sources)}")
    click.echo(f"claims: {len(dossier.claims)}")
    click.echo(f"discovery: {result.discovery_path}")
    if result.wrote_story:
        click.echo(f"story updated: {story}")
    else:
        click.echo("story unchanged: pass --write-story to add the Discovery Result section")
