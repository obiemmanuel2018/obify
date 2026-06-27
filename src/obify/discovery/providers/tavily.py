from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request as UrlRequest
from urllib.request import urlopen

from obify.discovery.contracts import DiscoveryIdea, DiscoveryResult
from obify.domain import ResearchDossier, ResearchSource
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState


class TavilyDiscoveryError(RuntimeError):
    """Raised when Tavily cannot return discovery results."""


TavilySearchClient = Callable[[dict[str, Any], str], dict[str, Any]]


@dataclass(frozen=True)
class TavilyTopicDiscoveryProvider:
    """Use Tavily for topic/idea discovery before a user chooses an episode."""

    api_key: str | None
    search_depth: str = "advanced"
    search_client: TavilySearchClient | None = None
    name: str = "tavily"

    def discover(
        self,
        *,
        channel_id: str,
        prompt: str,
        max_results: int = 8,
        search_query: str | None = None,
    ) -> DiscoveryResult:
        if not self.api_key:
            raise TavilyDiscoveryError("providers.tavily.api_key is required for Tavily discovery.")
        query = (search_query or prompt).strip()
        if not query:
            raise TavilyDiscoveryError("discovery prompt is required.")
        payload = {
            "query": query,
            "topic": "general",
            "search_depth": self.search_depth,
            "max_results": max_results,
            "include_answer": False,
            "include_raw_content": False,
        }
        response = (self.search_client or tavily_search)(payload, self.api_key)
        ideas = _ideas_from_tavily_response(response, max_results=max_results)
        return DiscoveryResult(
            channel_id=channel_id,
            prompt=prompt,
            ideas=ideas,
            metadata={
                "provider": self.name,
                "search_depth": self.search_depth,
                "search_query": query,
                "result_count": len(ideas),
            },
        )


@dataclass(frozen=True)
class TavilyResearchProvider:
    """Compatibility adapter for source discovery; production research should use GPT Researcher."""

    api_key: str | None
    query: str | None = None
    max_results: int = 8
    search_depth: str = "advanced"
    name: str = "tavily"
    search_client: TavilySearchClient | None = None

    def research(self, context: PipelineContext, state: PipelineState) -> ResearchDossier | None:
        del state
        if not self.api_key:
            raise TavilyDiscoveryError("providers.tavily.api_key is required for Tavily source discovery.")
        query = _query(self.query, context)
        if not query:
            return None
        payload = {
            "query": query,
            "topic": "general",
            "search_depth": self.search_depth,
            "max_results": self.max_results,
            "include_answer": False,
            "include_raw_content": False,
        }
        response = (self.search_client or tavily_search)(payload, self.api_key)
        return tavily_response_to_dossier(response, topic=str(context.settings.get("title") or query), query=query)


def tavily_search(payload: dict[str, Any], api_key: str) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    request = UrlRequest(
        "https://api.tavily.com/search",
        data=data,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=60) as response:
            body = response.read().decode("utf-8")
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise TavilyDiscoveryError(f"Tavily search failed with HTTP {exc.code}: {detail}") from exc
    except URLError as exc:
        raise TavilyDiscoveryError(f"Tavily search failed: {exc.reason}") from exc
    parsed = json.loads(body)
    if not isinstance(parsed, dict):
        raise TavilyDiscoveryError("Tavily search returned a non-object response.")
    return parsed


def tavily_response_to_dossier(response: dict[str, Any], *, topic: str, query: str) -> ResearchDossier:
    """Normalize a Tavily search response into source candidates, not final research."""

    results = tuple(item for item in response.get("results", ()) if isinstance(item, dict))
    sources = tuple(_source(index, item) for index, item in enumerate(results, start=1))
    return ResearchDossier(
        topic=topic,
        summary=None,
        sources=sources,
        claims=(),
        uncertainties=(
            "Tavily discovery provides source candidates and snippets, not final verified claims.",
            "Run deep research synthesis before using this dossier for publish approval.",
        ),
        metadata={
            "source": "tavily",
            "provider": "tavily",
            "status": "needs_synthesis",
            "dossier_role": "source_discovery",
            "query": query,
            "result_count": len(results),
        },
    )


def _ideas_from_tavily_response(response: dict[str, Any], *, max_results: int) -> tuple[DiscoveryIdea, ...]:
    ideas: list[DiscoveryIdea] = []
    for index, item in enumerate((result for result in response.get("results", ()) if isinstance(result, dict)), start=1):
        if len(ideas) >= max_results:
            break
        title = _string_or_none(item.get("title")) or f"Discovered Topic {index}"
        summary = _string_or_none(item.get("content")) or _string_or_none(item.get("url")) or title
        url = _string_or_none(item.get("url"))
        ideas.append(
            DiscoveryIdea(
                idea_id=f"idea-{index:03d}",
                title=_clean_title(title),
                summary=summary,
                angle=_angle_from_summary(summary),
                source_urls=(url,) if url else (),
                metadata={
                    "provider_rank": index,
                    "score": item.get("score"),
                    "publisher": _publisher(item),
                },
            )
        )
    return tuple(ideas)


def _query(explicit_query: str | None, context: PipelineContext) -> str:
    for value in (
        explicit_query,
        context.settings.get("research_query"),
        context.settings.get("source_prompt"),
        context.settings.get("prompt"),
        context.settings.get("title"),
        context.episode_id,
    ):
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _source(index: int, item: dict[str, Any]) -> ResearchSource:
    return ResearchSource(
        source_id=f"src-{index:03d}",
        title=_string_or_none(item.get("title")) or _string_or_none(item.get("url")) or f"Source {index}",
        url=_string_or_none(item.get("url")),
        publisher=_publisher(item),
        published_at=_string_or_none(item.get("published_date") or item.get("published_at")),
        source_type="web",
        notes=_string_or_none(item.get("content")),
    )


def _publisher(item: dict[str, Any]) -> str | None:
    publisher = _string_or_none(item.get("publisher") or item.get("source"))
    if publisher:
        return publisher
    url = _string_or_none(item.get("url"))
    if not url:
        return None
    return url.split("//", 1)[-1].split("/", 1)[0].removeprefix("www.")


def _clean_title(value: str) -> str:
    return " ".join(value.replace("\n", " ").split()).strip()


def _angle_from_summary(value: str) -> str | None:
    words = value.split()
    if len(words) <= 18:
        return value.strip() or None
    return " ".join(words[:18]).strip().rstrip(",.;:") + "..."


def _string_or_none(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None
