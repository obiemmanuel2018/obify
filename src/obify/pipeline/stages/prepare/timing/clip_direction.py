from __future__ import annotations

import re
from typing import Any

from obify.agents import AgentContractError, AgentInput, AgentRegistry, validated_intent
from obify.domain import ScenePlan, ScriptSegment, TimingCue
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.shared.creative_brief import creative_brief_for_role


def agent_clip_intent(
    context: PipelineContext,
    state: PipelineState,
    agents: AgentRegistry | None,
    *,
    cue: TimingCue,
    scene: ScenePlan | None,
    segment: ScriptSegment | None,
) -> dict[str, Any]:
    if agents is None or agents.get("visual_director") is None:
        return {}
    result = agents.run(
        AgentInput(
            role="visual_director",
            creative_brief=creative_brief_for_role(context, state, "visual_director"),
            task="Create timed clip-level visual direction from voiceover timing.",
            context={
                "scene_id": cue.scene_id,
                "scene_title": scene.title if scene else None,
                "scene_role": scene.role if scene else None,
                "script_segment_id": cue.script_segment_id,
                "narration": cue.text,
                "visual_anchor": segment.metadata.get("visual_anchor") if segment else None,
                "character_ids": segment.metadata.get("character_ids") if segment else (),
                "start_sec": cue.start_sec,
                "end_sec": cue.end_sec,
            },
            constraints=("match the spoken narration span", "preserve recurring character continuity"),
        )
    )
    try:
        return validated_intent(result, role="visual_director", allow_empty=True)
    except AgentContractError:
        return {}


def merged_direction_metadata(
    *, scene: ScenePlan | None, segment: ScriptSegment | None, cue: TimingCue
) -> dict[str, Any]:
    metadata: dict[str, Any] = {}
    if scene is not None:
        metadata.update(scene.metadata)
        metadata["scene_title"] = scene.title
        metadata["scene_role"] = scene.role
    if segment is not None:
        metadata.update(segment.metadata)
        metadata["script_segment_kind"] = segment.kind
    metadata.update(cue.metadata)
    return metadata


def visual_brief(
    *,
    scene: ScenePlan | None,
    segment: ScriptSegment | None,
    narration: str,
    metadata: dict[str, Any],
    visual_moment: str | None = None,
    clip_purpose: str | None = None,
) -> str:
    parts = [
        f"{clip_purpose} moment" if clip_purpose else None,
        visual_moment,
        clean_optional(metadata.get("visual_anchor")),
        clean_optional(metadata.get("image_prompt")),
        clean_optional(metadata.get("viewer_question")),
        clean_optional(metadata.get("tension")),
        scene.title if scene else None,
        narration,
    ]
    if segment is not None and segment.metadata.get("source_notes"):
        parts.append(f"source context: {segment.metadata['source_notes']}")
    return ", ".join(str(part) for part in parts if part)


def viewer_takeaway(
    *, narration: str, visual_moment: str | None, clip_purpose: str, metadata: dict[str, Any]
) -> str:
    explicit = clean_optional(metadata.get("viewer_takeaway"))
    if explicit:
        return explicit
    question = clean_optional(metadata.get("viewer_question"))
    if question:
        return f"Make the viewer feel the unresolved question: {question}"
    subject = visual_moment or narration
    evidence_ids = tuple(metadata.get("source_ids") or ()) + tuple(metadata.get("claim_ids") or ())
    evidence_hint = (
        f" using supplied evidence {', '.join(str(item) for item in evidence_ids)}"
        if evidence_ids
        else ""
    )
    purpose = {
        "hook": "what starts the story",
        "question": "what the viewer should wonder about",
        "turn": "what changes in the story",
        "evidence": "the concrete proof behind the narration",
        "consequence": "the visible result of the narrated cause",
        "absence": "what is missing or has disappeared",
        "hold": "the emotional meaning that should linger",
        "develop": "the next understandable step in the explanation",
        "establish": "where the viewer is and what matters first",
    }.get(clip_purpose, "the meaning of the narration")
    return f"Help the viewer understand {purpose}{evidence_hint}: {subject}"


