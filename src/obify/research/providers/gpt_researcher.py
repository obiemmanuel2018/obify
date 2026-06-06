from __future__ import annotations

import asyncio
import importlib.metadata
import inspect
import os
import re
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Iterable
from urllib.parse import urlparse

from obify.core.settings import ResearchSettings
from obify.research.briefs import build_research_brief
from obify.research.models import RawResearchResult, ResearchRequest


@dataclass(frozen=True)
class ResearchReadinessIssue:
    level: str
    message: str


_RECURSIVE_RESEARCH_PRESETS = {
    "quick": {
        "breadth": 1,
        "depth": 1,
        "concurrency": 1,
        "total_words": 900,
        "timeout_sec": 180,
        "max_iterations": 1,
        "max_search_results_per_query": 3,
    },
    "standard": {
        "breadth": 2,
        "depth": 1,
        "concurrency": 2,
        "total_words": 1800,
        "timeout_sec": 900,
        "max_iterations": 2,
        "max_search_results_per_query": 5,
    },
    "deep": {
        "breadth": 4,
        "depth": 2,
        "concurrency": 4,
        "total_words": 2500,
        "timeout_sec": 1800,
        "max_iterations": 4,
        "max_search_results_per_query": 6,
    },
}


class GPTResearcherProvider:
    """GPT Researcher adapter that returns Obify's provider-neutral raw result."""

    def __init__(
        self,
        settings: ResearchSettings | None = None,
        *,
        researcher_cls: Any | None = None,
    ):
        self.settings = settings or ResearchSettings()
        self._researcher_cls = researcher_cls

    async def research(self, request: ResearchRequest) -> RawResearchResult:
        cls = self._researcher_cls or _load_gpt_researcher()
        brief = build_research_brief(request, self.settings)
        recursive_config = _recursive_config(self.settings)
        timeout_sec = _timeout_sec(self.settings)
        constructor_kwargs = _researcher_kwargs(self.settings, request, brief.query)

        with _temporary_env(_provider_env(self.settings)):
            researcher = cls(**_supported_kwargs(cls, constructor_kwargs))
            try:
                context = await asyncio.wait_for(
                    _call_maybe_async(researcher.conduct_research),
                    timeout=timeout_sec,
                )
            except asyncio.TimeoutError as exc:
                raise TimeoutError(
                    f"GPT Researcher {self.settings.depth} research timed out "
                    f"after {timeout_sec:.0f} seconds. Increase "
                    "research.timeout_sec or use a shallower research depth."
                ) from exc
            report = await _call_maybe_async(researcher.write_report)

        report_text = str(report or "")
        context_text = _context_text(researcher, context)
        sources = _sources(researcher, report=report_text, context=context_text)
        images = _images(researcher)
        return RawResearchResult(
            report=report_text,
            context=context_text,
            sources=tuple(sources),
            claims=(),
            quotes=(),
            media_candidates=tuple(_media_candidates(images, sources)),
            costs=_costs(researcher),
            metadata={
                "provider": "gpt_researcher",
                "depth": self.settings.depth,
                "report_type": _report_type(self.settings),
                "report_format": self.settings.report_format,
                "tone": self.settings.tone,
                "retriever": self.settings.retriever,
                "fast_llm": self.settings.fast_llm,
                "smart_llm": self.settings.smart_llm,
                "strategic_llm": self.settings.strategic_llm,
                "embedding": self.settings.embedding,
                "deep_research_breadth": recursive_config["breadth"],
                "deep_research_depth": recursive_config["depth"],
                "deep_research_concurrency": recursive_config["concurrency"],
                "total_words": recursive_config["total_words"],
                "max_iterations": _setting_or_preset(
                    self.settings.max_iterations,
                    recursive_config,
                    "max_iterations",
                ),
                "max_search_results_per_query": _setting_or_preset(
                    self.settings.max_search_results_per_query,
                    recursive_config,
                    "max_search_results_per_query",
                ),
                "source_url_count": len(constructor_kwargs.get("source_urls") or ()),
                "document_url_count": len(constructor_kwargs.get("document_urls") or ()),
                "query_domains": tuple(constructor_kwargs.get("query_domains") or ()),
                "complement_source_urls": constructor_kwargs.get("complement_source_urls"),
                "timeout_sec": timeout_sec,
                "time_window": self.settings.time_window,
                "time_window_start": brief.time_window_start,
                "time_window_end": brief.time_window_end,
                "query_override": bool(request.metadata.get("query_override")),
            },
        )


