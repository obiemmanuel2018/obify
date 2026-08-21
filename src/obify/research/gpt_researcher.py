from __future__ import annotations

import asyncio
import io
import inspect
import json
import logging
import os
import sys
import threading
import time
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterator

from obify.domain import ResearchDossier, ResearchSource
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.progress import progress_event
from obify.research.requirements import selected_opportunity_research_requirements


class GPTResearcherError(RuntimeError):
    """Raised when GPT Researcher cannot produce a deep research artifact."""


@dataclass
class CapturedProviderOutput:
    stdout: io.StringIO
    stderr: io.StringIO
    native_stdout_path: Path
    native_stderr_path: Path
    path: Path | None = None


ResearcherFactory = Callable[..., Any]


RESEARCH_PROFILE_PRESETS: dict[str, dict[str, int | None]] = {
    "draft": {
        "deep_research_breadth": 1,
        "deep_research_depth": 1,
        "deep_research_concurrency": 1,
        "total_words": 900,
        "timeout_sec": None,
        "max_iterations": 1,
        "max_results_per_query": 3,
    },
    "standard": {
        "deep_research_breadth": 4,
        "deep_research_depth": 2,
        "deep_research_concurrency": 2,
        "total_words": 2500,
        "timeout_sec": None,
        "max_iterations": 3,
        "max_results_per_query": 6,
    },
    "deep": {
        "deep_research_breadth": 5,
        "deep_research_depth": 2,
        "deep_research_concurrency": 3,
        "total_words": 3500,
        "timeout_sec": None,
        "max_iterations": 4,
        "max_results_per_query": 8,
    },
    "investigative": {
        "deep_research_breadth": 6,
        "deep_research_depth": 3,
        "deep_research_concurrency": 3,
        "total_words": 5000,
        "timeout_sec": None,
        "max_iterations": 6,
        "max_results_per_query": 10,
    },
}


OBIFY_EVIDENCE_DOSSIER_PROMPT = """\
You are preparing source-grounding for Obify, a video production engine.

Do not write a video script, documentary outline, production plan, shot list, audience note, or creative treatment.
Your job is to produce an evidence dossier that later creative agents can safely use.

Return Markdown with this structure:

# Evidence Dossier

## Research Question
State the factual question being researched in one or two sentences.

## Source-Backed Claims
List concise factual claims. Each claim must include at least one source URL from the provided context.
Use this exact pattern:
- Claim: <specific factual statement>
  Source: [<source title or publisher>](<url>)
  Confidence: high|medium|low

## Timeline
List dates or periods only when they are supported by the sources.

## Competing Explanations
List explanations or theories, with source URLs and uncertainty.

## Uncertainties And Gaps
List what is unknown, disputed, weakly sourced, or speculative.

## Source Notes
Briefly describe the strongest sources and what each one supports.

Rules:
- Every factual claim must point to a URL.
- If a point is not directly supported, mark it as uncertainty, not as a claim.
- Do not treat the video title as a real named entity unless a source explicitly supports that exact name.
- If the topic is a composite/hypothetical premise, research real analogues and label them as analogues.
- Prefer primary, academic, archival, official, or reputable journalistic sources.
- Avoid YouTube/social posts unless they are the subject being analyzed or no better source exists.
- Keep the report factual and production-neutral.
"""


