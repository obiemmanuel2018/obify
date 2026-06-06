from __future__ import annotations

import asyncio
import importlib.metadata
import os
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Iterable

from obify.core.story_sections import research_story_context
from obify.core.settings import ResearchSettings
from obify.research.models import RawResearchResult, ResearchRequest


@dataclass(frozen=True)
class ResearchReadinessIssue:
    level: str
    message: str


_RECURSIVE_RESEARCH_PRESETS = {
    "standard": {
        "breadth": 2,
        "depth": 1,
        "concurrency": 2,
        "total_words": 1800,
        "timeout_sec": 900,
    },
    "deep": {
        "breadth": 4,
        "depth": 2,
        "concurrency": 4,
        "total_words": 2500,
        "timeout_sec": 1800,
    },
}

_QUICK_RESEARCH_TIMEOUT_SEC = 180
_MAX_STORY_CONTEXT_CHARS = 12000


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
        query = _query_for_request(request, self.settings)
        recursive_config = _recursive_config(self.settings)
        timeout_sec = _timeout_sec(self.settings)
        resolved_window = _resolve_time_window(request, self.settings)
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
                "deep_research_breadth": recursive_config["breadth"],
                "deep_research_depth": recursive_config["depth"],
                "deep_research_concurrency": recursive_config["concurrency"],
                "total_words": recursive_config["total_words"],
                "timeout_sec": timeout_sec,
                "time_window": self.settings.time_window,
                "time_window_start": _format_datetime(resolved_window[0])
                if resolved_window
                else None,
                "time_window_end": _format_datetime(resolved_window[1])
                if resolved_window
                else None,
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


def _query_for_request(
    request: ResearchRequest,
    settings: ResearchSettings | None = None,
) -> str:
    parts = [
        f"Research objective: {request.query.strip()}",
    ]
    instruction = _time_window_instruction(request, settings)
    if instruction:
        parts.append(instruction)
    channel_context = _channel_context_for_request(request)
    if channel_context:
        parts.extend(["", "Channel operating brief:", channel_context])
    story_context = _story_context_for_request(request)
    if story_context:
        parts.extend(
            [
                "",
                "Story brief/source material:",
                story_context,
                "",
                _research_task_for_request(request),
            ]
        )
    return "\n".join(part for part in parts if part)


def _research_task_for_request(request: ResearchRequest) -> str:
    channel = request.metadata.get("channel")
    discovery = request.metadata.get("discovery")
    discovery_enabled = (
        isinstance(channel, dict)
        and channel.get("mode") == "discovery_led"
        or isinstance(discovery, dict)
        and bool(discovery.get("enabled"))
    )
    base = (
        "Research task: find current, citable, public sources that verify, update, "
        "contextualize, or challenge the story brief. Prioritize primary sources "
        "and reputable reporting. Surface conflicts, dates, open questions, and "
        "media leads that would help produce the episode."
    )
    if not discovery_enabled:
        return base
    return (
        base
        + " Because this is a discovery-led channel, identify multiple candidate episode stories "
        "inside the channel beat, compare them by freshness, source strength, audience relevance, "
        "consequence, visual potential, and unresolved tension, then recommend the strongest episode "
        "angle. Include the recommended angle, why it wins, what evidence supports it, what remains "
        "uncertain, and what viewers should watch next."
    )


