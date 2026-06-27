from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class DiscoveryIdea:
    """A creator-facing video idea discovered from search/source signals."""

    idea_id: str
    title: str
    summary: str
    angle: str | None = None
    source_urls: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class DiscoveryResult:
    """A saved list of suggested episode ideas."""

    channel_id: str
    prompt: str
    ideas: tuple[DiscoveryIdea, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)


class TopicDiscoveryProvider(Protocol):
    """Provider boundary for idea/topic discovery, not final production research."""

    name: str

    def discover(
        self,
        *,
        channel_id: str,
        prompt: str,
        max_results: int,
        search_query: str | None = None,
    ) -> DiscoveryResult:
        """Return candidate video ideas for a channel prompt."""
