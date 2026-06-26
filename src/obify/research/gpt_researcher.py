from __future__ import annotations

import asyncio
import inspect
import os
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Callable, Iterator

from obify.domain import ResearchDossier, ResearchSource
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState


class GPTResearcherError(RuntimeError):
    """Raised when GPT Researcher cannot produce a deep research artifact."""


ResearcherFactory = Callable[..., Any]


@dataclass(frozen=True)
class GPTResearcherProvider:
    """V2 adapter for GPT Researcher deep research artifacts."""

    query: str | None = None
    report_type: str = "research_report"
    tone: str | None = None
    source_urls: tuple[str, ...] = ()
    timeout_sec: int | None = None
    name: str = "gpt_researcher"
    researcher_factory: ResearcherFactory | None = None
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    tavily_api_key: str | None = None

    def research(self, context: PipelineContext, state: PipelineState) -> ResearchDossier | None:
        query = _query(self.query, context)
        if not query:
            return None
        source_urls = self.source_urls or _source_urls_from_state(state)
        researcher_factory = self.researcher_factory or _load_gpt_researcher()
        env = {
            "OPENAI_API_KEY": self.openai_api_key,
            "ANTHROPIC_API_KEY": self.anthropic_api_key,
            "TAVILY_API_KEY": self.tavily_api_key,
        }
        with _temporary_env(env):
            artifact = asyncio.run(
                _run_researcher(
                    researcher_factory,
                    query=query,
                    report_type=self.report_type,
                    tone=self.tone,
                    source_urls=source_urls,
                    timeout_sec=self.timeout_sec,
                )
            )
        context.ensure_layout()
        artifact_path = context.manifests.write_json(
            context.project.cache_path("research", "gpt-researcher-output.json"),
            {
                "provider": "gpt_researcher",
                "query": query,
                "report_type": self.report_type,
                "artifact": artifact,
            },
        )
        return gpt_researcher_output_to_dossier(
            artifact,
            topic=str(context.settings.get("title") or query),
            query=query,
            artifact_path=context.project.relative_path(artifact_path),
        )


def gpt_researcher_output_to_dossier(
    artifact: dict[str, Any],
    *,
    topic: str,
    query: str,
    artifact_path: str | None = None,
) -> ResearchDossier:
    """Normalize GPT Researcher output into a deep-research intermediate dossier."""

    sources = tuple(_source(index, item) for index, item in enumerate(_source_items(artifact), start=1))
    report = _string_or_none(artifact.get("report"))
    context = _string_or_none(artifact.get("context"))
    summary = report or context
    metadata = {
        "source": "gpt_researcher",
        "provider": "gpt_researcher",
        "status": "needs_normalization",
        "dossier_role": "deep_research",
        "query": query,
        "source_count": len(sources),
    }
    if artifact_path:
        metadata["artifact_path"] = artifact_path
    if "costs" in artifact:
        metadata["costs"] = artifact["costs"]
    image_count = (
        len(artifact.get("images", ())) if isinstance(artifact.get("images"), (list, tuple)) else 0
    )
    if image_count:
        metadata["image_count"] = image_count
    return ResearchDossier(
        topic=topic,
        summary=summary,
        sources=sources,
        claims=(),
        uncertainties=(
            "GPT Researcher output requires ResearchDossier normalization before publish approval.",
            "Do not feed this intermediate report directly to creative agents as verified claims.",
        ),
        metadata=metadata,
    )


async def _run_researcher(
    researcher_factory: ResearcherFactory,
    *,
    query: str,
    report_type: str,
    tone: str | None,
    source_urls: tuple[str, ...],
    timeout_sec: int | None,
) -> dict[str, Any]:
    researcher = _instantiate_researcher(
        researcher_factory,
        query=query,
        report_type=report_type,
        tone=tone,
        source_urls=source_urls,
    )
    coroutine = _collect_research_artifact(researcher)
    if timeout_sec is not None:
        return await asyncio.wait_for(coroutine, timeout=timeout_sec)
    return await coroutine