def clip_purpose(
    index: int,
    count: int,
    *,
    narration: str,
    scene: ScenePlan | None,
    semantic_role: str | None = None,
) -> str:
    role_map = {
        "opening_hook": "hook",
        "viewer_question": "question",
        "contrast_turn": "turn",
        "evidence": "evidence",
        "consequence": "consequence",
        "absence": "absence",
        "payoff_or_bridge": "hold",
    }
    if semantic_role in role_map:
        return role_map[semantic_role]
    lowered = narration.lower()
    if index == 1 and scene is not None and scene.role == "intro":
        return "hook"
    if "?" in narration:
        return "question"
    if any(word in lowered for word in ("then", "but", "however", "instead", "suddenly")):
        return "turn"
    if any(word in lowered for word in ("no ", "nothing", "empty", "silence", "absent", "absence")):
        return "absence"
    if any(word in lowered for word in ("map", "record", "letter", "source", "document", "evidence")):
        return "evidence"
    if index == count and count > 1:
        return "hold"
    if index == 1:
        return "establish"
    return "develop"


def visual_moment(
    *,
    scene: ScenePlan | None,
    segment: ScriptSegment | None,
    metadata: dict[str, Any],
    narration: str,
    clip_index: int,
    clip_count: int,
    clip_purpose: str,
) -> str:
    candidates = visual_moment_candidates(scene=scene, segment=segment, metadata=metadata)
    selected = candidates[min(clip_index - 1, len(candidates) - 1)] if candidates else None
    base = selected or narration
    lower = clean_optional(metadata.get("lower_third"))
    title = clean_optional(metadata.get("title_card"))
    if clip_purpose == "hook" and title:
        return f"{base}; introduce the title-card mood without crowding the frame"
    if clip_purpose in {"hold", "absence"} and lower:
        return f"{base}; leave safe lower-third space for {lower}"
    if clip_purpose == "question":
        return f"{base}; frame the visual as an unresolved question"
    if clip_purpose == "turn":
        return f"{base}; make the visual change feel like a story turn"
    if clip_purpose == "evidence":
        return f"{base}; show this as proof, document, map, record, or concrete observed detail"
    if clip_purpose == "consequence":
        return f"{base}; make the cause-and-effect relationship visually clear"
    if clip_count > 1:
        return f"{base}; clip {clip_index} of {clip_count}, focused on the '{clip_purpose}' beat"
    return base


def visual_moment_candidates(
    *, scene: ScenePlan | None, segment: ScriptSegment | None, metadata: dict[str, Any]
) -> tuple[str, ...]:
    values: list[str] = []
    if scene is not None and scene.beats:
        values.extend(beat.description for beat in scene.beats if beat.description)
    values.extend(
        str(value)
        for value in (
            metadata.get("visual_anchor"),
            metadata.get("image_prompt"),
            segment.metadata.get("visual_anchor") if segment is not None else None,
            scene.title if scene is not None else None,
        )
        if value
    )
    moments: list[str] = []
    for value in values:
        moments.extend(split_visual_anchor(value))
    return tuple(dict.fromkeys(item for item in moments if item))


def split_visual_anchor(value: str) -> tuple[str, ...]:
    cleaned = " ".join(str(value).split())
    if not cleaned:
        return ()
    pieces = [
        piece.strip(" .")
        for piece in re.split(
            r"\s*;\s*|\s+then\s+|\s+cut to\s+|\s+dissolving into\s+|\s+beside\s+",
            cleaned,
            flags=re.IGNORECASE,
        )
        if piece.strip(" .")
    ]
    return tuple(pieces) if len(pieces) > 1 else (cleaned,)


def character_ids(metadata: dict[str, Any], *, visible_only: bool = False) -> tuple[str, ...]:
    value = metadata.get("character_ids") or ()
    if isinstance(value, str):
        return (value,)
    if visible_only and not isinstance(value, (list, tuple)):
        return ()
    return tuple(str(item) for item in value if not visible_only or str(item).strip())


def motion_style_for_clip(
    base_style: str, *, clip_purpose: str, clip_index: int, clip_count: int
) -> str:
    if clip_purpose == "hook":
        return "slow_push"
    if clip_purpose == "turn":
        return "gentle_reveal"
    if clip_purpose == "evidence":
        return "documentary_scan"
    if clip_purpose == "consequence":
        return "connected_reveal"
    if clip_purpose in {"absence", "hold"}:
        return "static_hold"
    if clip_index == clip_count and clip_count > 1:
        return "slow_pull"
    return base_style


def clip_kind(*, metadata: dict[str, Any]) -> str:
    return "video" if metadata.get("preferred_asset_kind") == "video" else "image"


def clean_optional(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None
