from __future__ import annotations

import asyncio
import re
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import click
import yaml

from obify.cli.root import _resolve_story_path, cli
from obify.core.project import load_project_config
from obify.core.settings import Settings
from obify.planning.development.story import parse_story_file
from obify.research import ResearchRequest, ResearchService
from obify.research.providers import (
    GPTResearcherProvider,
    check_gpt_researcher_readiness,
)
from obify.services.scripts import with_channel_context

_RESEARCH_TIME_WINDOWS = {"daily", "weekly", "monthly"}
_RESEARCH_DEPTHS = {"quick", "standard", "deep"}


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
    request = with_channel_context(parse_story_file(story))
    generated_cutoff = None
    if request.content_mode == "news" and not request.reporting_cutoff:
        generated_cutoff = _utc_reporting_cutoff()
        request = replace(
            request,
            reporting_cutoff=generated_cutoff,
            frontmatter={**request.frontmatter, "reporting_cutoff": generated_cutoff},
        )
    research_text = _combine_research_text(request)
    selected_topic_query = _selected_discovery_topic_query(research_text)
    metadata = _metadata_with_story_source_urls(request.metadata, research_text)
    research_brief = getattr(request, "research_brief", None)
    if isinstance(research_brief, str) and research_brief.strip():
        metadata = {**metadata, "research_brief": research_brief.strip()}
    if request.source_material:
        metadata = {**metadata, "source_material": request.source_material}
    if query:
        metadata = {**metadata, "query_override": True}
    elif selected_topic_query:
        metadata = {**metadata, "discovery_stage": "selected_topic"}
    research_request = ResearchRequest(
        query=query or selected_topic_query or request.topic or request.title or research_text[:240],
        content_path=request.path,
        reporting_cutoff=request.reporting_cutoff,
        content_mode=request.content_mode,
        format_profile=request.format_profile,
        metadata=metadata,
    )
    click.echo(f"Research: {story}")
    click.echo(f"provider: {selected_provider}")
    service = ResearchService(
        GPTResearcherProvider(_research_settings_for_story(settings, story, stage="selected_topic"))
    )
    dossier = asyncio.run(service.research(research_request))
    if generated_cutoff:
        _write_story_frontmatter_value(story, "reporting_cutoff", generated_cutoff)
    click.secho("Research complete", fg="green")
    if generated_cutoff:
        click.echo(f"reporting_cutoff: {generated_cutoff}")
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


def _research_settings_for_story(settings: Settings, story: Path, *, stage: str | None = None):
    try:
        project_config = load_project_config(story.parent)
    except (OSError, ValueError):
        return settings.research
    research = project_config.effective_config.get("research")
    if not isinstance(research, dict):
        return settings.research
    selected = settings.research
    time_window = research.get("time_window")
    if isinstance(time_window, str) and time_window.strip():
        normalized = time_window.strip()
        if normalized not in _RESEARCH_TIME_WINDOWS:
            raise click.ClickException(
                "research.time_window must be one of: daily, monthly, weekly"
            )
        selected = replace(selected, time_window=normalized)
    depth = _research_depth_from_config(research, "research.depth")
    if depth:
        selected = replace(selected, depth=depth)
    if stage == "discovery":
        selected = _with_research_stage_depth(
            selected,
            research.get("discovery"),
            label="research.discovery.depth",
            fallback=selected.discovery.depth,
        )
    elif stage == "selected_topic" and _story_has_selected_discovery_topic(story):
        selected = _with_research_stage_depth(
            selected,
            research.get("selected_topic"),
            label="research.selected_topic.depth",
            fallback=selected.selected_topic.depth,
        )
    return selected


def _research_discovery_max_topics(settings: Settings, story: Path) -> int:
    try:
        project_config = load_project_config(story.parent)
    except (OSError, ValueError):
        return settings.research.discovery.max_topics
    research = project_config.effective_config.get("research")
    if not isinstance(research, dict):
        return settings.research.discovery.max_topics
    discovery = research.get("discovery")
    if not isinstance(discovery, dict) or "max_topics" not in discovery:
        return settings.research.discovery.max_topics
    value = discovery.get("max_topics")
    if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
        return value
    raise click.ClickException("research.discovery.max_topics must be an integer of at least 1")


def _with_research_stage_depth(settings, value, *, label: str, fallback: str | None):
    depth = _research_depth_from_config(value, label)
    if not depth and fallback:
        depth = fallback
    return replace(settings, depth=depth) if depth else settings


def _research_depth_from_config(value, label: str) -> str | None:
    if not isinstance(value, dict):
        return None
    raw = value.get("depth")
    if not isinstance(raw, str) or not raw.strip():
        return None
    depth = raw.strip()
    if depth not in _RESEARCH_DEPTHS:
        raise click.ClickException(f"{label} must be one of: deep, quick, standard")
    return depth


def _story_has_selected_discovery_topic(story: Path) -> bool:
    text = "\n\n".join(_read_optional_text(path) for path in (story, story.parent / "research.md"))
    return "## Selected Topic " in text or "# Discovery Result" in text


def _read_optional_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def _selected_discovery_topic_query(body: str) -> str | None:
    match = re.search(r"(?im)^##\s+Selected Topic\s+\d+\s*:\s*(.+?)\s*$", body)
    if not match:
        return None
    title = match.group(1).strip()
    return title or None


def _combine_research_text(request) -> str:
    parts = []
    research_brief = getattr(request, "research_brief", None)
    if isinstance(research_brief, str) and research_brief.strip():
        parts.append(research_brief.strip())
    if request.source_material:
        parts.append(request.source_material.strip())
    if not parts:
        parts.append(request.body)
    return "\n\n".join(parts)


def _metadata_with_story_source_urls(metadata: dict[str, Any], body: str) -> dict[str, Any]:
    urls = _source_urls_from_text(body)
    if not urls:
        return metadata
    research = metadata.get("research")
    existing = research.get("source_urls") if isinstance(research, dict) else ()
    source_urls = tuple(dict.fromkeys([*_text_items(existing), *urls]))
    return {
        **metadata,
        "research": {
            **(research if isinstance(research, dict) else {}),
            "source_urls": list(source_urls),
        },
    }


def _source_urls_from_text(text: str) -> tuple[str, ...]:
    urls = []
    for match in re.finditer(r"https?://[^\s<>\]\)]+", text):
        url = match.group(0).rstrip(".,;:)]}")
        if url and "example.com" not in url:
            urls.append(url)
    return tuple(dict.fromkeys(urls))


def _text_items(value: object) -> list[str]:
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    return []


def _utc_reporting_cutoff() -> str:
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _write_story_frontmatter_value(path: Path, key: str, value: str) -> None:
    frontmatter, body = _read_story_parts(path)
    frontmatter[key] = value
    rendered_frontmatter = yaml.safe_dump(
        frontmatter,
        sort_keys=False,
        allow_unicode=True,
    ).strip()
    path.write_text(
        f"---\n{rendered_frontmatter}\n---\n\n{body.lstrip()}",
        encoding="utf-8",
    )


def _read_story_parts(path: Path) -> tuple[dict[str, Any], str]:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    for index, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            raw = "\n".join(lines[1:index])
            parsed = yaml.safe_load(raw) or {}
            if not isinstance(parsed, dict):
                raise click.ClickException(f"{path}: frontmatter must be a YAML mapping")
            return dict(parsed), "\n".join(lines[index + 1 :])
    raise click.ClickException(f"{path}: frontmatter starts with --- but has no closing ---")