@dataclass(frozen=True)
class GPTResearcherProvider:
    """V2 adapter for GPT Researcher deep research artifacts."""

    query: str | None = None
    report_type: str = "deep"
    tone: str | None = None
    source_urls: tuple[str, ...] = ()
    document_urls: tuple[str, ...] = ()
    query_domains: tuple[str, ...] = ()
    complement_source_urls: bool = True
    custom_prompt: str | None = None
    profile: str | None = None
    freshness: str | None = None
    timeout_sec: int | None = None
    deep_research_breadth: int | None = None
    deep_research_depth: int | None = None
    deep_research_concurrency: int | None = None
    total_words: int | None = None
    max_iterations: int | None = None
    max_results_per_query: int | None = None
    scanner_model: str | None = None
    reasoning_model: str | None = None
    synthesis_model: str | None = None
    embedding_model: str | None = None
    report_format: str | None = None
    name: str = "gpt_researcher"
    researcher_factory: ResearcherFactory | None = None
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    tavily_api_key: str | None = None

    def research(self, context: PipelineContext, state: PipelineState) -> ResearchDossier | None:
        query = _query(self.query, context, state, freshness=self.freshness)
        if not query:
            return None
        source_urls = self.source_urls or _source_urls_from_state(state)
        context.ensure_structure()
        resolved = _resolved_research_settings(
            profile=self.profile,
            timeout_sec=self.timeout_sec,
            deep_research_breadth=self.deep_research_breadth,
            deep_research_depth=self.deep_research_depth,
            deep_research_concurrency=self.deep_research_concurrency,
            total_words=self.total_words,
            max_iterations=self.max_iterations,
            max_results_per_query=self.max_results_per_query,
        )
        gpt_config = _gpt_researcher_config(
            deep_research_breadth=resolved["deep_research_breadth"],
            deep_research_depth=resolved["deep_research_depth"],
            deep_research_concurrency=resolved["deep_research_concurrency"],
            total_words=resolved["total_words"],
            max_iterations=resolved["max_iterations"],
            max_results_per_query=resolved["max_results_per_query"],
            scanner_model=self.scanner_model,
            reasoning_model=self.reasoning_model,
            synthesis_model=self.synthesis_model,
            embedding_model=self.embedding_model,
            report_format=self.report_format,
        )
        config_path = _write_gpt_researcher_config(context, gpt_config) if gpt_config else None
        config_path_value = str(config_path) if config_path else None
        env = {
            "OPENAI_API_KEY": self.openai_api_key,
            "ANTHROPIC_API_KEY": self.anthropic_api_key,
            "TAVILY_API_KEY": self.tavily_api_key,
        }
        with _temporary_env(env), _capture_gpt_researcher_output(context) as captured_output:
            with _research_progress_monitor(
                context,
                captured_output=captured_output,
                profile=self.profile,
                resolved=resolved,
                query=query,
            ) as progress:
                progress.phase(
                    "preparing query and provider config",
                    "provider setup",
                    detail=_research_config_detail(profile=self.profile, resolved=resolved, source_urls=source_urls),
                )
                researcher_factory = self.researcher_factory or _load_gpt_researcher()
                artifact = asyncio.run(
                    _run_researcher(
                        researcher_factory,
                        query=query,
                        report_type=self.report_type,
                        tone=self.tone,
                        source_urls=source_urls,
                        document_urls=self.document_urls,
                        query_domains=self.query_domains,
                        complement_source_urls=self.complement_source_urls,
                        custom_prompt=self.custom_prompt or OBIFY_EVIDENCE_DOSSIER_PROMPT,
                        report_format=self.report_format,
                        config_path=config_path_value,
                        timeout_sec=resolved["timeout_sec"],
                        progress=progress,
                    )
                )
                progress.phase(
                    "research artifact collected",
                    "ready for normalization",
                    progress=_research_artifact_progress(artifact),
                    status="done",
                )
        captured_log_path = context.project.relative_path(captured_output.path) if captured_output.path else None
        artifact_path = context.manifests.write_json(
            context.project.cache_path("research", "gpt-researcher-output.json"),
            {
                "provider": "gpt_researcher",
                "query": query,
                "report_type": self.report_type,
                "profile": self.profile,
                "freshness": self.freshness,
                "custom_prompt": self.custom_prompt or "obify_evidence_dossier",
                "complement_source_urls": self.complement_source_urls,
                "config_path": context.project.relative_path(config_path) if config_path else None,
                "captured_log_path": captured_log_path,
                "source_urls": source_urls,
                "document_urls": self.document_urls,
                "query_domains": self.query_domains,
                "models": {
                    "scanner_model": self.scanner_model,
                    "reasoning_model": self.reasoning_model,
                    "synthesis_model": self.synthesis_model,
                    "embedding_model": self.embedding_model,
                },
                "deep_research": {
                    "breadth": resolved["deep_research_breadth"],
                    "depth": resolved["deep_research_depth"],
                    "concurrency": resolved["deep_research_concurrency"],
                    "total_words": resolved["total_words"],
                    "max_iterations": resolved["max_iterations"],
                    "max_results_per_query": resolved["max_results_per_query"],
                    "timeout_sec": resolved["timeout_sec"],
                },
                "artifact": artifact,
            },
        )
        raw_report_path = _write_raw_report(context, artifact)
        return gpt_researcher_output_to_dossier(
            artifact,
            topic=str(context.settings.get("title") or query),
            query=query,
            artifact_path=context.project.relative_path(artifact_path),
            raw_report_path=context.project.relative_path(raw_report_path) if raw_report_path else None,
        )


