from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from obify.intelligence.strategy.discovery.contracts import DiscoveryIdea, DiscoveryResult
from obify.integrations.tavily import TavilyError, TavilySearchClient, tavily_search


TavilyDiscoveryError = TavilyError


@dataclass(frozen=True)
class TavilyTopicDiscoveryProvider:
    """Use Tavily to find web-based topic ideas for an existing channel."""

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


def _ideas_from_tavily_response(
    response: dict[str, Any],
    *,
    max_results: int,
) -> tuple[DiscoveryIdea, ...]:
    ideas: list[DiscoveryIdea] = []
    results = (item for item in response.get("results", ()) if isinstance(item, dict))
    for index, item in enumerate(results, start=1):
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
