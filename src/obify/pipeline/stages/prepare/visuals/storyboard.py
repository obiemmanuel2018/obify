"""Cinematic storyboard planning and deterministic flow validation.

The visual director still writes the provider prompt for each timed shot.  This module
owns the preceding editorial contract so prompt generation cannot collapse a scene into
near-identical illustrations of the same narration line.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from math import ceil
from typing import Any

from obify.domain import Clip, EpisodeVisualBible, ScenePlan, SceneVisualPlan, ShotCard
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.quality.visual_storyboard import (
    DOCUMENTARY_ROLES,
)


FLOW_SCHEMA_VERSION = 2
_DIMENSIONS = (
    "subject",
    "action",
    "framing",
    "viewpoint",
    "setting",
    "evidence",
    "composition",
    "motion",
)


@dataclass(frozen=True)
class StoryboardBundle:
    """Inspectable storyboard decisions before visual prompts are generated."""

    bible: EpisodeVisualBible
    scenes: tuple[SceneVisualPlan, ...]
    shots_by_clip: dict[str, ShotCard]
    mode: str


def visual_flow_enabled(settings: dict[str, Any]) -> bool:
    value = settings.get("visual_flow")
    if isinstance(value, dict):
        return value.get("enabled", True) is not False
    return value is not False


def retime_clips_for_storyboard(context: PipelineContext, clips: tuple[Clip, ...]) -> tuple[Clip, ...]:
    """Merge excess seed clips into purposeful shots without crossing scene boundaries.

    Timing preparation intentionally makes conservative, short narration chunks.  The visual
    planner may merge those chunks into a slower cinematic shot, but it never changes the total
    covered time or loses the originating cue/segment metadata.
    """
    flow = context.settings.get("visual_flow")
    settings = flow if isinstance(flow, dict) else {}
    max_duration = _positive_number(settings.get("max_shot_duration_sec"), default=8.0)
    retime_after = _positive_integer(settings.get("retime_after_clip_count"), default=6)
    result: list[Clip] = []
    for scene_id in dict.fromkeys(clip.scene_id for clip in clips):
        scene_clips = tuple(
            part
            for clip in clips
            if clip.scene_id == scene_id
            for part in _split_long_clip(clip, max_duration=max_duration)
        )
        if not scene_clips:
            continue
        target_count = max(1, ceil(sum(clip.duration_sec for clip in scene_clips) / max_duration))
        if len(scene_clips) <= retime_after or len(scene_clips) <= target_count:
            result.extend(scene_clips)
            continue
        for group_index in range(target_count):
            start = round(group_index * len(scene_clips) / target_count)
            end = round((group_index + 1) * len(scene_clips) / target_count)
            grouped = scene_clips[start:end] or scene_clips[start : start + 1]
            result.append(_merged_clip(scene_id, group_index + 1, grouped))
    return tuple(result)


def _merged_clip(scene_id: str, index: int, clips: tuple[Clip, ...]) -> Clip:
    first, last = clips[0], clips[-1]
    narration = " ".join(item.narration or "" for item in clips).strip() or None
    source_clip_ids = tuple(
        dict.fromkeys(
            source_id
            for item in clips
            for source_id in tuple(item.metadata.get("source_clip_ids") or (item.clip_id,))
        )
    )
    source_ids = tuple(dict.fromkeys(value for item in clips for value in _source_ids(item)))
    purposes = tuple(
        item.visual_purpose or item.metadata.get("visual_purpose") or "develop" for item in clips
    )
    return Clip(
        clip_id=f"{scene_id}-visual-{index:02d}",
        scene_id=scene_id,
        start_sec=first.start_sec,
        end_sec=last.end_sec,
        kind="video" if any(item.kind in {"video", "broll"} for item in clips) else "image",
        narration=narration,
        visual_brief=first.visual_brief or last.visual_brief,
        viewer_takeaway=last.viewer_takeaway or first.viewer_takeaway,
        visual_purpose=purposes[0] if len(set(purposes)) == 1 else "develop",
        character_ids=tuple(dict.fromkeys(value for item in clips for value in item.character_ids)),
        motion_style=first.motion_style,
        metadata={
            **first.metadata,
            "source_clip_ids": source_clip_ids,
            "source_ids": source_ids,
            "claim_ids": tuple(
                dict.fromkeys(
                    str(value)
                    for item in clips
                    for value in tuple(item.metadata.get("claim_ids") or ())
                )
            ),
            "narration_anchor": narration,
            "visual_retimed": True,
            "visual_seed_clip_count": len(clips),
        },
    )


def _split_long_clip(clip: Clip, *, max_duration: float) -> tuple[Clip, ...]:
    """Split an oversized timing seed while retaining its narration order and lineage."""
    if clip.duration_sec <= max_duration:
        return (clip,)
    count = ceil(clip.duration_sec / max_duration)
    words = (clip.narration or "").split()
    parts: list[Clip] = []
    for index in range(count):
        start = round(clip.start_sec + (clip.duration_sec * index / count), 3)
        end = round(
            clip.end_sec if index + 1 == count else clip.start_sec + (clip.duration_sec * (index + 1) / count),
            3,
        )
        word_start = round(index * len(words) / count)
        word_end = round((index + 1) * len(words) / count)
        narration = " ".join(words[word_start:word_end]).strip() or clip.narration
        source_clip_ids = tuple(clip.metadata.get("source_clip_ids") or (clip.clip_id,))
        parts.append(
            replace(
                clip,
                clip_id=f"{clip.clip_id}-visual-{index + 1:02d}",
                start_sec=start,
                end_sec=end,
                narration=narration,
                metadata={
                    **clip.metadata,
                    "source_clip_ids": source_clip_ids,
                    "narration_anchor": narration,
                    "visual_retimed": True,
                    "visual_seed_clip_count": 1,
                },
            )
        )
    return tuple(parts)


def story_mode(context: PipelineContext, state: PipelineState) -> str:
    config = context.settings.get("visual_story_mode")
    if isinstance(config, str) and config.strip().lower() in {"documentary", "narrative"}:
        return config.strip().lower()
    flow = context.settings.get("visual_flow")
    configured = flow.get("story_mode") if isinstance(flow, dict) else None
    if isinstance(configured, str) and configured.strip().lower() in {"documentary", "narrative"}:
        return configured.strip().lower()
    if state.research is not None or any(_source_ids(clip) for clip in (state.clips.clips if state.clips else ())):
        return "documentary"
    return "narrative"


def build_storyboard(context: PipelineContext, state: PipelineState) -> StoryboardBundle:
    """Build a safe, deterministic cinematic flow for all current timed clips."""
    if state.clips is None:
        raise ValueError("Storyboard planning requires timed clips.")
    mode = story_mode(context, state)
    bible = _episode_bible(context, state, mode=mode)
    shots_by_clip: dict[str, ShotCard] = {}
    scene_plans: list[SceneVisualPlan] = []
    for scene in state.scenes:
        scene_clips = tuple(clip for clip in state.clips.clips if clip.scene_id == scene.scene_id)
        cards = _scene_cards(scene, scene_clips, mode=mode)
        shots_by_clip.update({card.clip_id: card for card in cards})
        scene_plans.append(_scene_plan(scene, cards, mode=mode))
    # Timing can contain a scene ID absent from the plan during partial recovery.  It still
    # receives a deterministic storyboard instead of falling back to a repeated generic shot.
    planned_scene_ids = {scene.scene_id for scene in state.scenes}
    for scene_id in dict.fromkeys(clip.scene_id for clip in state.clips.clips if clip.scene_id not in planned_scene_ids):
        synthetic = ScenePlan(scene_id=scene_id, title=scene_id, narration="")
        scene_clips = tuple(clip for clip in state.clips.clips if clip.scene_id == scene_id)
        cards = _scene_cards(synthetic, scene_clips, mode=mode)
        shots_by_clip.update({card.clip_id: card for card in cards})
        scene_plans.append(_scene_plan(synthetic, cards, mode=mode))
    return StoryboardBundle(
        bible=bible,
        scenes=tuple(scene_plans),
        shots_by_clip=shots_by_clip,
        mode=mode,
    )


def storyboard_metadata(card: ShotCard) -> dict[str, Any]:
    """Persist the binding storyboard instruction alongside the provider request."""
    return {
        "schema_version": FLOW_SCHEMA_VERSION,
        "story_function": card.story_function,
        "visual_role": card.visual_role,
        "narrative_claim": card.narrative_claim,
        "evidence_focus": card.evidence_focus,
        "evidence_class": card.evidence_class,
        "required_change": card.required_change,
        "continuity_anchor_ids": card.continuity_anchor_ids,
        "planned_media_kind": card.planned_media_kind,
        "source_clip_ids": card.source_clip_ids,
        "transition_in": card.transition_in,
        "transition_out": card.transition_out,
        "shot_size": card.shot_size,
        "camera_angle": card.camera_angle,
        "composition": card.composition,
        "action": card.action,
        "subject": card.subject,
    }


def validate_storyboard(bundle: StoryboardBundle, clips: tuple[Clip, ...]) -> tuple[str, ...]:
    """Return actionable errors before asset production can create paid requests."""
    errors: list[str] = []
    expected = {clip.clip_id for clip in clips}
    actual = set(bundle.shots_by_clip)
    if expected != actual:
        errors.append("storyboard must contain exactly one shot card for every timed clip")
    for scene_id in dict.fromkeys(clip.scene_id for clip in clips):
        scene_clips = tuple(clip for clip in clips if clip.scene_id == scene_id)
        cards = tuple(bundle.shots_by_clip[clip.clip_id] for clip in scene_clips if clip.clip_id in bundle.shots_by_clip)
        errors.extend(_validate_scene(scene_id, scene_clips, cards, bundle.mode))
    return tuple(errors)


def repair_storyboard(bundle: StoryboardBundle, clips: tuple[Clip, ...]) -> StoryboardBundle:
    """Make one deterministic repair pass when a planner repeats adjacent shots."""
    repaired = dict(bundle.shots_by_clip)
    for scene_id in dict.fromkeys(clip.scene_id for clip in clips):
        prior: ShotCard | None = None
        for index, clip in enumerate(item for item in clips if item.scene_id == scene_id):
            card = repaired.get(clip.clip_id)
            if card is None:
                continue
            if prior is not None and not _is_hold(card) and _changed_dimensions(prior, card) < 2:
                shot_size, angle, composition = _camera_pattern(index + 2)
                card = replace(
                    card,
                    shot_size=shot_size,
                    camera_angle=angle,
                    composition=composition,
                    required_change=("framing", "viewpoint", "composition"),
                    transition_in="perspective_cut",
                )
                repaired[clip.clip_id] = card
            prior = repaired[clip.clip_id]
    return replace(bundle, shots_by_clip=repaired)


def apply_scene_storyboard_intent(
    bundle: StoryboardBundle, intent: dict[str, Any]
) -> StoryboardBundle:
    """Apply a validated optional director scene plan without changing voiceover timing."""
    raw = intent.get("scene_storyboard")
    if not isinstance(raw, dict):
        return bundle
    scene_id = _text(raw.get("scene_id"))
    shots = raw.get("shots")
    if not scene_id or not isinstance(shots, list):
        return bundle
    existing = {
        clip_id: card for clip_id, card in bundle.shots_by_clip.items() if card.scene_id == scene_id
    }
    proposed = {
        _text(item.get("clip_id")): item
        for item in shots
        if isinstance(item, dict) and _text(item.get("clip_id"))
    }
    if set(proposed) != set(existing):
        return bundle
    updated = dict(bundle.shots_by_clip)
    for clip_id, card in existing.items():
        item = proposed[clip_id]
        evidence = _text(item.get("evidence_class"))
        media_kind = _text(item.get("planned_media_kind"))
        if evidence not in {
            "sourced_asset",
            "faithful_reconstruction",
            "explanatory_graphic",
            "metaphorical_visual",
        } or media_kind not in {"image", "video"}:
            return bundle
        updated[clip_id] = replace(
            card,
            story_function=_text(item.get("story_function")) or card.story_function,
            visual_role=_text(item.get("visual_role")) or card.visual_role,  # type: ignore[arg-type]
            narrative_claim=_text(item.get("narrative_claim")) or card.narrative_claim,
            evidence_focus=_text(item.get("evidence_focus")) or card.evidence_focus,
            subject=_text(item.get("subject")) or card.subject,
            action=_text(item.get("action")) or card.action,
            shot_size=_text(item.get("shot_size")) or card.shot_size,
            camera_angle=_text(item.get("camera_angle")) or card.camera_angle,
            composition=_text(item.get("composition")) or card.composition,
            evidence_class=evidence,  # type: ignore[arg-type]
            planned_media_kind=media_kind,  # type: ignore[arg-type]
            required_change=_strings(item.get("required_change")) or card.required_change,
            continuity_anchor_ids=_strings(item.get("continuity_anchor_ids"))
            or card.continuity_anchor_ids,
            transition_in=_text(item.get("transition_in")) or card.transition_in,
            transition_out=_text(item.get("transition_out")) or card.transition_out,
        )
    scenes = tuple(
        _synchronize_scene_summary(
            scene,
            cards=tuple(
                card for card in updated.values() if card.scene_id == scene_id
            ),
            objective=_text(raw.get("objective")) or scene.objective,
            story_arc=_strings(raw.get("story_arc")) or scene.story_arc,
            opening_state=_text(raw.get("opening_state")) or scene.opening_state,
            evidence_turn=_text(raw.get("evidence_turn")) or scene.evidence_turn,
            ending_state=_text(raw.get("ending_state")) or scene.ending_state,
            recurring_motif_ids=(
                _strings(raw.get("recurring_motif_ids")) or scene.recurring_motif_ids
            ),
        )
        if scene.scene_id == scene_id
        else scene
        for scene in bundle.scenes
    )
    return replace(bundle, shots_by_clip=updated, scenes=scenes)


def _synchronize_scene_summary(
    scene: SceneVisualPlan,
    *,
    cards: tuple[ShotCard, ...],
    objective: str,
    story_arc: tuple[str, ...],
    opening_state: str,
    evidence_turn: str,
    ending_state: str,
    recurring_motif_ids: tuple[str, ...],
) -> SceneVisualPlan:
    """Derive scene-level review fields from the cards that downstream stages actually use."""
    ordered = tuple(sorted(cards, key=lambda card: card.start_sec))
    if not ordered:
        return replace(
            scene,
            objective=objective,
            story_arc=story_arc,
            opening_state=opening_state,
            evidence_turn=evidence_turn,
            ending_state=ending_state,
            recurring_motif_ids=recurring_motif_ids,
        )
    anchors = tuple(
        dict.fromkeys(anchor for card in ordered for anchor in card.continuity_anchor_ids)
    )
    looks = tuple(dict.fromkeys(look for card in ordered for look in card.look_ids))
    motifs = tuple(anchor for anchor in anchors if anchor.startswith("motif:"))
    return replace(
        scene,
        objective=objective,
        visual_progression=tuple(card.subject for card in ordered),
        transition_in=ordered[0].transition_in,
        transition_out=ordered[-1].transition_out,
        character_look_ids=looks,
        required_anchor_ids=anchors,
        story_arc=story_arc,
        opening_state=opening_state,
        evidence_turn=evidence_turn,
        ending_state=ending_state,
        role_sequence=tuple(card.visual_role for card in ordered),  # type: ignore[arg-type]
        recurring_motif_ids=motifs or recurring_motif_ids,
    )


def apply_storyboard_to_clip(clip: Clip, card: ShotCard) -> Clip:
    """Make the storyboard the source of truth for downstream motion and requests."""
    return replace(
        clip,
        kind=card.planned_media_kind,
        visual_brief=card.subject,
        visual_purpose=card.story_function,
        motion_style=card.motion_treatment,
        metadata={
            **clip.metadata,
            "storyboard": storyboard_metadata(card),
            "visual_purpose": card.story_function,
            "clip_purpose": card.story_function,
            "motion_style": card.motion_treatment,
            "preferred_asset_kind": card.planned_media_kind,
            "visual_flow_schema_version": FLOW_SCHEMA_VERSION,
        },
    )


def _episode_bible(context: PipelineContext, state: PipelineState, *, mode: str) -> EpisodeVisualBible:
    identity = context.settings.get("visual_identity")
    identity = identity if isinstance(identity, dict) else {}
    direction = identity.get("art_direction") if isinstance(identity.get("art_direction"), dict) else {}
    title = state.require_episode().title if state.episode is not None else "episode"
    return EpisodeVisualBible(
        medium=str(direction.get("medium") or identity.get("preset") or "editorial documentary stills"),
        palette=str(direction.get("palette") or "cohesive channel palette"),
        lighting=str(direction.get("lighting") or "motivated scene lighting"),
        camera_language=(
            "establish geography, move toward human pressure, then change viewpoint at each story turn"
        ),
        composition_rules=(
            "one clear story relationship per frame",
            "preserve screen direction and recurring anchors within a scene",
            "change at least two visual dimensions between non-hold shots",
        ),
        edit_rhythm="varied purposeful shots; holds only when narration needs emotional space",
        evidence_treatment=(
            "distinguish sourced evidence, faithful reconstruction, explanation, and metaphor"
            if mode == "documentary"
            else "make character desire, choice, and consequence legible without false factual claims"
        ),
        text_treatment="avoid generated readable text",
        recurring_location_ids=tuple(
            str(scene.metadata.get("location_id"))
            for scene in state.scenes
            if scene.metadata.get("location_id")
        ),
        metadata={"schema_version": FLOW_SCHEMA_VERSION, "story_mode": mode, "episode_title": title},
    )


def _scene_cards(scene: ScenePlan, clips: tuple[Clip, ...], *, mode: str) -> tuple[ShotCard, ...]:
    cards: list[ShotCard] = []
    previous: ShotCard | None = None
    for index, clip in enumerate(clips):
        function = _story_function(clip, index=index, count=len(clips))
        role = _visual_role(clip, function=function)
        shot_size, angle, composition = _camera_pattern(index)
        anchors = _anchors(scene, clip)
        evidence = _evidence_class(clip, mode=mode)
        media_kind = "video" if clip.kind in {"video", "broll"} else "image"
        transition = _transition(function, index=index)
        card = ShotCard(
            shot_id=f"shot-{clip.clip_id}",
            clip_id=clip.clip_id,
            scene_id=clip.scene_id,
            start_sec=clip.start_sec,
            end_sec=clip.end_sec,
            purpose=f"Advance the scene through {function}",
            subject=_subject(clip, scene),
            action=_action(clip, function),
            shot_size=shot_size,
            camera_angle=angle,
            composition=composition,
            transition=transition,
            motion_treatment=_motion(function, index=index, count=len(clips)),
            prompt="",
            character_ids=clip.character_ids,
            location_id=_text(scene.metadata.get("location_id")) or scene.scene_id,
            required_anchor_ids=anchors,
            source_ids=_source_ids(clip),
            generation_action="generate",
            story_function=function,
            visual_role=role,  # type: ignore[arg-type]
            narrative_claim=_narrative_claim(clip, function),
            evidence_focus=_evidence_focus(clip, role),
            evidence_class=evidence,
            required_change=_required_change(previous, function),
            continuity_anchor_ids=anchors,
            planned_media_kind=media_kind,
            source_clip_ids=(clip.clip_id,),
            transition_in=transition,
            transition_out="cut" if index + 1 < len(clips) else "scene_bridge",
            metadata={"storyboard_schema_version": FLOW_SCHEMA_VERSION, "story_mode": mode},
        )
        cards.append(card)
        previous = card
    return tuple(cards)


def _scene_plan(scene: ScenePlan, cards: tuple[ShotCard, ...], *, mode: str) -> SceneVisualPlan:
    first = cards[0] if cards else None
    evidence = next((card for card in cards if card.evidence_class != "metaphorical_visual"), first)
    last = cards[-1] if cards else None
    return SceneVisualPlan(
        scene_id=scene.scene_id,
        objective=f"Make the viewer follow the changing meaning of {scene.title}",
        mood=_text(scene.metadata.get("mood")) or "focused",
        location_id=_text(scene.metadata.get("location_id")) or scene.scene_id,
        time_context=_text(scene.metadata.get("time_context")) or "story-consistent",
        visual_progression=tuple(card.subject for card in cards) or (scene.title,),
        transition_in=cards[0].transition_in if cards else "cut",
        transition_out=cards[-1].transition_out if cards else "cut",
        character_look_ids=tuple(dict.fromkeys(item for card in cards for item in card.look_ids)),
        required_anchor_ids=tuple(dict.fromkeys(item for card in cards for item in card.continuity_anchor_ids)),
        story_mode=mode,  # type: ignore[arg-type]
        story_arc=tuple(card.story_function for card in cards),
        opening_state=first.narrative_claim if first else scene.title,
        evidence_turn=evidence.narrative_claim if evidence else scene.title,
        ending_state=last.narrative_claim if last else scene.title,
        role_sequence=tuple(card.visual_role for card in cards),  # type: ignore[arg-type]
        recurring_motif_ids=tuple(
            dict.fromkeys(anchor for card in cards for anchor in card.continuity_anchor_ids if anchor.startswith("motif:"))
        ),
        continuity_rules=(
            "preserve recurring anchors only when they advance the scene",
            "do not repeat a visual role more than twice unless the shot is an intentional bridge",
        ),
        metadata={"schema_version": FLOW_SCHEMA_VERSION},
    )


def _validate_scene(
    scene_id: str, clips: tuple[Clip, ...], cards: tuple[ShotCard, ...], mode: str
) -> tuple[str, ...]:
    errors: list[str] = []
    if len(cards) != len(clips):
        return (f"{scene_id}: storyboard coverage is incomplete",)
    previous: ShotCard | None = None
    for clip, card in zip(clips, cards, strict=True):
        if round(card.start_sec, 3) != round(clip.start_sec, 3) or round(card.end_sec, 3) != round(clip.end_sec, 3):
            errors.append(f"{scene_id}: {card.clip_id} changes its voiceover timing")
        if card.planned_media_kind not in {"image", "video"}:
            errors.append(f"{scene_id}: {card.clip_id} has unsupported media kind")
        if mode == "documentary" and card.evidence_class not in {
            "sourced_asset",
            "faithful_reconstruction",
            "explanatory_graphic",
            "metaphorical_visual",
        }:
            errors.append(f"{scene_id}: {card.clip_id} lacks a documentary evidence class")
        if mode == "documentary" and card.visual_role not in DOCUMENTARY_ROLES:
            errors.append(f"{scene_id}: {card.clip_id} has unsupported documentary visual role")
        if not card.narrative_claim:
            errors.append(f"{scene_id}: {card.clip_id} lacks a visual claim")
        if previous is not None and not _is_hold(card) and _changed_dimensions(previous, card) < 2:
            errors.append(f"{scene_id}: {card.clip_id} repeats the preceding shot without a meaningful change")
        previous = card
    return tuple(errors)


def _story_function(clip: Clip, *, index: int, count: int) -> str:
    purpose = (clip.visual_purpose or clip.metadata.get("visual_purpose") or "").lower()
    mapped = {
        "question": "perspective_shift",
        "evidence": "evidence_reveal",
        "turn": "complication",
        "consequence": "consequence",
        "absence": "complication",
        "hold": "bridge",
        "payoff": "payoff",
    }
    if purpose in mapped:
        return mapped[purpose]
    if index == 0:
        return "establish"

    # Timing seeds often call every middle beat "develop".  The storyboard is
    # deliberately more opinionated: a scene needs a new point of view and a
    # complication, not a longer run of the same explanatory coverage.
    if count == 2:
        return "complication"
    if count == 3:
        return "perspective_shift" if index == 1 else "complication"
    if count == 4:
        return ("escalate", "perspective_shift", "complication")[index - 1]

    if index + 1 == count:
        return "bridge"
    if index + 2 == count:
        return "complication"
    if index == max(2, (count - 1) // 2):
        return "perspective_shift"
    return "escalate"


def _visual_role(clip: Clip, *, function: str) -> str:
    """Provide a semantic seed role; the visual director owns the final scene role choices."""
    purpose = (clip.visual_purpose or str(clip.metadata.get("visual_purpose") or "")).lower()
    subject = " ".join(
        str(value or "")
        for value in (clip.visual_brief, clip.metadata.get("visual_moment"), clip.narration)
    ).lower()
    if clip.kind == "graphic":
        return "explanatory_graphic"
    if function == "bridge" or purpose == "hold":
        return "bridge"
    if function in {"consequence", "payoff"}:
        return "consequence"
    if purpose in {"evidence", "question"}:
        return "proof_object"
    if any(term in subject for term in ("letter", "record", "file", "testimony", "document")):
        return "archival_record"
    if any(term in subject for term in ("map", "route", "coast", "island", "city", "landscape")):
        return "environment"
    if clip.character_ids or any(
        term in subject
        for term in (
            "person",
            "operator",
            "family",
            "official",
            "accused",
            " stands",
            " moves",
            " watches",
            " reports",
        )
    ):
        return "human_action"
    if function == "establish":
        return "environment"
    return "proof_object" if _source_ids(clip) else "environment"


def _narrative_claim(clip: Clip, function: str) -> str:
    text = _text(clip.visual_brief) or _text(clip.metadata.get("visual_moment")) or _text(clip.narration)
    return text or f"Make the scene's {function.replace('_', ' ')} visible."


def _evidence_focus(clip: Clip, role: str) -> str:
    source_ids = _source_ids(clip)
    if source_ids:
        return f"source-bound {role.replace('_', ' ')}: {', '.join(source_ids[:3])}"
    return f"story-safe {role.replace('_', ' ')}"


def _camera_pattern(index: int) -> tuple[str, str, str]:
    patterns = (
        ("wide", "eye level", "establish geography with a clear subject relationship"),
        ("medium", "three-quarter", "move closer to the pressure or action"),
        ("close", "over shoulder", "shift the viewer into an observing point of view"),
        ("detail", "high angle", "isolate a concrete signal or evidence object"),
        ("wide", "low angle", "reframe the consequence in the wider system"),
    )
    return patterns[index % len(patterns)]


def _transition(function: str, *, index: int) -> str:
    if index == 0:
        return "scene_establish"
    if function in {"perspective_shift", "complication"}:
        return "perspective_cut"
    if function == "evidence_reveal":
        return "match_cut"
    if function == "bridge":
        return "hold"
    return "cut"


def _motion(function: str, *, index: int, count: int) -> str:
    if function == "establish":
        return "slow_push"
    if function in {"perspective_shift", "complication"}:
        return "gentle_reveal"
    if function == "evidence_reveal":
        return "documentary_scan"
    if function == "bridge" or index + 1 == count:
        return "static_hold"
    return "slow_pull" if index % 2 else "slow_push"


def _evidence_class(clip: Clip, *, mode: str) -> str:
    if mode == "narrative":
        return "metaphorical_visual" if not _source_ids(clip) else "faithful_reconstruction"
    if clip.kind == "graphic":
        return "explanatory_graphic"
    if _source_ids(clip):
        return "faithful_reconstruction"
    return "metaphorical_visual"


def _subject(clip: Clip, scene: ScenePlan) -> str:
    return (
        _text(clip.visual_brief)
        or _text(clip.metadata.get("visual_moment"))
        or _text(clip.narration)
        or scene.title
    )


def _action(clip: Clip, function: str) -> str:
    narration = _text(clip.narration) or "the story advances"
    return f"{function.replace('_', ' ')}: {narration}"


def _anchors(scene: ScenePlan, clip: Clip) -> tuple[str, ...]:
    anchors = [f"location:{_text(scene.metadata.get('location_id')) or scene.scene_id}"]
    anchors.extend(f"character:{item}" for item in clip.character_ids)
    for value in (clip.metadata.get("visual_anchor"), clip.metadata.get("visual_moment")):
        text = _text(value)
        if text:
            anchors.append(f"motif:{text[:80]}")
            break
    return tuple(dict.fromkeys(anchors))


def _required_change(previous: ShotCard | None, function: str) -> tuple[str, ...]:
    if previous is None:
        return ("subject", "framing")
    if function in {"perspective_shift", "complication"}:
        return ("viewpoint", "framing", "composition")
    if function == "evidence_reveal":
        return ("subject", "evidence", "framing")
    return ("action", "framing")


def _changed_dimensions(previous: ShotCard, current: ShotCard) -> int:
    pairs = {
        "subject": (previous.subject, current.subject),
        "action": (previous.action, current.action),
        "framing": (previous.shot_size, current.shot_size),
        "viewpoint": (previous.camera_angle, current.camera_angle),
        "setting": (previous.location_id, current.location_id),
        "evidence": (previous.evidence_class, current.evidence_class),
        "composition": (previous.composition, current.composition),
        "motion": (previous.motion_treatment, current.motion_treatment),
    }
    return sum(left != right for left, right in pairs.values())


def _is_hold(card: ShotCard) -> bool:
    return card.transition_in == "hold" or card.story_function == "bridge"


def _source_ids(clip: Clip) -> tuple[str, ...]:
    return tuple(str(value) for value in (*tuple(clip.metadata.get("source_ids") or ()), *tuple(clip.metadata.get("claim_ids") or ())))


def _text(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _strings(value: object) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value.strip(),) if value.strip() else ()
    if isinstance(value, (list, tuple)):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return ()


def _positive_number(value: object, *, default: float) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
        return float(value)
    return default


def _positive_integer(value: object, *, default: int) -> int:
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return default