def gpt_researcher_output_to_dossier(
    artifact: dict[str, Any],
    *,
    topic: str,
    query: str,
    artifact_path: str | None = None,
    raw_report_path: str | None = None,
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
    if raw_report_path:
        metadata["raw_report_path"] = raw_report_path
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


def _write_raw_report(context: PipelineContext, artifact: dict[str, Any]) -> Path | None:
    report = _string_or_none(artifact.get("report"))
    if not report:
        return None
    path = context.project.cache_path("research", "raw-report.md")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(report.rstrip() + "\n", encoding="utf-8")
    return path


async def _run_researcher(
    researcher_factory: ResearcherFactory,
    *,
    query: str,
    report_type: str,
    tone: str | None,
    source_urls: tuple[str, ...],
    document_urls: tuple[str, ...],
    query_domains: tuple[str, ...],
    complement_source_urls: bool,
    custom_prompt: str,
    report_format: str | None,
    config_path: str | None,
    timeout_sec: int | None,
    progress: "_ResearchProgressMonitor | None" = None,
) -> dict[str, Any]:
    if progress is not None:
        progress.phase("initializing research session", "creating researcher session")
    researcher = _instantiate_researcher(
        researcher_factory,
        query=query,
        report_type=report_type,
        tone=tone,
        source_urls=source_urls,
        document_urls=document_urls,
        query_domains=query_domains,
        complement_source_urls=complement_source_urls,
        report_format=report_format,
        config_path=config_path,
    )
    coroutine = _collect_research_artifact(researcher, custom_prompt=custom_prompt, progress=progress)
    if timeout_sec is not None:
        return await asyncio.wait_for(coroutine, timeout=timeout_sec)
    return await coroutine


async def _collect_research_artifact(
    researcher: Any,
    *,
    custom_prompt: str,
    progress: "_ResearchProgressMonitor | None" = None,
) -> dict[str, Any]:
    if progress is not None:
        progress.phase("discovering and reading sources", "searching, scraping, and summarizing")
    await _call_maybe_async(getattr(researcher, "conduct_research"))
    if progress is not None:
        progress.phase("writing evidence dossier", "synthesizing source-backed findings")
    report = await _call_maybe_async(getattr(researcher, "write_report"), custom_prompt=custom_prompt)
    if progress is not None:
        progress.phase("collecting source list, images, and costs", "finalizing provider artifact")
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
    document_urls: tuple[str, ...],
    query_domains: tuple[str, ...],
    complement_source_urls: bool,
    report_format: str | None,
    config_path: str | None,
) -> Any:
    kwargs: dict[str, Any] = {
        "query": query,
        "report_type": report_type,
    }
    if tone:
        kwargs["tone"] = tone
    if source_urls:
        kwargs["source_urls"] = list(source_urls)
        kwargs["complement_source_urls"] = complement_source_urls
    if document_urls:
        kwargs["document_urls"] = list(document_urls)
        kwargs["report_source"] = "hybrid" if source_urls or query_domains else "local"
    if query_domains:
        kwargs["query_domains"] = list(query_domains)
    if report_format:
        kwargs["report_format"] = report_format
    if config_path:
        kwargs["config_path"] = config_path
    return researcher_factory(**_supported_kwargs(researcher_factory, kwargs))


