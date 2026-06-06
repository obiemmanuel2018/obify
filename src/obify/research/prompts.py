from __future__ import annotations

from typing import Any

from obify.research.models import ResearchRequest
from obify.research.modes import discovery_enabled, topic_discovery_enabled


_DISCOVERY_REPORT_PROMPT = (
    "Write a discovery memo for a news episode. Start with the recommended "
    "episode angle, then compare the strongest candidate stories. For each candidate, "
    "include why it matters, the best evidence, what remains uncertain, media leads, "
    "and article-level or document-level source URLs. Do not cite generic publisher homepages."
)
_STANDARD_REPORT_PROMPT = (
    "Write a production research memo with supported facts, dates, open questions, media leads, "
    "and article-level or document-level source URLs. Do not cite generic publisher homepages."
)
_TOPIC_DISCOVERY_REPORT_PROMPT = (
    "Write a topic shortlist, not a full episode report. Return up to the requested number of topics. "
    "Use this exact markdown shape for each topic: '## Topic N: <title>', followed by 'Why it matters:', "
    "'Freshness:', 'Evidence:', 'Visual potential:', 'Uncertainty:', and 'Sources:'. Use article-level "
    "or document-level source URLs, not publisher homepages."
)


def report_prompt(request: ResearchRequest) -> str:
    if topic_discovery_enabled(request):
        return _TOPIC_DISCOVERY_REPORT_PROMPT
    return _DISCOVERY_REPORT_PROMPT if discovery_enabled(request) else _STANDARD_REPORT_PROMPT


def research_task(request: ResearchRequest) -> str:
    if topic_discovery_enabled(request):
        max_topics = int(request.metadata.get("max_topics") or 5)
        return (
            "Research task: find the latest candidate episode topics inside the channel beat. "
            f"Return the top {max_topics} topics only. Do not expand into a final episode report yet. "
            "Rank topics by freshness, source strength, audience relevance, consequence, visual potential, "
            "unresolved tension, and clear takeaway. For every topic, include what happened, why it matters, "
            "what remains uncertain, and article-level or document-level source URLs."
        )
    base = (
        "Research task: find current, citable, public sources that verify, update, "
        "contextualize, or challenge the assignment. Prioritize primary sources "
        "and reputable reporting. Cite article-level or document-level URLs, not "
        "publisher homepages. Surface conflicts, dates, open questions, and media "
        "leads that would help produce the episode."
    )
    if not discovery_enabled(request):
        return base
    return (
        base
        + " Because this is a discovery-led channel, identify multiple candidate episode stories "
        "inside the channel beat, compare them by freshness, source strength, audience relevance, "
        "consequence, visual potential, and unresolved tension, then recommend the strongest episode "
        "angle. Include the recommended angle, why it wins, what evidence supports it, what remains "
        "uncertain, and what viewers should watch next. Include at least five useful source URLs "
        "when public evidence is available."
    )


def channel_context(request: ResearchRequest) -> str | None:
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


def query_focus(request: ResearchRequest) -> str | None:
    focus = request.metadata.get("query_focus")
    return focus.strip() if isinstance(focus, str) and focus.strip() else None


def _metadata_text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    if isinstance(value, list):
        items = [str(item).strip() for item in value if str(item).strip()]
        return "; ".join(items) if items else None
    return None