def check_gpt_researcher_readiness(
    settings: ResearchSettings | None = None,
) -> tuple[ResearchReadinessIssue, ...]:
    selected = settings or ResearchSettings()
    issues: list[ResearchReadinessIssue] = []
    try:
        importlib.metadata.version("gpt-researcher")
    except importlib.metadata.PackageNotFoundError:
        issues.append(
            ResearchReadinessIssue(
                "error",
                "gpt-researcher package is required for research.provider=gpt_researcher",
            )
        )
    else:
        try:
            _load_gpt_researcher()
        except RuntimeError as exc:
            issues.append(ResearchReadinessIssue("error", str(exc)))
    required_envs: list[tuple[str, str]] = [
        (selected.tavily_api_key_env, "Tavily"),
    ]
    if _uses_provider(selected.embedding, "openai") or any(
        _uses_provider(ref, "openai")
        for ref in (selected.fast_llm, selected.smart_llm, selected.strategic_llm)
    ):
        required_envs.append((selected.openai_api_key_env, "OpenAI"))
    if any(
        _uses_provider(ref, "anthropic")
        for ref in (selected.fast_llm, selected.smart_llm, selected.strategic_llm)
    ):
        required_envs.append((selected.anthropic_api_key_env, "Anthropic"))

    for env_name, label in dict(required_envs).items():
        if not os.environ.get(env_name):
            issues.append(
                ResearchReadinessIssue(
                    "error",
                    f"{env_name} is required for GPT Researcher {label} access",
                )
            )
    return tuple(issues)


def _load_gpt_researcher() -> Any:
    try:
        from gpt_researcher import GPTResearcher  # type: ignore
    except ImportError as exc:
        if exc.name and exc.name != "gpt_researcher":
            raise RuntimeError(
                "gpt-researcher could not import one of its dependencies "
                f"({exc.name}). Install the research extra with compatible pins: "
                "pip install -e .[research]"
            ) from exc
        raise RuntimeError(
            "gpt-researcher package is required for research.provider=gpt_researcher"
        ) from exc
    return GPTResearcher


def _report_type(settings: ResearchSettings) -> str:
    if settings.depth == "quick" and settings.report_type in {
        "research_report",
        "deep_research",
        "deep",
    }:
        return "research_report"
    if settings.depth in {"standard", "deep"} and settings.report_type in {
        "research_report",
        "deep_research",
    }:
        return "deep"
    return settings.report_type


def _recursive_config(settings: ResearchSettings) -> dict[str, int]:
    return _RECURSIVE_RESEARCH_PRESETS.get(settings.depth, _RECURSIVE_RESEARCH_PRESETS["standard"])


def _timeout_sec(settings: ResearchSettings) -> float:
    if settings.timeout_sec is not None:
        return settings.timeout_sec
    return float(_recursive_config(settings)["timeout_sec"])


