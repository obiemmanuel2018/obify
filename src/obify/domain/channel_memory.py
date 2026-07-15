from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


MemoryItemStatus = Literal["candidate", "accepted", "rejected", "superseded"]
TopicMapStatus = Literal["active", "experimental", "avoid", "retired"]


@dataclass(frozen=True)
class TopicMapEntry:
    """One durable subject area the channel may or may not pursue."""

    topic_id: str
    topic: str
    pillar: str = ""
    audience_need: str = ""
    angles: tuple[str, ...] = ()
    priority: float | None = None
    status: TopicMapStatus = "active"
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PackagingPattern:
    """A reviewed title/thumbnail lesson for future packaging."""

    pattern_id: str
    statement: str
    use_when: str = ""
    avoid_when: str = ""
    examples: tuple[str, ...] = ()
    confidence: float | None = None
    evidence_ids: tuple[str, ...] = ()
    status: MemoryItemStatus = "candidate"
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RetentionLesson:
    """A reviewed lesson about hooks, pacing, structure, or payoff."""

    lesson_id: str
    statement: str
    recommended_action: str = ""
    applies_to: tuple[str, ...] = ()
    confidence: float | None = None
    evidence_ids: tuple[str, ...] = ()
    status: MemoryItemStatus = "candidate"
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AudienceQuestion:
    """A durable audience need or question worth serving."""

    question_id: str
    question: str
    theme: str = ""
    intent: str = ""
    source: str = "manual"
    priority: float | None = None
    evidence_ids: tuple[str, ...] = ()
    status: MemoryItemStatus = "candidate"
    metadata: dict[str, Any] = field(default_factory=dict)
