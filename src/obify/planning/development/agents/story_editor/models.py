from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class StoryContract:
    must_preserve: tuple[str, ...] = ()
    allowed_inference: tuple[str, ...] = ()
    must_not_invent: tuple[str, ...] = ()


@dataclass(frozen=True)
class StoryEdit:
    enhanced_story: str
    story_summary: str
    core_promise: str
    narrative_beats: tuple[dict, ...] = ()
    emotional_arc: tuple[dict, ...] = ()
    story_contract: StoryContract = field(default_factory=StoryContract)
    truth_review: dict | None = None
    scene_writing_guidance: dict | None = None
