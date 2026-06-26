from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request as UrlRequest
from urllib.request import urlopen

from obify.domain import ResearchDossier, ResearchSource
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState


class TavilyResearchError(RuntimeError):
    """Raised when Tavily research discovery cannot produce a dossier."""


TavilySearchClient = Callable[[dict[str, Any], str], dict[str, Any]]


@dataclass(frozen=True)
class TavilyResearchProvider:
    """V2 Tavily adapter for source discovery before research synthesis."""

    api_key: str | None
    query: str | None = None
    max_results: int = 8
    search_depth: str = "advanced"
    name: str = "tavily"
    search_client: TavilySearchClient | None = None

    def research(self, context: PipelineContext, state: PipelineState) -> ResearchDossier | None:
        del state
        if not self.api_key:
            raise TavilyResearchError("providers.tavily.api_key is required for Tavily research discovery.")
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


def tavily_response_to_dossier(response: dict[str, Any], *, topic: str, query: str) -> ResearchDossier:
    """Normalize a Tavily search response into a source-candidate dossier."""

    results = tuple(item for item in response.get("results", ()) if isinstance(item, dict))
    sources = tuple(_source(index, item) for index, item in enumerate(results, start=1))
    return ResearchDossier(
        topic=topic,
        summary=None,
        sources=sources,
        claims=(),
        uncertainties=(
            "Tavily discovery provides source candidates and snippets, not final verified claims.",
            "Run research synthesis before using this dossier for publish approval.",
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
        raise TavilyResearchError(f"Tavily search failed with HTTP {exc.code}: {detail}") from exc
    except URLError as exc:
        raise TavilyResearchError(f"Tavily search failed: {exc.reason}") from exc
    parsed = json.loads(body)
    if not isinstance(parsed, dict):
        raise TavilyResearchError("Tavily search returned a non-object response.")
    return parsed


def _query(explicit_query: str | None, context: PipelineContext) -> str:
    for value in (
        explicit_query,
        context.settings.get("research_query"),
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


def _string_or_none(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None
