from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path

import click

from obify.cli.research_commands import (
    _research_discovery_max_topics,
    _research_settings_for_story,
    _utc_reporting_cutoff,
    _write_story_frontmatter_value,
)
from obify.cli.root import _resolve_story_path, cli
from obify.core.settings import Settings
from obify.planning.development.story import parse_story_file
from obify.research import ResearchRequest, ResearchService
from obify.research.providers import (
    TavilyTopicDiscoveryProvider,
    check_tavily_topic_discovery_readiness,
)
from obify.services.discovery import (
    select_discovery_topic,
    write_topic_discovery,
)
from obify.services.scripts import with_channel_context


@cli.group(name="discover")
def discover_cmd() -> None:
    """Discover episode angles for recurring channels."""


@discover_cmd.command(name="topics")
@click.argument("story_path", type=click.Path(path_type=Path))
@click.option("--provider", "provider_override", default=None, help="Research provider override.")
@click.option("--query", default=None, help="Optional focus inside the channel beat.")
@click.option(
    "--limit",
    "topic_limit",
    default=None,
    type=click.IntRange(1, 20),
    help="Number of topics to return. Defaults to research.discovery.max_topics.",
)
@click.option(
    "--max-topics",
    "legacy_max_topics",
    default=None,
    type=click.IntRange(1, 20),
    hidden=True,
)
@click.pass_context
def discover_topics_cmd(
    ctx: click.Context,
    story_path: Path,
    provider_override: str | None,
    query: str | None,
    topic_limit: int | None,
    legacy_max_topics: int | None,
) -> None:
    """Find and rank candidate episode topics for a recurring channel."""
    settings: Settings = ctx.obj["settings"]
    selected_provider = provider_override or "tavily"
    if selected_provider != "tavily":
        raise click.UsageError("discover topics currently supports provider 'tavily'")
    issues = _topic_discovery_readiness(settings)
    if issues:
        for issue in issues:
            click.secho(f"blocked: {issue.message}", fg="red")
        raise click.ClickException("research provider is not ready")

    story = _resolve_story_path(story_path, settings)
    if topic_limit is not None and legacy_max_topics is not None:
        raise click.UsageError("use --limit; --max-topics is deprecated")
    selected_max_topics = (
        topic_limit
        if topic_limit is not None
        else legacy_max_topics or _research_discovery_max_topics(settings, story)
    )
    request = _story_request_with_cutoff(story)
    metadata = {
        **request.metadata,
        "discovery_stage": "topics",
        "max_topics": selected_max_topics,
    }
    if query:
        metadata["query_focus"] = query
    research_request = ResearchRequest(
        query=query or request.topic or request.title or request.body[:240] or "Topic discovery",
        content_path=request.path,
        reporting_cutoff=request.reporting_cutoff,
        content_mode=request.content_mode,
        format_profile=request.format_profile,
        metadata=metadata,
    )
    click.echo(f"Discover topics: {story}")
    click.echo(f"provider: {selected_provider}")
    if query:
        click.echo(f"focus: {query}")
    research_settings = _research_settings_for_story(settings, story, stage="discovery")
    service = ResearchService(
        TavilyTopicDiscoveryProvider(
            research_settings,
            progress_callback=_tavily_progress,
        )
    )
    dossier = asyncio.run(service.research(research_request))
    if request.generated_cutoff:
        _write_story_frontmatter_value(story, "reporting_cutoff", request.reporting_cutoff)
    result = write_topic_discovery(dossier, story_path=story, max_topics=selected_max_topics)
    click.secho("Topic discovery complete", fg="green")
    if request.generated_cutoff:
        click.echo(f"reporting_cutoff: {request.reporting_cutoff}")
    click.echo(f"topics: {len(result.topics)}")
    click.echo(f"topics_file: {result.topics_path}")
    for topic in result.topics:
        click.echo(f"{topic.index}. {topic.title}")


@discover_cmd.command(name="select")
@click.argument("story_path", type=click.Path(path_type=Path))
@click.option("--topic", "topic_number", required=True, type=click.IntRange(1, 100))
@click.pass_context
def discover_select_cmd(ctx: click.Context, story_path: Path, topic_number: int) -> None:
    """Select a discovered topic by number and write it into story.md."""
    settings: Settings = ctx.obj["settings"]
    story = _resolve_story_path(story_path, settings)
    try:
        result = select_discovery_topic(story, topic_number)
    except (FileNotFoundError, IndexError, KeyError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.secho("Topic selected", fg="green")
    click.echo(f"topic: {result.topic.index}. {result.topic.title}")
    click.echo(f"research updated: {result.research_path}")


class _StoryRequestWithCutoff:
    def __init__(self, request, generated_cutoff: bool):
        self._request = request
        self.generated_cutoff = generated_cutoff

    def __getattr__(self, name):
        return getattr(self._request, name)


def _story_request_with_cutoff(story: Path) -> _StoryRequestWithCutoff:
    request = with_channel_context(parse_story_file(story))
    if request.content_mode != "news" or request.reporting_cutoff:
        return _StoryRequestWithCutoff(request, False)
    cutoff = _utc_reporting_cutoff()
    return _StoryRequestWithCutoff(
        replace(
            request,
            reporting_cutoff=cutoff,
            frontmatter={**request.frontmatter, "reporting_cutoff": cutoff},
        ),
        True,
    )


def _topic_discovery_readiness(settings: Settings):
    return check_tavily_topic_discovery_readiness(settings.research)


def _tavily_progress(event: str, data: dict) -> None:
    if event == "planning":
        click.echo(f"Tavily: running {data['query_count']} news search queries")
    elif event == "search_start":
        click.echo(
            f"Tavily: searching {data['index']}/{data['total']} - "
            f"{_short_query(data['query'])}"
        )
    elif event == "search_done":
        click.echo(
            f"Tavily: query {data['index']}/{data['total']} returned "
            f"{data['result_count']} results"
        )
    elif event == "ranking":
        click.echo("Tavily: ranking and deduplicating candidate sources")
    elif event == "complete":
        click.echo(
            f"Tavily: built {data['topic_count']} topics from {data['candidate_count']} candidates"
        )


def _short_query(value: str, *, limit: int = 96) -> str:
    query = " ".join(str(value).split())
    if len(query) <= limit:
        return query
    return query[: limit - 3].rstrip() + "..."
