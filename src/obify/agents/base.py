from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Literal, Protocol


AgentRole = Literal[
    "niche_strategist",
    "market_researcher",
    "opportunity_strategist",
    "producer",
    "story_editor",
    "retention_director",
    "scene_writer",
    "voice_director",
    "visual_director",
    "character_director",
    "motion_director",
    "sound_director",
    "quality_reviewer",
    "publisher",
    "packaging_reviewer",
]

MODEL_BACKED_AGENT_ROLES: frozenset[AgentRole] = frozenset(
    {
        "niche_strategist",
        "market_researcher",
        "opportunity_strategist",
        "producer",
        "story_editor",
        "retention_director",
        "scene_writer",
        "voice_director",
        "visual_director",
        "character_director",
        "motion_director",
        "sound_director",
        "quality_reviewer",
        "publisher",
        "packaging_reviewer",
    }
)
AgentMessageLevel = Literal["info", "warning", "error"]
AgentMediaKind = Literal["image"]


@dataclass(frozen=True)
class AgentCreativeDirective:
    """One traceable creative requirement supplied to a model-backed role."""

    directive_id: str
    source: str
    text: str
    required: bool = True


@dataclass(frozen=True)
class AgentCreativeBrief:
    """Bounded, role-specific creative direction for one agent call."""

    schema_version: int
    role: AgentRole
    channel: dict[str, Any] = field(default_factory=dict)
    episode: dict[str, Any] = field(default_factory=dict)
    strategy: dict[str, Any] = field(default_factory=dict)
    lessons: dict[str, Any] = field(default_factory=dict)
    directives: tuple[AgentCreativeDirective, ...] = ()
    provenance: dict[str, Any] = field(default_factory=dict)
    fingerprint: str = ""

    @property
    def required_directive_ids(self) -> tuple[str, ...]:
        return tuple(item.directive_id for item in self.directives if item.required)


@dataclass(frozen=True)
class AgentMedia:
    """File attachment made available to a creative agent."""

    kind: AgentMediaKind
    path: str
    label: str | None = None
    mime_type: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AgentInput:
    """Read-only input packet passed from a pipeline stage into an agent."""

    role: AgentRole
    task: str
    context: dict[str, Any] = field(default_factory=dict)
    constraints: tuple[str, ...] = ()
    prior_intent: dict[str, Any] = field(default_factory=dict)
    media: tuple[AgentMedia, ...] = ()
    creative_brief: AgentCreativeBrief | None = None


@dataclass(frozen=True)
class AgentMessage:
    """Structured note emitted by an agent for traceability and review."""

    level: AgentMessageLevel
    message: str
    code: str | None = None


@dataclass(frozen=True)
class AgentResult:
    """Typed wrapper for agent output before pipeline validation."""

    intent: dict[str, Any] = field(default_factory=dict)
    notes: tuple[str, ...] = ()
    messages: tuple[AgentMessage, ...] = ()
    confidence: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def with_intent(self, **values: Any) -> "AgentResult":
        intent = dict(self.intent)
        intent.update(values)
        return replace(self, intent=intent)

    def with_note(self, note: str) -> "AgentResult":
        return replace(self, notes=(*self.notes, note))

    def with_message(
        self,
        message: str,
        *,
        level: AgentMessageLevel = "info",
        code: str | None = None,
    ) -> "AgentResult":
        return replace(
            self, messages=(*self.messages, AgentMessage(level=level, message=message, code=code))
        )

    @property
    def has_errors(self) -> bool:
        return any(message.level == "error" for message in self.messages)


class CreativeAgent(Protocol):
    """Agent boundary: create intent, never render or mutate project files directly."""

    name: str
    role: AgentRole

    def run(self, inputs: AgentInput) -> AgentResult:
        """Produce creative intent for a pipeline stage."""