def _gpt_researcher_config(
    *,
    deep_research_breadth: int | None,
    deep_research_depth: int | None,
    deep_research_concurrency: int | None,
    total_words: int | None,
    max_iterations: int | None,
    max_results_per_query: int | None,
    scanner_model: str | None,
    reasoning_model: str | None,
    synthesis_model: str | None,
    embedding_model: str | None,
    report_format: str | None,
) -> dict[str, int | str]:
    config: dict[str, int | str] = {}
    if deep_research_breadth is not None:
        config["DEEP_RESEARCH_BREADTH"] = deep_research_breadth
    if deep_research_depth is not None:
        config["DEEP_RESEARCH_DEPTH"] = deep_research_depth
    if deep_research_concurrency is not None:
        config["DEEP_RESEARCH_CONCURRENCY"] = deep_research_concurrency
    if total_words is not None:
        config["TOTAL_WORDS"] = total_words
    if max_iterations is not None:
        config["MAX_ITERATIONS"] = max_iterations
    if max_results_per_query is not None:
        config["MAX_SEARCH_RESULTS_PER_QUERY"] = max_results_per_query
    if scanner_model:
        config["FAST_LLM"] = scanner_model
    if reasoning_model:
        config["SMART_LLM"] = reasoning_model
    if synthesis_model:
        config["STRATEGIC_LLM"] = synthesis_model
    if embedding_model:
        config["EMBEDDING"] = embedding_model
    if report_format:
        config["REPORT_FORMAT"] = report_format
    return config


def _write_gpt_researcher_config(context: PipelineContext, config: dict[str, int | str]) -> Path:
    path = context.project.cache_path("research", "gpt-researcher-config.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, indent=2, sort_keys=True, ensure_ascii=False), encoding="utf-8")
    return path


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


async def _call_maybe_async(callable_obj: Callable[..., Any], **kwargs: Any) -> Any:
    result = callable_obj(**_supported_kwargs(callable_obj, kwargs))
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
        notes=_source_notes(item),
    )


def _resolved_research_settings(
    *,
    profile: str | None,
    timeout_sec: int | None,
    deep_research_breadth: int | None,
    deep_research_depth: int | None,
    deep_research_concurrency: int | None,
    total_words: int | None,
    max_iterations: int | None,
    max_results_per_query: int | None,
) -> dict[str, int | None]:
    preset = RESEARCH_PROFILE_PRESETS.get((profile or "").strip().lower(), {})
    return {
        "timeout_sec": timeout_sec if timeout_sec is not None else preset.get("timeout_sec"),
        "deep_research_breadth": deep_research_breadth
        if deep_research_breadth is not None
        else preset.get("deep_research_breadth"),
        "deep_research_depth": deep_research_depth
        if deep_research_depth is not None
        else preset.get("deep_research_depth"),
        "deep_research_concurrency": deep_research_concurrency
        if deep_research_concurrency is not None
        else preset.get("deep_research_concurrency"),
        "total_words": total_words if total_words is not None else preset.get("total_words"),
        "max_iterations": max_iterations if max_iterations is not None else preset.get("max_iterations"),
        "max_results_per_query": max_results_per_query
        if max_results_per_query is not None
        else preset.get("max_results_per_query"),
    }