def _provider_env(settings: ResearchSettings) -> dict[str, str]:
    recursive_config = _recursive_config(settings)
    values = {
        "RETRIEVER": settings.retriever,
        "REPORT_FORMAT": settings.report_format,
        "FAST_LLM": settings.fast_llm,
        "SMART_LLM": settings.smart_llm,
        "STRATEGIC_LLM": settings.strategic_llm,
        "EMBEDDING": settings.embedding,
        "TOTAL_WORDS": str(recursive_config["total_words"]),
        "MAX_ITERATIONS": str(
            _setting_or_preset(settings.max_iterations, recursive_config, "max_iterations")
        ),
        "MAX_SEARCH_RESULTS_PER_QUERY": str(
            _setting_or_preset(
                settings.max_search_results_per_query,
                recursive_config,
                "max_search_results_per_query",
            )
        ),
    }
    if settings.depth in {"standard", "deep"}:
        values.update(
            {
                "DEEP_RESEARCH_BREADTH": str(recursive_config["breadth"]),
                "DEEP_RESEARCH_DEPTH": str(recursive_config["depth"]),
                "DEEP_RESEARCH_CONCURRENCY": str(recursive_config["concurrency"]),
            }
        )
    optional_values: dict[str, Any] = {
        "CURATE_SOURCES": settings.curate_sources,
        "SCRAPER": settings.scraper,
        "LANGUAGE": settings.language,
        "FAST_TOKEN_LIMIT": settings.fast_token_limit,
        "SMART_TOKEN_LIMIT": settings.smart_token_limit,
        "STRATEGIC_TOKEN_LIMIT": settings.strategic_token_limit,
        "BROWSE_CHUNK_MAX_LENGTH": settings.browse_chunk_max_length,
        "SUMMARY_TOKEN_LIMIT": settings.summary_token_limit,
        "SIMILARITY_THRESHOLD": settings.similarity_threshold,
        "USER_AGENT": settings.user_agent,
    }
    values.update(
        {key: _env_text(value) for key, value in optional_values.items() if value is not None}
    )
    return values


def _setting_or_preset(value: int | None, preset: dict[str, int], key: str) -> int:
    return value if value is not None else preset[key]


