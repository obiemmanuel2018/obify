from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request as UrlRequest
from urllib.request import urlopen

from obify.core.settings import ResearchSettings
from obify.research.modes import research_objective
from obify.research.models import RawResearchResult, ResearchRequest
from obify.research.time_window import format_datetime, resolve_time_window


@dataclass(frozen=True)
class TavilyReadinessIssue:
    level: str
    message: str


TavilySearchClient = Callable[[dict[str, Any], str], dict[str, Any]]
TavilyProgressCallback = Callable[[str, dict[str, Any]], None]

_TAVILY_SEARCH_URL = "https://api.tavily.com/search"
_TAVILY_MAX_QUERY_LENGTH = 400
_DEFAULT_MAX_RESULTS_PER_QUERY = 8
_DEFAULT_MAX_SEARCH_QUERIES = 3


class TavilyTopicDiscoveryProvider:
    """Direct Tavily adapter for current-events topic shortlist discovery."""

    def __init__(
        self,
        settings: ResearchSettings | None = None,
        *,
        search_client: TavilySearchClient | None = None,
        progress_callback: TavilyProgressCallback | None = None,
    ):
        self.settings = settings or ResearchSettings()
        self._search_client = search_client or _tavily_search
        self._progress_callback = progress_callback

    async def research(self, request: ResearchRequest) -> RawResearchResult:
        api_key = os.environ.get(self.settings.tavily_api_key_env)
        if not api_key:
            raise RuntimeError(f"{self.settings.tavily_api_key_env} is required for Tavily topic discovery")

        max_topics = int(request.metadata.get("max_topics") or self.settings.discovery.max_topics)
        max_queries = self.settings.max_iterations or _DEFAULT_MAX_SEARCH_QUERIES
        search_queries = _search_queries(request, max_queries=max_queries)
        self._emit("planning", {"query_count": len(search_queries), "max_topics": max_topics})
        search_results = await asyncio.gather(
            *[
                self._search(
                    request,
                    api_key=api_key,
                    index=index,
                    total=len(search_queries),
                    query=query,
                )
                for index, query in enumerate(search_queries, start=1)
            ]
        )
        self._emit("ranking", {"response_count": len(search_results)})
        candidates = _ranked_candidates(search_results)
        topics = candidates[:max_topics]
        sources = [_source(index, item) for index, item in enumerate(topics, start=1)]
        media = _media_candidates(search_results, sources)
        report = _render_topic_report(
            request,
            topics=topics,
            max_topics=max_topics,
            source_ids=[source["id"] for source in sources],
        )
        context = _render_context(candidates)
        self._emit("complete", {"candidate_count": len(candidates), "topic_count": len(topics)})
        return RawResearchResult(
            report=report,
            context=context,
            sources=tuple(sources),
            media_candidates=tuple(media),
            costs={},
            metadata={
                "provider": "tavily",
                "mode": "topic_discovery",
                "query_count": len(search_queries),
                "candidate_count": len(candidates),
                "max_topics": max_topics,
                "time_window": self.settings.time_window,
            },
        )

    async def _search(
        self,
        request: ResearchRequest,
        *,
        api_key: str,
        index: int,
        total: int,
        query: str,
    ) -> dict[str, Any]:
        payload = _search_payload(request, self.settings, query)
        self._emit("search_start", {"index": index, "total": total, "query": query})
        response = await asyncio.to_thread(self._search_client, payload, api_key)
        result_count = len(response.get("results") or ()) if isinstance(response, dict) else 0
        self._emit(
            "search_done",
            {"index": index, "total": total, "query": query, "result_count": result_count},
        )
        return response

    def _emit(self, event: str, data: dict[str, Any]) -> None:
        if self._progress_callback:
            self._progress_callback(event, data)