async def _collect_research_artifact(researcher: Any) -> dict[str, Any]:
    await _call_maybe_async(getattr(researcher, "conduct_research"))
    report = await _call_maybe_async(getattr(researcher, "write_report"))
    context = await _optional_call(researcher, "get_research_context")
    sources = await _optional_call(researcher, "get_research_sources")
    images = await _optional_call(researcher, "get_research_images")
    costs = await _optional_call(researcher, "get_costs")
    return {
        "report": report,
        "context": context,
        "sources": sources or (),
        "images": images or (),
        "costs": costs,
    }


def _instantiate_researcher(
    researcher_factory: ResearcherFactory,
    *,
    query: str,
    report_type: str,
    tone: str | None,
    source_urls: tuple[str, ...],
) -> Any:
    kwargs: dict[str, Any] = {
        "query": query,
        "report_type": report_type,
    }
    if tone:
        kwargs["tone"] = tone
    if source_urls:
        kwargs["source_urls"] = list(source_urls)
    return researcher_factory(**_supported_kwargs(researcher_factory, kwargs))


def _supported_kwargs(callable_obj: Callable[..., Any], kwargs: dict[str, Any]) -> dict[str, Any]:
    try:
        signature = inspect.signature(callable_obj)
    except (TypeError, ValueError):
        return kwargs
    if any(parameter.kind == inspect.Parameter.VAR_KEYWORD for parameter in signature.parameters.values()):
        return kwargs
    supported = set(signature.parameters)
    return {key: value for key, value in kwargs.items() if key in supported}


async def _optional_call(obj: Any, method_name: str) -> Any:
    method = getattr(obj, method_name, None)
    if method is None:
        return None
    return await _call_maybe_async(method)


async def _call_maybe_async(callable_obj: Callable[..., Any]) -> Any:
    result = callable_obj()
    if inspect.isawaitable(result):
        return await result
    return result


def _load_gpt_researcher() -> ResearcherFactory:
    try:
        from gpt_researcher import GPTResearcher
    except ImportError as exc:
        raise GPTResearcherError(
            "gpt-researcher is not installed. Install Obify with the providers extra before "
            "using research.provider=gpt_researcher."
        ) from exc
    return GPTResearcher


def _source_urls_from_state(state: PipelineState) -> tuple[str, ...]:
    if state.research is None:
        return ()
    return tuple(source.url for source in state.research.sources if source.url)


def _source_items(artifact: dict[str, Any]) -> tuple[Any, ...]:
    sources = artifact.get("sources")
    if isinstance(sources, dict):
        return tuple(sources.values())
    if isinstance(sources, (list, tuple)):
        return tuple(sources)
    return ()


def _source(index: int, item: Any) -> ResearchSource:
    if isinstance(item, str):
        return ResearchSource(
            source_id=f"src-{index:03d}",
            title=item,
            url=_url_or_none(item),
            source_type="web",
        )
    if not isinstance(item, dict):
        return ResearchSource(source_id=f"src-{index:03d}", title=f"Source {index}", source_type="web")
    url = _string_or_none(item.get("url") or item.get("href") or item.get("link"))
    return ResearchSource(
        source_id=_string_or_none(item.get("source_id") or item.get("id")) or f"src-{index:03d}",
        title=_string_or_none(item.get("title") or item.get("name") or url) or f"Source {index}",
        url=url,
        publisher=_string_or_none(item.get("publisher") or item.get("source")),
        published_at=_string_or_none(item.get("published_at") or item.get("published_date")),
        source_type=_string_or_none(item.get("source_type") or item.get("type")) or "web",
        notes=_string_or_none(item.get("content") or item.get("snippet") or item.get("summary")),
    )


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


def _string_or_none(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _url_or_none(value: str) -> str | None:
    stripped = value.strip()
    if stripped.startswith(("http://", "https://")):
        return stripped
    return None


@contextmanager
def _temporary_env(values: dict[str, str | None]) -> Iterator[None]:
    previous: dict[str, str | None] = {}
    for key, value in values.items():
        previous[key] = os.environ.get(key)
        if value:
            os.environ[key] = value
    try:
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