def _env_text(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _researcher_kwargs(
    settings: ResearchSettings,
    request: ResearchRequest,
    query: str,
) -> dict[str, Any]:
    source_urls = _metadata_string_tuple(
        request,
        "source_urls",
        default=settings.source_urls,
    )
    document_urls = _metadata_string_tuple(
        request,
        "document_urls",
        default=settings.document_urls,
    )
    query_domains = _metadata_string_tuple(
        request,
        "query_domains",
        default=settings.query_domains,
    )
    metadata_research = request.metadata.get("research")
    headers = metadata_research.get("headers") if isinstance(metadata_research, dict) else None
    agent = metadata_research.get("agent") if isinstance(metadata_research, dict) else None
    role = metadata_research.get("role") if isinstance(metadata_research, dict) else None
    config_path = metadata_research.get("config_path") if isinstance(metadata_research, dict) else None
    kwargs: dict[str, Any] = {
        "query": query,
        "report_format": settings.report_format,
        "report_type": _report_type(settings),
        "report_source": "hybrid" if document_urls else "web",
        "tone": _tone(settings.tone),
        "max_subtopics": settings.max_subtopics,
    }
    if source_urls:
        kwargs["source_urls"] = list(source_urls)
        kwargs["complement_source_urls"] = settings.complement_source_urls
    if document_urls:
        kwargs["document_urls"] = list(document_urls)
    if query_domains:
        kwargs["query_domains"] = list(query_domains)
    if isinstance(headers, dict):
        kwargs["headers"] = headers
    if isinstance(agent, str) and agent.strip():
        kwargs["agent"] = agent.strip()
    if isinstance(role, str) and role.strip():
        kwargs["role"] = role.strip()
    if isinstance(config_path, str) and config_path.strip():
        kwargs["config_path"] = config_path.strip()
    return kwargs


def _metadata_string_tuple(
    request: ResearchRequest,
    key: str,
    *,
    default: tuple[str, ...],
) -> tuple[str, ...]:
    research = request.metadata.get("research")
    value = (
        research.get(key)
        if isinstance(research, dict) and key in research
        else request.metadata.get(key)
    )
    return _string_tuple(value, default=default)


def _string_tuple(value: Any, *, default: tuple[str, ...]) -> tuple[str, ...]:
    if value is None:
        return default
    if isinstance(value, str):
        items = [value]
    elif isinstance(value, (list, tuple)):
        items = value
    else:
        return default
    parsed = tuple(str(item).strip() for item in items if str(item).strip())
    return parsed or default


def _tone(value: str) -> Any:
    try:
        from gpt_researcher.utils.enum import Tone  # type: ignore
    except ImportError:
        return value
    normalized = value.strip().lower().replace("-", "_").replace(" ", "_")
    for tone in Tone:
        if tone.name.lower() == normalized or tone.value.lower().startswith(normalized):
            return tone
    return Tone.Objective


def _uses_provider(ref: str, provider: str) -> bool:
    normalized = ref.strip().lower()
    return normalized.startswith(f"{provider}:") or normalized.startswith(f"{provider}/")


@contextmanager
def _temporary_env(values: dict[str, str]):
    previous = {key: os.environ.get(key) for key in values}
    try:
        for key, value in values.items():
            os.environ[key] = value
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


async def _call_maybe_async(func, *args, **kwargs):
    kwargs = _supported_kwargs(func, kwargs)
    result = func(*args, **kwargs)
    if hasattr(result, "__await__"):
        return await result
    return result


def _supported_kwargs(func: Any, kwargs: dict[str, Any]) -> dict[str, Any]:
    if not kwargs:
        return kwargs
    try:
        signature = inspect.signature(func)
    except (TypeError, ValueError):
        return kwargs
    if any(parameter.kind == inspect.Parameter.VAR_KEYWORD for parameter in signature.parameters.values()):
        return kwargs
    return {key: value for key, value in kwargs.items() if key in signature.parameters}


def _sources(
    researcher: Any,
    *,
    report: str | None = None,
    context: str | None = None,
) -> list[dict[str, Any]]:
    raw_items = _source_items_from_researcher(researcher)
    parsed = [_source_from_mapping(index, item) for index, item in enumerate(raw_items, start=1)]
    parsed = [source for source in parsed if source]
    recovered = _sources_from_text(report, context, start_index=len(parsed) + 1)
    return _merge_sources(parsed, recovered)


def _source_items_from_researcher(researcher: Any) -> list[dict[str, Any]]:
    sources = list(_iter_mappings(_safe_call(researcher, "get_research_sources") or []))
    if sources:
        return sources

    urls = _safe_call(researcher, "get_source_urls") or []
    sources = [{"url": url} for url in urls if isinstance(url, str) and url.strip()]
    if sources:
        return sources

    return _source_items_from_attributes(researcher)


def _source_from_mapping(index: int, item: dict[str, Any]) -> dict[str, Any] | None:
    url = _text(item, "url") or _text(item, "link")
    if not url:
        return None
    title = _text(item, "title") or _text(item, "name") or url
    return {
        "id": _safe_id(_text(item, "id") or f"source_{index:02d}"),
        "url": url,
        "title": title,
        "publisher": _text(item, "publisher") or _text(item, "source"),
        "published_at": _text(item, "published_at") or _text(item, "date"),
        "retrieved_at": _text(item, "retrieved_at"),
        "source_type": _source_type(item),
        "content_excerpt": _text(item, "content") or _text(item, "raw_content"),
        "metadata": {
            key: value
            for key, value in item.items()
            if key
            not in {
                "id",
                "url",
                "link",
                "title",
                "name",
                "publisher",
                "source",
                "published_at",
                "date",
                "retrieved_at",
                "content",
                "raw_content",
            }
        },
    }


def _source_items_from_attributes(researcher: Any) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for name in (
        "research_sources",
        "sources",
        "source_urls",
        "visited_urls",
        "visited_source_urls",
        "scraped_sources",
    ):
        value = getattr(researcher, name, None)
        if not value:
            continue
        if isinstance(value, set):
            value = list(value)
        if isinstance(value, str):
            items.append({"url": value})
        elif isinstance(value, (list, tuple)):
            for entry in value:
                if isinstance(entry, str):
                    items.append({"url": entry})
                elif isinstance(entry, dict):
                    items.append(entry)
    return items


def _sources_from_text(
    *values: str | None,
    start_index: int,
) -> list[dict[str, Any]]:
    sources: list[dict[str, Any]] = []
    seen: set[str] = set()
    for value in values:
        if not value:
            continue
        for title, url in _markdown_links(value):
            clean = _clean_url(url)
            if not clean or clean in seen:
                continue
            seen.add(clean)
            sources.append(_source_from_url(clean, start_index + len(sources), title=title))
        for url in _bare_urls(value):
            clean = _clean_url(url)
            if not clean or clean in seen:
                continue
            seen.add(clean)
            sources.append(_source_from_url(clean, start_index + len(sources)))
    return sources


def _markdown_links(value: str) -> list[tuple[str, str]]:
    return [
        (title.strip(), url.strip())
        for title, url in re.findall(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", value)
    ]


def _bare_urls(value: str) -> list[str]:
    return re.findall(r"(?<!\()https?://[^\s<>\]\)]+", value)


def _clean_url(value: str) -> str | None:
    url = value.strip().rstrip(".,;:)]}")
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return url


def _source_from_url(url: str, index: int, *, title: str | None = None) -> dict[str, Any]:
    parsed = urlparse(url)
    fallback_title = parsed.netloc.removeprefix("www.")
    return {
        "id": f"source_{index:02d}",
        "url": url,
        "title": title or fallback_title,
        "publisher": fallback_title,
        "source_type": "unknown",
        "metadata": {"recovered_from": "report_text"},
    }


def _merge_sources(
    primary: list[dict[str, Any]],
    recovered: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    for source in [*primary, *recovered]:
        url = source.get("url")
        if not isinstance(url, str) or not url.strip():
            continue
        normalized = url.strip()
        if normalized in seen:
            continue
        seen.add(normalized)
        item = dict(source)
        item["id"] = f"source_{len(merged) + 1:02d}"
        merged.append(item)
    return merged


def _images(researcher: Any) -> list[dict[str, Any]]:
    return list(_iter_mappings(_safe_call(researcher, "get_research_images") or []))


def _media_candidates(
    images: Iterable[dict[str, Any]],
    sources: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    source_by_url = {item["url"]: item["id"] for item in sources if item.get("url")}
    candidates: list[dict[str, Any]] = []
    for index, item in enumerate(images, start=1):
        url = _text(item, "url") or _text(item, "src") or _text(item, "image_url")
        if not url:
            continue
        source_url = _text(item, "source_url") or _text(item, "source")
        candidates.append(
            {
                "id": _safe_id(_text(item, "id") or f"media_{index:02d}"),
                "kind": "image",
                "url": url,
                "source_id": source_by_url.get(source_url) if source_url else None,
                "caption": _text(item, "caption") or _text(item, "alt"),
                "rights_status": "unknown",
                "usage": "review_required",
                "metadata": {
                    key: value
                    for key, value in item.items()
                    if key not in {"id", "url", "src", "image_url", "source_url", "source", "caption", "alt"}
                },
            }
        )
    return candidates


def _costs(researcher: Any) -> dict[str, Any]:
    value = _safe_call(researcher, "get_costs")
    if isinstance(value, dict):
        return dict(value)
    if isinstance(value, (int, float)):
        return {"estimated_total_usd": float(value)}
    return {}


def _context_text(researcher: Any, fallback: Any) -> str | None:
    value = _safe_call(researcher, "get_research_context")
    if value is None:
        value = fallback
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return "\n\n".join(str(item) for item in value)
    return str(value) if value is not None else None


def _safe_call(target: Any, name: str) -> Any:
    func = getattr(target, name, None)
    if not callable(func):
        return None
    try:
        return func()
    except Exception:
        return None


def _iter_mappings(value: Any):
    if isinstance(value, dict):
        yield value
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            if isinstance(item, dict):
                yield item


def _text(item: dict[str, Any], key: str) -> str | None:
    value = item.get(key)
    return value.strip() if isinstance(value, str) and value.strip() else None


def _source_type(item: dict[str, Any]) -> str:
    value = (_text(item, "source_type") or "").lower()
    if value in {"primary", "secondary", "commentary", "unknown"}:
        return value
    return "unknown"


def _safe_id(value: str) -> str:
    normalized = "".join(ch if ch.isalnum() or ch in {"_", "-"} else "_" for ch in value)
    return normalized.strip("_") or "item"
