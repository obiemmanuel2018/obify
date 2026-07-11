"""Character continuity contracts shared by planning and generation."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


ContinuityLock = Literal["none", "soft", "high"]
CharacterScope = Literal["channel", "episode", "generated", "generic"]
CharacterStatus = Literal["draft", "needs_reference", "ready", "rejected"]
CharacterSource = Literal[
    "manual",
    "configured",
    "detected",
    "script",
    "scene_plan",
    "imported",
    "generated_reference",
    "inferred",
]
CharacterProminence = Literal["primary", "secondary", "background"]
FaceVisibility = Literal["clear", "partial", "hidden", "none", "unknown"]


@dataclass(frozen=True)
class CharacterReferenceSet:
    """Versioned reference material used to preserve one character identity."""

    reference_set_id: str
    character_id: str
    images: tuple[str, ...] = ()
    version: int = 1
    status: CharacterStatus = "draft"
    source: str = "manual"
    styles: tuple[str, ...] = ()


@dataclass(frozen=True)
class CharacterProfile:
    """Canonical character identity available to planning and generation."""

    character_id: str
    scope: CharacterScope = "episode"
    lock: ContinuityLock = "soft"
    status: CharacterStatus = "draft"
    aliases: tuple[str, ...] = ()
    reference_images: tuple[str, ...] = ()
    reference_set_id: str | None = None
    description: str | None = None
    traits: tuple[str, ...] = ()
    wardrobe: str | None = None
    age: str | None = None
    setting: str | None = None
    approved: bool = False
    source: str = "inferred"
    version: int = 1
    reference_count: int = 1
    reference_styles: tuple[str, ...] = ()


@dataclass(frozen=True)
class CharacterRegistry:
    """Canonical cast available to one production."""

    characters: tuple[CharacterProfile, ...] = ()

    def get(self, character_id: str) -> CharacterProfile | None:
        return next((item for item in self.characters if item.character_id == character_id), None)


@dataclass(frozen=True)
class CharacterAppearance:
    """Where and how a character should appear in a planned visual unit."""

    character_id: str
    scene_id: str | None = None
    clip_id: str | None = None
    request_id: str | None = None
    prominence: CharacterProminence = "primary"
    face_visibility: FaceVisibility = "unknown"
    continuity_required: bool = True
    metadata: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class ContinuityBinding:
    """Reference material and lock level bound to one generated asset request."""

    request_id: str
    character_ids: tuple[str, ...]
    lock: ContinuityLock
    reference_images: tuple[str, ...] = ()
    reference_set_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class ContinuityPlan:
    """Auditable proof of how character identity was protected for an episode."""

    characters: tuple[CharacterProfile, ...] = ()
    bindings: tuple[ContinuityBinding, ...] = ()
    metadata: dict[str, object] = field(default_factory=dict)