def _query(explicit_query: str | None, context: PipelineContext, state: PipelineState, *, freshness: str | None = None) -> str:
    for value in (
        explicit_query,
        context.settings.get("research_query"),
    ):
        if isinstance(value, str) and value.strip():
            return _with_freshness(
                _with_selected_requirements(value.strip(), state),
                freshness,
            )
    if state.production_brief is not None:
        return _with_freshness(
            _with_selected_requirements(
                _evidence_query(
                    title=state.production_brief.title
                    or str(context.settings.get("title") or context.episode_id),
                    premise=state.production_brief.premise,
                    source_text=None,
                ),
                state,
            ),
            freshness,
        )
    return _with_freshness(
        _with_selected_requirements(
            _evidence_query(
                title=str(context.settings.get("title") or context.episode_id),
                premise=None,
                source_text=_source_material(context),
            ),
            state,
        ),
        freshness,
    )


def _with_selected_requirements(query: str, state: PipelineState) -> str:
    requirements = selected_opportunity_research_requirements(state.production_brief)
    if not requirements:
        return query
    lines = [
        query,
        "Creator-selected evidence requirements to resolve independently:",
        *(
            f"- [req-{index:03d}] {requirement}"
            for index, requirement in enumerate(requirements, start=1)
        ),
        (
            "Address every requirement with independent authoritative sources. "
            "Do not use the public YouTube discovery references as factual proof. "
            "State conflicting or unresolved evidence explicitly."
        ),
    ]
    return "\n".join(lines)


def _with_freshness(query: str, freshness: str | None) -> str:
    normalized = (freshness or "none").strip().lower()
    if normalized in {"", "none"}:
        return query
    instructions = {
        "daily": "Prioritize facts, sources, and updates from the last 24 hours when the topic is current.",
        "weekly": "Prioritize sources and updates from the last 7 days when the topic is current.",
        "monthly": "Prioritize sources and updates from the last 30 days when the topic is current.",
    }
    instruction = instructions.get(normalized)
    if not instruction:
        return query
    return f"{query}\nFreshness requirement: {instruction}"


def _evidence_query(*, title: str, premise: str | None, source_text: str | None) -> str:
    parts = [
        f"Research source-backed factual evidence for the episode concept: {title.strip()}",
        (
            "Focus on real facts, chronology, primary sources, competing explanations, and uncertainty. "
            "Do not assume the episode title is the name of a real person, place, or event unless sources confirm it. "
            "If the concept is composite or hypothetical, identify real analogous cases and clearly label them as analogues."
        ),
    ]
    if premise:
        parts.append(f"Producer premise to fact-check: {_truncate(premise, 900)}")
    if source_text:
        parts.append(f"Source material to investigate, not to treat as fact: {_truncate(source_text, 1800)}")
    return "\n".join(parts)


def _source_material(context: PipelineContext) -> str | None:
    for key in ("source_prompt", "story_text", "content", "prompt"):
        value = context.settings.get(key)
        if isinstance(value, str) and value.strip():
            return _clean_source_material(value)
    return ""


def _clean_source_material(value: str) -> str:
    cleaned = value.replace("\ufeff", "").strip()
    cleaned = "\n".join(line.strip() for line in cleaned.splitlines() if line.strip())
    return cleaned


def _truncate(value: str, limit: int) -> str:
    cleaned = " ".join(value.split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 3].rstrip() + "..."