def check_tavily_topic_discovery_readiness(
    settings: ResearchSettings | None = None,
) -> tuple[TavilyReadinessIssue, ...]:
    selected = settings or ResearchSettings()
    if os.environ.get(selected.tavily_api_key_env):
        return ()
    return (
        TavilyReadinessIssue(
            "error",
            f"{selected.tavily_api_key_env} is required for Tavily topic discovery",
        ),
    )


def _search_queries(request: ResearchRequest, *, max_queries: int) -> list[str]:
    objective = research_objective(request)
    focus = request.metadata.get("query_focus")
    base = focus.strip() if isinstance(focus, str) and focus.strip() else objective
    lanes = _metadata_string_list(request.metadata.get("discovery"), "coverage_lanes")
    if not lanes:
        lanes = _metadata_string_list(request.metadata.get("channel"), "beat")
    queries = [_fit_tavily_query(base, "latest news")]
    queries.extend(_fit_tavily_query(base, "latest development", lane=lane) for lane in lanes)
    return _dedupe_text(queries)[:max_queries]


def _fit_tavily_query(base: str, suffix: str, *, lane: str | None = None) -> str:
    parts = [base.strip()]
    if lane and lane.strip():
        parts.append(lane.strip())
    parts.append(suffix)
    query = " ".join(part for part in parts if part)
    if len(query) <= _TAVILY_MAX_QUERY_LENGTH:
        return query

    reserved_parts = [suffix]
    if lane and lane.strip():
        reserved_parts.insert(0, lane.strip())
    reserved = " ".join(reserved_parts)
    separator = " " if reserved else ""
    available = _TAVILY_MAX_QUERY_LENGTH - len(reserved) - len(separator)
    if available <= 0:
        return reserved[:_TAVILY_MAX_QUERY_LENGTH].strip()
    return f"{base.strip()[:available].rstrip()}{separator}{reserved}".strip()


def _search_payload(
    request: ResearchRequest,
    settings: ResearchSettings,
    query: str,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "query": query,
        "topic": "news",
        "search_depth": "advanced",
        "max_results": settings.max_search_results_per_query or _DEFAULT_MAX_RESULTS_PER_QUERY,
        "include_answer": False,
        "include_images": True,
        "include_image_descriptions": True,
        "include_raw_content": "markdown",
        "include_domains": list(settings.query_domains),
    }
    window = resolve_time_window(request, settings)
    if window:
        payload["start_date"] = format_datetime(window[0])[:10]
        payload["end_date"] = format_datetime(window[1])[:10]
    elif settings.time_window:
        payload["time_range"] = {"daily": "day", "weekly": "week", "monthly": "month"}[settings.time_window]
    return {
        key: value
        for key, value in payload.items()
        if value is not None and value != "" and value != () and value != []
    }


