from __future__ import annotations

import asyncio
import importlib.metadata
import os
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Iterable

from obify.core.settings import ResearchSettings
from obify.research.models import RawResearchResult, ResearchRequest


@dataclass(frozen=True)
class ResearchReadinessIssue:
    level: str
    message: str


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
        query = _query_for_request(request)
        with _temporary_env(_provider_env(self.settings)):
            researcher = cls(
                query=query,
                report_format=self.settings.report_format,
                report_type=_report_type(self.settings),
                tone=self.settings.tone,
                max_subtopics=self.settings.max_subtopics,
            )
            if self.settings.depth == "quick":
                context = await _call_maybe_async(
                    researcher.quick_search,
                    query=query,
                )
                report = await _call_maybe_async(
                    researcher.write_report,
                    ext_context=context,
                )
            else:
                context = await asyncio.wait_for(
                    _call_maybe_async(researcher.conduct_research),
                    timeout=self.settings.timeout_sec,
                )
                report = await _call_maybe_async(researcher.write_report)

        sources = _sources(researcher)
        images = _images(researcher)
        return RawResearchResult(
            report=str(report or ""),
            context=_context_text(researcher, context),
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
        raise RuntimeError(
            "gpt-researcher package is required for research.provider=gpt_researcher"
        ) from exc
    return GPTResearcher


def _query_for_request(request: ResearchRequest) -> str:
    parts = [request.query.strip()]
    if request.reporting_cutoff:
        parts.append(f"Reporting cutoff: {request.reporting_cutoff}.")
    parts.append(f"Content mode: {request.content_mode}.")
    parts.append(f"Format: {request.format_profile}.")
    return "\n".join(part for part in parts if part)


def _report_type(settings: ResearchSettings) -> str:
    if settings.depth == "deep" and settings.report_type == "research_report":
        return "deep_research"
    return settings.report_type


def _provider_env(settings: ResearchSettings) -> dict[str, str]:
    return {
        "RETRIEVER": settings.retriever,
        "REPORT_FORMAT": settings.report_format,
        "FAST_LLM": settings.fast_llm,
        "SMART_LLM": settings.smart_llm,
        "STRATEGIC_LLM": settings.strategic_llm,
        "EMBEDDING": settings.embedding,
    }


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
    result = func(*args, **kwargs)
    if hasattr(result, "__await__"):
        return await result
    return result


def _sources(researcher: Any) -> list[dict[str, Any]]:
    raw = _safe_call(researcher, "get_research_sources")
    if raw is None:
        urls = _safe_call(researcher, "get_source_urls") or []
        raw = [{"url": url} for url in urls]
    parsed: list[dict[str, Any]] = []
    for index, item in enumerate(_iter_mappings(raw), start=1):
        url = _text(item, "url") or _text(item, "link")
        if not url:
            continue
        title = _text(item, "title") or _text(item, "name") or url
        parsed.append(
            {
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
        )
    return parsed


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