def _string_or_none(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _source_notes(item: dict[str, Any]) -> str | None:
    for key in ("content", "raw_content", "snippet", "summary", "text"):
        value = _string_or_none(item.get(key))
        if value:
            return _truncate_source_notes(value)
    return None


def _truncate_source_notes(value: str, limit: int = 4000) -> str:
    cleaned = " ".join(value.replace("\ufeff", "").split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 3].rstrip() + "..."


def _url_or_none(value: str) -> str | None:
    stripped = value.strip()
    if stripped.startswith(("http://", "https://")):
        return stripped
    return None


class _ResearchProgressMonitor:
    def __init__(
        self,
        context: PipelineContext,
        *,
        captured_output: CapturedProviderOutput,
        interval_sec: float = 3.0,
    ) -> None:
        self.context = context
        self.captured_output = captured_output
        self.interval_sec = interval_sec
        self.started_at = time.monotonic()
        self._done = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._action = "preparing research"
        self._subject = "waiting for provider activity"
        self._detail: str | None = None
        self._progress: str | None = None
        self._status: str | None = None
        self._last_signature: tuple[str | None, str | None, str | None, str | None, str | None] | None = None

    def start(self) -> "_ResearchProgressMonitor":
        if self.context.progress is None:
            return self
        self._thread = threading.Thread(target=self._run, name="obify-research-progress", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._done.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)

    def phase(
        self,
        action: str,
        subject: str,
        *,
        progress: str | None = None,
        detail: str | None = None,
        status: str | None = None,
    ) -> None:
        with self._lock:
            self._action = action
            self._subject = subject
            self._detail = detail
            self._progress = progress
            self._status = status
        self.emit(force=True)

    def emit(self, *, force: bool = False) -> None:
        if self.context.progress is None:
            return
        with self._lock:
            action = self._action
            subject = self._subject
            progress = self._progress or f"elapsed={_format_elapsed(time.monotonic() - self.started_at)}"
            detail = _join_detail(self._detail, _capture_size_detail(self.captured_output))
            status = self._status
        signature = (action, subject, progress, detail, status)
        if not force and signature == self._last_signature:
            return
        self._last_signature = signature
        message = f"Deep Research {action}: {subject}"
        if progress:
            message += f" ({progress})"
        if detail:
            message += f" - {detail}"
        self.context.progress.emit(
            progress_event(
                "stage_message",
                message,
                stage="brief_research",
                metadata={
                    "stage": "brief_research",
                    "action": action,
                    "subject": subject,
                    "progress": progress,
                    **({"detail": detail} if detail else {}),
                    **({"status": status} if status else {}),
                },
            )
        )

    def _run(self) -> None:
        while not self._done.wait(self.interval_sec):
            self.emit()


@contextmanager
def _research_progress_monitor(
    context: PipelineContext,
    *,
    captured_output: CapturedProviderOutput,
    profile: str | None,
    resolved: dict[str, int | None],
    query: str,
) -> Iterator[_ResearchProgressMonitor]:
    del profile, resolved, query
    monitor = _ResearchProgressMonitor(context, captured_output=captured_output).start()
    try:
        yield monitor
    finally:
        monitor.stop()


def _research_config_detail(
    *,
    profile: str | None,
    resolved: dict[str, int | None],
    source_urls: tuple[str, ...],
) -> str:
    parts = [
        f"profile={profile or 'custom'}",
        f"depth={resolved.get('deep_research_depth') or '-'}",
        f"breadth={resolved.get('deep_research_breadth') or '-'}",
        f"timeout={_format_timeout(resolved.get('timeout_sec'))}",
    ]
    if source_urls:
        parts.append(f"seed_sources={len(source_urls)}")
    return " | ".join(parts)


def _research_artifact_progress(artifact: dict[str, Any]) -> str:
    sources = artifact.get("sources")
    source_count = len(sources) if isinstance(sources, (list, tuple, dict)) else 0
    report = artifact.get("report")
    word_count = len(str(report).split()) if isinstance(report, str) else 0
    return f"sources={source_count} words={word_count}"


def _capture_size_detail(captured: CapturedProviderOutput) -> str | None:
    total = len(captured.stdout.getvalue()) + len(captured.stderr.getvalue())
    total += _capture_file_size(captured.native_stdout_path)
    total += _capture_file_size(captured.native_stderr_path)
    if total <= 0:
        return None
    return f"captured={_format_bytes(total)}"


def _capture_file_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _join_detail(*parts: str | None) -> str | None:
    values = [part for part in parts if part]
    return " | ".join(values) if values else None


def _format_elapsed(value: float) -> str:
    seconds = max(0, int(value))
    minutes, seconds = divmod(seconds, 60)
    if minutes:
        return f"{minutes}m{seconds:02d}s"
    return f"{seconds}s"


def _format_timeout(value: int | None) -> str:
    if value is None:
        return "-"
    return _format_elapsed(float(value))


def _format_bytes(value: int) -> str:
    if value < 1024:
        return f"{value}B"
    if value < 1024 * 1024:
        return f"{value / 1024:.1f}KB"
    return f"{value / (1024 * 1024):.1f}MB"


@contextmanager
def _capture_gpt_researcher_output(context: PipelineContext) -> Iterator[CapturedProviderOutput]:
    context.ensure_structure()
    native_stdout_path = context.project.logs_dir / "gpt-researcher-native-stdout.tmp"
    native_stderr_path = context.project.logs_dir / "gpt-researcher-native-stderr.tmp"
    captured = CapturedProviderOutput(
        stdout=io.StringIO(),
        stderr=io.StringIO(),
        native_stdout_path=native_stdout_path,
        native_stderr_path=native_stderr_path,
    )
    with (
        _capture_native_fds(native_stdout_path, native_stderr_path),
        redirect_stdout(captured.stdout),
        redirect_stderr(captured.stderr),
        _capture_external_loggers(captured.stderr),
    ):
        yield captured
    text = _captured_provider_text(captured)
    if not text:
        return
    path = context.project.logs_dir / "gpt-researcher-output.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    _unlink_if_exists(native_stdout_path)
    _unlink_if_exists(native_stderr_path)
    captured.path = path


@contextmanager
def _capture_native_fds(stdout_path: Path, stderr_path: Path) -> Iterator[None]:
    stdout_path.parent.mkdir(parents=True, exist_ok=True)
    stderr_path.parent.mkdir(parents=True, exist_ok=True)
    _flush_standard_streams()
    saved_stdout_fd = os.dup(1)
    saved_stderr_fd = os.dup(2)
    stdout_fd = os.open(stdout_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    stderr_fd = os.open(stderr_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.dup2(stdout_fd, 1)
        os.dup2(stderr_fd, 2)
        yield
    finally:
        _flush_standard_streams()
        os.dup2(saved_stdout_fd, 1)
        os.dup2(saved_stderr_fd, 2)
        for fd in (stdout_fd, stderr_fd, saved_stdout_fd, saved_stderr_fd):
            try:
                os.close(fd)
            except OSError:
                pass


@contextmanager
def _capture_external_loggers(stream: io.StringIO) -> Iterator[None]:
    logger_names = ("research", "scraper", "gpt_researcher")
    snapshots = []
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(name)s - %(levelname)s - %(message)s"))
    for name in logger_names:
        logger = logging.getLogger(name)
        snapshots.append((logger, logger.level, logger.propagate, logger.disabled, list(logger.handlers)))
        logger.handlers = [handler]
        logger.setLevel(logging.DEBUG)
        logger.propagate = False
        logger.disabled = False
    try:
        yield
    finally:
        for logger, level, propagate, disabled, handlers in snapshots:
            logger.handlers = handlers
            logger.setLevel(level)
            logger.propagate = propagate
            logger.disabled = disabled


def _captured_provider_text(captured: CapturedProviderOutput) -> str:
    sections = []
    stdout = captured.stdout.getvalue().strip()
    stderr = captured.stderr.getvalue().strip()
    native_stdout = _read_capture_file(captured.native_stdout_path).strip()
    native_stderr = _read_capture_file(captured.native_stderr_path).strip()
    if stdout:
        sections.append("[stdout]\n" + stdout)
    if stderr:
        sections.append("[stderr]\n" + stderr)
    if native_stdout:
        sections.append("[native stdout]\n" + native_stdout)
    if native_stderr:
        sections.append("[native stderr]\n" + native_stderr)
    return "\n\n".join(sections).rstrip() + ("\n" if sections else "")


def _read_capture_file(path: Path) -> str:
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8", errors="replace")


def _flush_standard_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        flush = getattr(stream, "flush", None)
        if callable(flush):
            try:
                flush()
            except (OSError, ValueError):
                pass


def _unlink_if_exists(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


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