def _tavily_search(payload: dict[str, Any], api_key: str) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    request = UrlRequest(
        _TAVILY_SEARCH_URL,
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
        raise RuntimeError(f"Tavily search failed with HTTP {exc.code}: {detail}") from exc
    except URLError as exc:
        raise RuntimeError(f"Tavily search failed: {exc.reason}") from exc
    parsed = json.loads(body)
    if not isinstance(parsed, dict):
        raise RuntimeError("Tavily search returned a non-object response")
    return parsed


def _ranked_candidates(responses: list[dict[str, Any]]) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for response in responses:
        for item in response.get("results") or ():
            if not isinstance(item, dict):
                continue
            url = _clean_url(item.get("url"))
            title = _clean_text(item.get("title"))
            if not url or not title or url in seen_urls or _is_placeholder_url(url):
                continue
            seen_urls.add(url)
            candidates.append(
                {
                    "url": url,
                    "title": title,
                    "content": _clean_text(item.get("content")) or _clean_text(item.get("raw_content")),
                    "raw_content": _clean_text(item.get("raw_content")),
                    "score": _float(item.get("score")),
                    "published_at": _clean_text(item.get("published_date")) or _clean_text(item.get("published_at")),
                }
            )
    return sorted(candidates, key=lambda item: item.get("score") or 0.0, reverse=True)


def _render_topic_report(
    request: ResearchRequest,
    *,
    topics: list[dict[str, Any]],
    max_topics: int,
    source_ids: list[str],
) -> str:
    if not topics:
        return (
            "No supported topic candidates were found from Tavily results. "
            "Try a broader query, a longer time window, or fewer domain restrictions."
        )
    lines = [
        f"Topic shortlist for: {research_objective(request)}",
        "",
        f"Requested topics: {max_topics}",
        "",
    ]
    for index, item in enumerate(topics, start=1):
        source_id = source_ids[index - 1]
        title = item["title"]
        source_url = item["url"]
        evidence = item.get("content") or "Tavily returned this source as a relevant current result."
        published = item.get("published_at") or "Publication date not returned by Tavily."
        lines.extend(
            [
                f"## Topic {index}: {title}",
                "",
                f"Why it matters: {evidence}",
                "",
                f"Freshness: {published}",
                "",
                f"Evidence: Source [{source_id}] reports this development: {source_url}",
                "",
                "Visual potential: Use source imagery, charts, maps, company/product visuals, or timeline graphics after editorial review.",
                "",
                "Uncertainty: Verify details with primary or additional reporting before scripting.",
                "",
                f"Sources: [{source_id}] {source_url}",
                "",
            ]
        )
    return "\n".join(lines).strip()


def _render_context(candidates: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for index, item in enumerate(candidates, start=1):
        lines.extend(
            [
                f"{index}. {item['title']}",
                item["url"],
                item.get("content") or "",
                "",
            ]
        )
    return "\n".join(lines).strip()


def _source(index: int, item: dict[str, Any]) -> dict[str, Any]:
    parsed = urlparse(item["url"])
    metadata = {
        "score": item.get("score"),
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
    }
    return {
        "id": f"source_{index:02d}",
        "url": item["url"],
        "title": item["title"],
        "publisher": parsed.netloc.removeprefix("www."),
        "published_at": item.get("published_at"),
        "source_type": "unknown",
        "content_excerpt": item.get("content"),
        "metadata": metadata,
    }


def _media_candidates(
    responses: list[dict[str, Any]],
    sources: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    source_ids = {source["url"]: source["id"] for source in sources}
    candidates: list[dict[str, Any]] = []
    seen: set[str] = set()
    for response in responses:
        for image in response.get("images") or ():
            item = image if isinstance(image, dict) else {"url": image}
            url = _clean_url(item.get("url"))
            if not url or url in seen:
                continue
            seen.add(url)
            source_url = _clean_url(item.get("source_url"))
            candidates.append(
                {
                    "id": f"media_{len(candidates) + 1:02d}",
                    "kind": "image",
                    "url": url,
                    "source_id": source_ids.get(source_url) if source_url else None,
                    "caption": _clean_text(item.get("description")),
                    "rights_status": "unknown",
                    "usage": "review_required",
                    "metadata": {"provider": "tavily"},
                }
            )
    return candidates


def _metadata_string_list(value: Any, key: str) -> list[str]:
    if not isinstance(value, dict):
        return []
    raw = value.get(key)
    if isinstance(raw, str):
        return [raw.strip()] if raw.strip() else []
    if isinstance(raw, list):
        return [str(item).strip() for item in raw if str(item).strip()]
    return []


def _dedupe_text(values: list[str]) -> list[str]:
    seen: set[str] = set()
    deduped: list[str] = []
    for value in values:
        normalized = " ".join(value.split()).lower()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        deduped.append(value)
    return deduped


def _clean_url(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    url = value.strip()
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return url


def _is_placeholder_url(url: str) -> bool:
    return urlparse(url).netloc.lower().removeprefix("www.") in {"example.com", "example.org", "example.net"}


def _clean_text(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return " ".join(value.strip().split())


def _float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