def _channel_context_for_request(request: ResearchRequest) -> str | None:
    lines: list[str] = []
    channel = request.metadata.get("channel")
    if isinstance(channel, dict):
        for label, key in (
            ("Mode", "mode"),
            ("Beat", "beat"),
            ("Audience", "audience"),
            ("Episode goal", "episode_goal"),
        ):
            value = _metadata_text(channel.get(key))
            if value:
                lines.append(f"{label}: {value}")
    discovery = request.metadata.get("discovery")
    if isinstance(discovery, dict):
        enabled = discovery.get("enabled")
        if enabled is not None:
            lines.append(f"Discovery enabled: {bool(enabled)}")
        for label, key in (
            ("Cadence", "cadence"),
            ("Selection rules", "selection_rules"),
            ("Coverage lanes", "coverage_lanes"),
        ):
            value = _metadata_text(discovery.get(key))
            if value:
                lines.append(f"{label}: {value}")
    research = request.metadata.get("research")
    if isinstance(research, dict):
        for label, key in (
            ("Source priorities", "source_priorities"),
            ("Avoid sources", "avoid_sources"),
        ):
            value = _metadata_text(research.get(key))
            if value:
                lines.append(f"{label}: {value}")
    return "\n".join(lines) if lines else None


def _metadata_text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    if isinstance(value, list):
        items = [str(item).strip() for item in value if str(item).strip()]
        return "; ".join(items) if items else None
    return None


def _time_window_instruction(
    request: ResearchRequest,
    settings: ResearchSettings | None,
) -> str | None:
    if not settings or not settings.time_window:
        return None
    window = settings.time_window
    resolved = _resolve_time_window(request, settings)
    if resolved is None:
        return (
            f"Research time window: focus on the current {window} reporting "
            "window. Use older sources only for background or long-running context."
        )
    start, cutoff = resolved
    return (
        "Research time window: focus on developments from "
        f"{_format_datetime(start)} through {_format_datetime(cutoff)} "
        f"(the current {window} reporting window). Use older sources only "
        "for background or long-running context."
    )


def _resolve_time_window(
    request: ResearchRequest,
    settings: ResearchSettings | None,
) -> tuple[datetime, datetime] | None:
    if not settings or not settings.time_window:
        return None
    cutoff = _parse_datetime(request.reporting_cutoff)
    if cutoff is None:
        return None
    window = settings.time_window
    if window == "daily":
        start = cutoff.replace(hour=0, minute=0, second=0, microsecond=0)
    elif window == "weekly":
        day_start = cutoff.replace(hour=0, minute=0, second=0, microsecond=0)
        start = day_start - timedelta(days=day_start.weekday())
    elif window == "monthly":
        start = cutoff.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    else:
        return None
    return start, cutoff


def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _format_datetime(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def _story_context_for_request(request: ResearchRequest) -> str | None:
    try:
        text = request.content_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    text = _strip_story_frontmatter(text).strip()
    if not text:
        return None
    sectioned = research_story_context(text)
    if sectioned:
        text = sectioned
    if len(text) <= _MAX_STORY_CONTEXT_CHARS:
        return text
    return f"{text[:_MAX_STORY_CONTEXT_CHARS].rstrip()}\n\n[Story brief truncated.]"


def _strip_story_frontmatter(text: str) -> str:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return text
    for index, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            return "\n".join(lines[index + 1 :])
    return text


def _report_type(settings: ResearchSettings) -> str:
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
    if settings.depth == "quick":
        return float(_QUICK_RESEARCH_TIMEOUT_SEC)
    return float(_recursive_config(settings)["timeout_sec"])


def _provider_env(settings: ResearchSettings) -> dict[str, str]:
    values = {
        "RETRIEVER": settings.retriever,
        "REPORT_FORMAT": settings.report_format,
        "FAST_LLM": settings.fast_llm,
        "SMART_LLM": settings.smart_llm,
        "STRATEGIC_LLM": settings.strategic_llm,
        "EMBEDDING": settings.embedding,
    }
    if settings.depth in {"standard", "deep"}:
        recursive_config = _recursive_config(settings)
        values.update(
            {
                "DEEP_RESEARCH_BREADTH": str(recursive_config["breadth"]),
                "DEEP_RESEARCH_DEPTH": str(recursive_config["depth"]),
                "DEEP_RESEARCH_CONCURRENCY": str(recursive_config["concurrency"]),
                "TOTAL_WORDS": str(recursive_config["total_words"]),
            }
        )
    return values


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
