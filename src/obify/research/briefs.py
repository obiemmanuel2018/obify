from __future__ import annotations

import re
from dataclasses import dataclass

from obify.core.settings import ResearchSettings
from obify.research.models import ResearchRequest
from obify.research.modes import research_objective
from obify.research.prompts import channel_context, query_focus, report_prompt, research_task
from obify.research.story_context import story_context
from obify.research.time_window import format_datetime, resolve_time_window, time_window_instruction


@dataclass(frozen=True)
class ResearchBrief:
    query: str
    report_prompt: str
    time_window_start: str | None = None
    time_window_end: str | None = None


_MAX_QUERY_CHARS = 7000


def build_research_brief(
    request: ResearchRequest,
    settings: ResearchSettings | None = None,
) -> ResearchBrief:
    resolved_window = resolve_time_window(request, settings)
    parts = [f"Research objective: {research_objective(request)}"]

    window = time_window_instruction(settings, resolved_window)
    if window:
        parts.append(window)

    context = channel_context(request)
    if context:
        parts.extend(["", "Channel operating brief:", context])

    focus = query_focus(request)
    if focus:
        parts.extend(["", "Discovery focus:", focus])

    story = story_context(request)
    if story:
        parts.extend(["", "Story brief/source material:", story])

    report_shape = report_prompt(request)
    parts.extend(["", research_task(request), "", "Expected report shape:", report_shape])
    return ResearchBrief(
        query=_trim_query("\n".join(part for part in parts if part)),
        report_prompt=report_shape,
        time_window_start=format_datetime(resolved_window[0]) if resolved_window else None,
        time_window_end=format_datetime(resolved_window[1]) if resolved_window else None,
    )


def _trim_query(query: str) -> str:
    if len(query) <= _MAX_QUERY_CHARS:
        return query
    task_match = re.search(r"\nResearch task:", query)
    task = query[task_match.start() :] if task_match else ""
    head_limit = _MAX_QUERY_CHARS - len(task) - 40
    if head_limit < 1000:
        return query[:_MAX_QUERY_CHARS].rstrip() + "\n\n[Research query truncated.]"
    return query[:head_limit].rstrip() + "\n\n[Research query truncated.]" + task
