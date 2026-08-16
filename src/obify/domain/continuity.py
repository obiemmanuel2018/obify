"""Character continuity contracts shared by planning and generation."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


ContinuityLock = Literal["none", "soft", "high"]
CharacterScope = Literal["channel", "episode", "generated", "generic"]
CharacterStatus = Literal["draft", "needs_reference", "needs_review", "ready", "rejected", "stale"]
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
CharacterEntityType = Literal[
    "named_identity",
    "recurring_role",
    "anonymous_ensemble",
    "generic_extra",
]
ContinuityMode = Literal["required", "preferred", "off"]
CharacterReferenceType = Literal["identity", "look", "same_moment"]


@dataclass(frozen=True)
class CharacterIdentitySpec:
    """Immutable, character-specific appearance facts used to create and verify identity."""

    age_band: str | None = None
    presentation: str | None = None
    heritage: str | None = None
    complexion: str | None = None
    face_shape: str | None = None
    eyes: str | None = None
    brows: str | None = None
    nose: str | None = None
    hair: str | None = None
    build: str | None = None
    distinctive_markers: tuple[str, ...] = ()
    avoid_similarity_to: tuple[str, ...] = ()

    @property
    def is_specific(self) -> bool:
        values = (
            self.age_band,
            self.presentation,
            self.complexion,
            self.face_shape,
            self.eyes,
            self.brows,
            self.nose,
            self.hair,
            self.build,
        )
        return sum(bool(value) for value in values) + len(self.distinctive_markers) >= 3


@dataclass(frozen=True)
class CharacterLook:
    """Versioned wardrobe and mutable physical state for a continuity moment."""

    look_id: str
    character_id: str
    wardrobe: str | None = None
    hair_state: str | None = None
    accessories: tuple[str, ...] = ()
    physical_state: tuple[str, ...] = ()
    moment_id: str | None = None
    version: int = 1


@dataclass(frozen=True)
class EnsembleProfile:
    """Population-level art direction that must not become a shared face identity."""

    ensemble_id: str
    age_mix: str = "varied ages"
    presentation_mix: str = "varied presentation"
    complexion_range: str | None = None
    facial_variety: str = "clearly varied facial structures"
    hair_variety: str = "varied hair textures and styles"
    build_variety: str = "varied body builds"
    wardrobe_range: str | None = None
    era: str | None = None
    forbidden_homogenization: tuple[str, ...] = (
        "duplicate faces",
        "cloned people",
        "one repeated identity across the crowd",
    )


@dataclass(frozen=True)
class CharacterReference:
    """A fingerprinted and reviewable character reference candidate."""

    reference_id: str
    character_id: str
    path: str
    reference_type: CharacterReferenceType = "identity"
    fingerprint: str | None = None
    status: CharacterStatus = "needs_review"
    look_id: str | None = None
    moment_id: str | None = None
    model: str | None = None
    provider: str | None = None
    attempt: int = 1
    metadata: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class CharacterPlan:
    """Typed canonical identities, looks, ensembles, and final shot appearances."""

    characters: tuple["CharacterProfile", ...] = ()
    looks: tuple[CharacterLook, ...] = ()
    ensembles: tuple[EnsembleProfile, ...] = ()
    appearances: tuple["CharacterAppearance", ...] = ()
    schema_version: int = 2
    metadata: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class ContinuityQualityDecision:
    """Multimodal review decision for a reference or generated shot."""

    subject_id: str
    subject_kind: Literal["reference", "shot"]
    status: Literal["approved", "retry", "blocked", "needs_human_review"]
    reason: str
    character_ids: tuple[str, ...] = ()
    repair_prompt: str | None = None
    attempt: int = 1
    checks: dict[str, object] = field(default_factory=dict)
    metadata: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class ContinuityQualityPlan:
    """Auditable reference and shot continuity review with repair selections."""

    decisions: tuple[ContinuityQualityDecision, ...] = ()
    selected_asset_ids: dict[str, str] = field(default_factory=dict)
    status: Literal["ready", "blocked", "disabled"] = "ready"
    schema_version: int = 2
    metadata: dict[str, object] = field(default_factory=dict)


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
    entity_type: CharacterEntityType = "named_identity"
    identity_spec: CharacterIdentitySpec | None = None
    references: tuple[CharacterReference, ...] = ()
    profile_fingerprint: str | None = None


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
    entity_type: CharacterEntityType = "named_identity"
    continuity_mode: ContinuityMode = "preferred"
    look_id: str | None = None
    moment_id: str | None = None
    state_tags: tuple[str, ...] = ()
    held_props: tuple[str, ...] = ()
    metadata: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class ContinuityBinding:
    """Reference material and lock level bound to one generated asset request."""

    request_id: str
    character_ids: tuple[str, ...]
    lock: ContinuityLock
    reference_images: tuple[str, ...] = ()
    reference_set_ids: tuple[str, ...] = ()
    required_reference_images: tuple[str, ...] = ()
    reference_manifest: tuple[str, ...] = ()
    delivered_reference_images: tuple[str, ...] = ()
    dropped_reference_images: tuple[str, ...] = ()


@dataclass(frozen=True)
class ContinuityPlan:
    """Auditable proof of how character identity was protected for an episode."""

    characters: tuple[CharacterProfile, ...] = ()
    bindings: tuple[ContinuityBinding, ...] = ()
    metadata: dict[str, object] = field(default_factory=dict)
