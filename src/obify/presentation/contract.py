from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from obify.presentation.communication import CommunicationIntentPlan
from obify.presentation.grammar import ChannelPresentationGrammar
from obify.presentation.layout import EpisodeLayoutPlan
from obify.presentation.planner import PresentationPlanDraft
from obify.presentation.profiles import FormatProfile


class PresentationContractError(ValueError):
    pass


@dataclass(frozen=True)
class PresentationOperatingContract:
    """Renderer-facing presentation contract for the flexible presentation system."""

    version: int
    content_mode: str
    format_profile: str
    communication: CommunicationIntentPlan
    profile: FormatProfile
    grammar: ChannelPresentationGrammar
    draft: PresentationPlanDraft
    layout: EpisodeLayoutPlan
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_positive_int(self.version, "presentation operating contract version")
        if self.content_mode != self.communication.content_mode:
            raise PresentationContractError("contract content_mode must match communication intent")
        if self.content_mode != self.profile.content_mode:
            raise PresentationContractError("contract content_mode must match format profile")
        if self.content_mode != self.draft.content_mode:
            raise PresentationContractError("contract content_mode must match planner draft")
        if self.format_profile != self.communication.format_profile:
            raise PresentationContractError("contract format_profile must match communication intent")
        if self.format_profile != self.profile.id:
            raise PresentationContractError("contract format_profile must match profile id")
        if self.format_profile != self.draft.format_profile:
            raise PresentationContractError("contract format_profile must match planner draft")

        intent_scenes = tuple(scene.scene_id for scene in self.communication.scenes)
        draft_scenes = tuple(scene.scene_id for scene in self.draft.scenes)
        layout_scenes = tuple(scene.scene_id for scene in self.layout.scenes)
        if intent_scenes != draft_scenes:
            raise PresentationContractError("communication and planner scene order must match")
        if intent_scenes != layout_scenes:
            raise PresentationContractError("communication and layout scene order must match")
        if self.layout.width <= 0 or self.layout.height <= 0:
            raise PresentationContractError("layout dimensions must be positive")

    def to_dict(self) -> dict[str, Any]:
        data = {
            "version": self.version,
            "content_mode": self.content_mode,
            "format_profile": self.format_profile,
            "communication": self.communication.to_dict(),
            "profile": self.profile.to_dict(),
            "grammar": self.grammar.to_dict(),
            "draft": self.draft.to_dict(),
            "layout": self.layout.to_dict(),
            "metadata": self.metadata,
        }
        if not self.metadata:
            data.pop("metadata")
        return data


def build_presentation_contract(
    communication: CommunicationIntentPlan,
    profile: FormatProfile,
    grammar: ChannelPresentationGrammar,
    draft: PresentationPlanDraft,
    layout: EpisodeLayoutPlan,
    *,
    metadata: dict[str, Any] | None = None,
) -> PresentationOperatingContract:
    return PresentationOperatingContract(
        version=1,
        content_mode=communication.content_mode,
        format_profile=communication.format_profile,
        communication=communication,
        profile=profile,
        grammar=grammar,
        draft=draft,
        layout=layout,
        metadata=metadata or {},
    )


def write_presentation_contract(
    path: Path,
    contract: PresentationOperatingContract,
) -> Path:
    _write_json(path, contract.to_dict())
    return path


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _require_positive_int(value: int, field_name: str) -> None:
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise PresentationContractError(f"{field_name} must be a positive integer")
