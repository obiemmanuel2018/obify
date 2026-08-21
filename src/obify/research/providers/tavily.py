from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from obify.domain import ResearchDossier, ResearchSource
from obify.integrations.tavily import TavilyError, TavilySearchClient, tavily_search
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.research.requirements import selected_opportunity_research_requirements


TavilyResearchError = TavilyError


@dataclass(frozen=True)
class TavilyResearchProvider:
    """Find non-YouTube source candidates before production research synthesis."""

    api_key: str | None
    query: str | None = None
    max_results: int = 8
    search_depth: str = "advanced"
    name: str = "tavily"
    search_client: TavilySearchClient | None = None

    def research(self, context: PipelineContext, state: PipelineState) -> ResearchDossier | None:
        if not self.api_key:
            raise TavilyResearchError(
                "providers.tavily.api_key is required for Tavily source discovery."
            )
        query = _query(self.query, context, state)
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
        return tavily_response_to_dossier(
            response,
            topic=str(context.settings.get("title") or query),
            query=query,
        )


def tavily_response_to_dossier(
    response: dict[str, Any],
    *,
    topic: str,
    query: str,
) -> ResearchDossier:
    """Normalize Tavily results into source candidates, not verified final research."""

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


def _query(
    explicit_query: str | None,
    context: PipelineContext,
    state: PipelineState,
) -> str:
    base = ""
    for value in (
        explicit_query,
        context.settings.get("research_query"),
        context.settings.get("source_prompt"),
        context.settings.get("prompt"),
        context.settings.get("title"),
        context.episode_id,
    ):
        if isinstance(value, str) and value.strip():
            base = value.strip()
            break
    requirements = selected_opportunity_research_requirements(state.production_brief)
    if not requirements:
        return base
    return "\n".join(
        (
            base,
            "Find independent non-YouTube sources for each selected evidence requirement:",
            *(
                f"- [req-{index:03d}] {requirement}"
                for index, requirement in enumerate(requirements, start=1)
            ),
        )
    ).strip()


def _source(index: int, item: dict[str, Any]) -> ResearchSource:
    return ResearchSource(
        source_id=f"src-{index:03d}",
        title=(
            _string_or_none(item.get("title"))
            or _string_or_none(item.get("url"))
            or f"Source {index}"
        ),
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
