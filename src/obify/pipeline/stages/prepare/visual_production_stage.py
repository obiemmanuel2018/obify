"""Recoverable internal substeps for still-first visual production planning."""

from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
import json
from pathlib import Path
import re
from typing import Any

from obify.agents import AgentRegistry
from obify.domain import (
    AssetPlan,
    AssetRequest,
    EpisodeVisualBible,
    ProductionAnchor,
    ProductionAnchorPlan,
    SceneVisualPlan,
    ShotCard,
    VisualPlan,
)
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState
from obify.pipeline.stages.prepare.visual_stage import VisualStage


class VisualProductionError(ValueError):
    """Raised before asset generation when visual production contracts are incomplete."""


LOCATION_ANCHOR_STRATEGY = "semantic-v2"


@dataclass(frozen=True)
class VisualBibleStage:
    """Compile episode-wide visual rules from the channel identity and story."""

    agents: AgentRegistry | None = None
    name: str = "visual_bible"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        _require_visual_director_when_enabled(context, self.agents)
        fingerprint = _fingerprint(
            {
                "visual_identity": context.settings.get("visual_identity"),
                "output_spec": context.settings.get("output_spec"),
                "episode": state.episode,
                "brief": state.production_brief,
                "scenes": state.scenes,
            }
        )
        current = state.visual_plan
        if (
            current is not None
            and current.bible is not None
            and current.bible.metadata.get("input_fingerprint") == fingerprint
        ):
            return state

        identity = _mapping(context.settings.get("visual_identity"))
        art = _mapping(identity.get("art_direction"))
        rules = _mapping(identity.get("channel_rules"))
        avoid = _strings(rules.get("avoid"))
        bible = EpisodeVisualBible(
            medium=_required_text(art.get("medium"), "editorial documentary stills"),
            palette=_required_text(art.get("palette"), "cohesive restrained channel palette"),
            lighting=_required_text(art.get("lighting"), "motivated scene lighting"),
            camera_language=_required_text(
                art.get("camera_language"),
                "establish geography, move to human-scale coverage, then isolate decisive details",
            ),
            composition_rules=tuple(
                item
                for item in (
                    _required_text(art.get("composition"), "one clear hero subject per frame"),
                    "preserve screen direction and visual hierarchy inside each scene",
                    "vary scale or angle when the narrative job changes",
                )
                if item
            ),
            edit_rhythm="purposeful wide-to-medium-to-detail progression paced to narration",
            evidence_treatment="show inspectable evidence objects without inventing readable claims",
            text_treatment=(
                "avoid generated readable text"
                if rules.get("no_readable_text") is True
                else "use only short, legible, source-grounded labels when required"
            ),
            prohibited_styles=avoid,
            recurring_location_ids=_bible_location_ids(state),
            recurring_prop_ids=_bible_prop_ids(state),
            metadata={
                "input_fingerprint": fingerprint,
                "source": "visual_identity",
                "strict": True,
            },
        )
        updated = state.with_visual_plan(
            VisualPlan(
                bible=bible,
                metadata={"stage": self.name, "input_fingerprint": fingerprint},
            )
        )
        return _invalidate_after_visual_change(updated, clear_visual_requests=True)


@dataclass(frozen=True)
class SceneVisualPlanningStage:
    """Create one visual objective and progression plan per story scene."""

    name: str = "scene_visual_planning"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        plan = state.visual_plan
        if plan is None or plan.bible is None:
            raise VisualProductionError("episode visual bible is required before scene planning")
        fingerprint = _fingerprint(
            {"bible": plan.bible, "scenes": state.scenes, "clips": state.clips}
        )
        if (
            plan.scenes
            and plan.metadata.get("scene_input_fingerprint") == fingerprint
            and plan.metadata.get("location_anchor_strategy") == LOCATION_ANCHOR_STRATEGY
        ):
            return state

        clips_by_scene = _clips_by_scene(state)
        location_ids = {
            scene.scene_id: _semantic_location_id(
                scene,
                clips_by_scene.get(scene.scene_id, ()),
            )
            for scene in state.scenes
        }
        location_counts = {
            location_id: tuple(location_ids.values()).count(location_id)
            for location_id in set(location_ids.values())
            if location_id is not None
        }
        scene_plans: list[SceneVisualPlan] = []
        for index, scene in enumerate(state.scenes):
            clips = clips_by_scene.get(scene.scene_id, ())
            progression = tuple(
                _required_text(
                    clip.visual_brief or clip.metadata.get("visual_moment"),
                    clip.narration or scene.title,
                )
                for clip in clips
            ) or (scene.title,)
            semantic_location_id = location_ids[scene.scene_id]
            location_id = semantic_location_id or "unanchored-context"
            look_ids = tuple(
                dict.fromkeys(
                    str(member.get("look_id")).strip()
                    for clip in clips
                    for member in _cast_members(clip.metadata)
                    if member.get("look_id")
                )
            )
            location_anchor_required = (
                scene.metadata.get("story_critical_location") is True
                or scene.metadata.get("recurring_location") is True
                or (
                    semantic_location_id is not None
                    and location_counts.get(semantic_location_id, 0) > 1
                )
            )
            scene_plans.append(
                SceneVisualPlan(
                    scene_id=scene.scene_id,
                    objective=_required_text(
                        scene.metadata.get("visual_objective"),
                        f"Make the viewer understand and feel the {scene.role} turn: {scene.title}",
                    ),
                    mood=_required_text(
                        scene.metadata.get("mood"),
                        state.episode.tone if state.episode is not None else "focused",
                    ),
                    location_id=location_id,
                    time_context=_required_text(
                        scene.metadata.get("time_context") or scene.metadata.get("time_of_day"),
                        "story-consistent time",
                    ),
                    visual_progression=progression,
                    transition_in="opening reveal"
                    if index == 0
                    else "motivated cut from prior scene",
                    transition_out=(
                        "final visual landing"
                        if index == len(state.scenes) - 1
                        else "visual bridge into the next story turn"
                    ),
                    character_look_ids=look_ids,
                    required_anchor_ids=(
                        (f"location-{location_id}",) if location_anchor_required else ()
                    ),
                    metadata={
                        "clip_count": len(clips),
                        "location_anchor_required": location_anchor_required,
                        "location_context": _location_context(scene, clips),
                        "location_source": (
                            "explicit"
                            if scene.metadata.get("location_id") or scene.metadata.get("setting")
                            else "semantic"
                            if semantic_location_id is not None
                            else "unanchored"
                        ),
                    },
                )
            )
        if len(scene_plans) != len(state.scenes):
            raise VisualProductionError("every scene must have exactly one scene visual plan")
        updated_plan = replace(
            plan,
            scenes=tuple(scene_plans),
            shots=(),
            anchors=ProductionAnchorPlan(),
            metadata={
                **plan.metadata,
                "stage": self.name,
                "scene_input_fingerprint": fingerprint,
                "location_anchor_strategy": LOCATION_ANCHOR_STRATEGY,
            },
        )
        updated = state.with_visual_plan(updated_plan)
        return _invalidate_after_visual_change(updated, clear_visual_requests=True)


@dataclass(frozen=True)
class ShotCardPlanningStage:
    """Use the existing visual director to produce one typed card per timed clip."""

    agents: AgentRegistry | None = None
    name: str = "shot_card_planning"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        plan = state.visual_plan
        if plan is None or plan.bible is None or not plan.scenes:
            raise VisualProductionError("visual bible and scene visual plans are required")
        if state.clips is None or not state.clips.clips:
            raise VisualProductionError("timed clips are required before shot-card planning")

        fingerprint = _fingerprint(
            {"bible": plan.bible, "scenes": plan.scenes, "clips": state.clips}
        )
        if plan.shots and plan.metadata.get("shot_input_fingerprint") == fingerprint:
            return state

        without_old_requests = _without_visual_requests(state)
        directed = VisualStage(agents=self.agents).run(context, without_old_requests)
        requests = _visual_requests(directed)
        request_by_clip = {
            str(request.metadata.get("clip_id") or request.beat_id): request for request in requests
        }
        scene_plan_by_id = {item.scene_id: item for item in plan.scenes}
        sizes = ("wide", "medium", "close detail", "over-shoulder")
        angles = ("eye level", "three-quarter", "low emphasis", "high context")
        transitions = ("cut", "match cut", "detail cut", "motivated reveal")
        shots: list[ShotCard] = []
        for index, clip in enumerate(state.clips.clips):
            request = request_by_clip.get(clip.clip_id)
            if request is None:
                raise VisualProductionError(f"{clip.clip_id} has no visual director request")
            scene_plan = scene_plan_by_id.get(clip.scene_id)
            if scene_plan is None:
                raise VisualProductionError(
                    f"{clip.clip_id} references unknown scene {clip.scene_id}"
                )
            metadata = request.metadata
            characters = _strings(
                metadata.get("visible_character_ids")
                or metadata.get("character_ids")
                or clip.character_ids
            )
            cast = _cast_members(metadata)
            identity_characters = _identity_anchor_character_ids(characters, cast)
            looks = tuple(
                dict.fromkeys(
                    str(member.get("look_id")).strip()
                    for member in cast
                    if member.get("look_id")
                    if _cast_member_uses_identity_anchor(member)
                )
            )
            props = _strings(
                metadata.get("prop_ids")
                or metadata.get("hero_prop_ids")
                or metadata.get("evidence_object_ids")
            )
            source_ids = _strings(metadata.get("source_ids") or clip.metadata.get("source_ids"))
            purpose = _required_text(
                metadata.get("clip_purpose")
                or metadata.get("visual_beat_reason")
                or metadata.get("visual_beat_role"),
                "advance the narration with a distinct visual beat",
            )
            subject = _required_text(
                metadata.get("visual_moment") or clip.visual_brief,
                request.prompt,
            )
            action = _required_text(
                metadata.get("action") or metadata.get("visual_beat_reason") or clip.motion_style,
                "hold a clear story-relevant action or state",
            )
            required_anchor_ids = tuple(
                dict.fromkeys(
                    (
                        *(f"character-{item}-portrait" for item in identity_characters),
                        *(f"look-{item}" for item in looks),
                        *scene_plan.required_anchor_ids,
                        *(f"prop-{item}" for item in props),
                    )
                )
            )
            action_name = str(metadata.get("visual_director_asset_action") or "generate")
            if action_name not in {"generate", "reuse_existing", "import"}:
                raise VisualProductionError(
                    f"{clip.clip_id} has unsupported generation action {action_name!r}"
                )
            shots.append(
                ShotCard(
                    shot_id=f"shot-{index + 1:03d}",
                    clip_id=clip.clip_id,
                    scene_id=clip.scene_id,
                    start_sec=round(float(clip.start_sec), 3),
                    end_sec=round(float(clip.end_sec), 3),
                    purpose=purpose,
                    subject=subject,
                    action=action,
                    shot_size=sizes[index % len(sizes)],
                    camera_angle=angles[index % len(angles)],
                    composition=_required_text(
                        _mapping(metadata.get("visual_language")).get("composition"),
                        "one hero subject with clear foreground and background separation",
                    ),
                    transition=transitions[index % len(transitions)],
                    motion_treatment=_required_text(
                        clip.motion_style,
                        "restrained still hold or subtle push when motion is enabled",
                    ),
                    prompt=_required_text(request.prompt, subject),
                    negative_constraints=plan.bible.prohibited_styles,
                    character_ids=characters,
                    look_ids=looks,
                    location_id=scene_plan.location_id,
                    prop_ids=props,
                    required_anchor_ids=required_anchor_ids,
                    source_ids=source_ids,
                    generation_action=action_name,
                    source_path=metadata.get("source_path"),
                    metadata={
                        "request_id": request.request_id,
                        "cast": _json_native(list(cast)),
                        "script_segment_id": request.script_segment_id,
                        "style_tags": list(request.style_tags),
                    },
                )
            )

        anchors = _planned_anchors(tuple(shots), plan.scenes, bible=plan.bible)
        updated_plan = replace(
            plan,
            shots=tuple(shots),
            anchors=ProductionAnchorPlan(
                anchors=anchors,
                metadata={"strategy": "balanced", "anchor_count": len(anchors)},
            ),
            metadata={
                **plan.metadata,
                "stage": self.name,
                "shot_input_fingerprint": fingerprint,
            },
        )
        updated = directed.with_visual_plan(updated_plan)
        _validate_visual_plan(context, updated)
        _write_visual_plan_markdown(context, updated_plan)
        return updated


@dataclass(frozen=True)
class VisualRequestStage:
    """Validate shot cards and stamp their production contract onto asset requests."""

    name: str = "visual_requests"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        _validate_visual_plan(context, state)
        if state.assets is None or state.visual_plan is None:
            raise VisualProductionError("visual requests and visual plan are required")
        requests_by_clip = {
            str(request.metadata.get("clip_id") or request.beat_id): request
            for request in _visual_requests(state)
        }
        updated_requests: list[AssetRequest] = []
        shot_by_clip = {shot.clip_id: shot for shot in state.visual_plan.shots}
        for request in state.assets.requests:
            if request.metadata.get("stage") != "visual":
                updated_requests.append(request)
                continue
            clip_id = str(request.metadata.get("clip_id") or request.beat_id)
            shot = shot_by_clip[clip_id]
            updated_requests.append(
                replace(
                    request,
                    prompt=shot.prompt,
                    duration_sec=shot.duration_sec,
                    metadata={
                        **request.metadata,
                        "shot_id": shot.shot_id,
                        "shot_purpose": shot.purpose,
                        "shot_subject": shot.subject,
                        "shot_action": shot.action,
                        "shot_size": shot.shot_size,
                        "camera_angle": shot.camera_angle,
                        "composition": shot.composition,
                        "transition": shot.transition,
                        "motion_treatment": shot.motion_treatment,
                        "location_id": shot.location_id,
                        "look_ids": shot.look_ids,
                        "prop_ids": shot.prop_ids,
                        "planned_anchor_ids": shot.required_anchor_ids,
                        "source_ids": shot.source_ids,
                    },
                )
            )
        if set(requests_by_clip) != set(shot_by_clip):
            raise VisualProductionError("shot cards and visual requests must cover identical clips")
        plan = AssetPlan(
            requests=tuple(updated_requests),
            assets=state.assets.assets,
            metadata={
                **state.assets.metadata,
                "visual_plan_schema": state.visual_plan.schema_version,
            },
        )
        _write_visual_plan_markdown(context, state.visual_plan)
        return state.with_assets(plan)


def _bible_location_ids(state: PipelineState) -> tuple[str, ...]:
    locations: list[tuple[str, bool]] = []
    clip_counts = {
        scene.scene_id: sum(
            1
            for clip in (state.clips.clips if state.clips is not None else ())
            if clip.scene_id == scene.scene_id
        )
        for scene in state.scenes
    }
    for scene in state.scenes:
        location_id = _slug(
            scene.metadata.get("location_id")
            or scene.metadata.get("setting")
            or f"{scene.scene_id}-location"
        )
        critical = (
            scene.metadata.get("story_critical_location") is True
            or scene.metadata.get("recurring_location") is True
            or clip_counts.get(scene.scene_id, 0) > 1
        )
        locations.append((location_id, critical))
    counts = {
        item: sum(1 for candidate, _ in locations if candidate == item) for item, _ in locations
    }
    return tuple(
        dict.fromkeys(item for item, critical in locations if critical or counts.get(item, 0) > 1)
    )


def _bible_prop_ids(state: PipelineState) -> tuple[str, ...]:
    hero_or_evidence: list[str] = []
    general: list[str] = []
    for clip in state.clips.clips if state.clips is not None else ():
        metadata = _mapping(clip.metadata)
        hero_or_evidence.extend(_strings(metadata.get("hero_prop_ids")))
        hero_or_evidence.extend(_strings(metadata.get("evidence_object_ids")))
        general.extend(_strings(metadata.get("prop_ids")))
    counts = {item: general.count(item) for item in set(general)}
    return tuple(
        dict.fromkeys((*hero_or_evidence, *(item for item in general if counts.get(item, 0) > 1)))
    )


def _planned_anchors(
    shots: tuple[ShotCard, ...],
    scenes: tuple[SceneVisualPlan, ...],
    *,
    bible: EpisodeVisualBible,
) -> tuple[ProductionAnchor, ...]:
    usage: dict[str, list[str]] = {}
    for shot in shots:
        for anchor_id in shot.required_anchor_ids:
            usage.setdefault(anchor_id, []).append(shot.shot_id)
    anchors: list[ProductionAnchor] = []
    character_counts: dict[str, int] = {}
    for shot in shots:
        identity_characters = _identity_anchor_character_ids(
            shot.character_ids,
            _cast_members(shot.metadata),
        )
        for character_id in identity_characters:
            character_counts[character_id] = character_counts.get(character_id, 0) + 1
    high_lock_characters = {
        str(member.get("entity_id") or member.get("character_id")).strip()
        for shot in shots
        for member in _cast_members(shot.metadata)
        if _cast_member_uses_identity_anchor(member)
        if str(member.get("prominence") or "").casefold() == "primary"
        and str(member.get("continuity_mode") or "").casefold() in {"required", "high", "locked"}
    }
    for character_id, count in sorted(character_counts.items()):
        styles = (
            ("portrait", "three-quarter", "full-body")
            if count >= 2 or character_id in high_lock_characters
            else (
                "portrait",
                "three-quarter",
            )
        )
        for style in styles:
            anchor_id = f"character-{character_id}-{style}"
            anchors.append(
                ProductionAnchor(
                    anchor_id=anchor_id,
                    kind="character",
                    subject_id=character_id,
                    prompt=f"Canonical {style} identity reference for {character_id}.",
                    dependency_ids=(
                        () if style == "portrait" else (f"character-{character_id}-portrait",)
                    ),
                    required_by_shot_ids=tuple(usage.get(f"character-{character_id}-portrait", ())),
                    metadata={"reference_style": style, "balanced_pack": True},
                )
            )
    look_owners: dict[str, str] = {}
    for shot in shots:
        for member in _cast_members(shot.metadata):
            if not _cast_member_uses_identity_anchor(member):
                continue
            look_id = str(member.get("look_id") or "").strip()
            owner = str(member.get("entity_id") or member.get("character_id") or "").strip()
            if look_id and owner:
                look_owners.setdefault(look_id, owner)
    for look_id in sorted({item for shot in shots for item in shot.look_ids}):
        owner = look_owners.get(look_id)
        dependency = (f"character-{owner}-portrait",) if owner else ()
        anchor_id = f"look-{look_id}"
        anchors.append(
            ProductionAnchor(
                anchor_id=anchor_id,
                kind="look",
                subject_id=look_id,
                prompt=f"Canonical wardrobe and mutable appearance reference for look {look_id}.",
                dependency_ids=dependency,
                required_by_shot_ids=tuple(usage.get(anchor_id, ())),
                metadata={"character_id": owner} if owner else {},
            )
        )
    scenes_by_location: dict[str, list[SceneVisualPlan]] = {}
    for scene in scenes:
        anchor_id = f"location-{scene.location_id}"
        if anchor_id in usage:
            scenes_by_location.setdefault(scene.location_id, []).append(scene)
    for location_id, location_scenes in sorted(scenes_by_location.items()):
        anchor_id = f"location-{location_id}"
        anchors.append(
            ProductionAnchor(
                anchor_id=anchor_id,
                kind="location",
                subject_id=location_id,
                prompt=_location_anchor_prompt(
                    location_id,
                    tuple(location_scenes),
                    bible=bible,
                ),
                required_by_shot_ids=tuple(usage.get(anchor_id, ())),
                metadata={
                    "scene_ids": [scene.scene_id for scene in location_scenes],
                    "semantic_location": True,
                    "visual_identity_bound": True,
                },
            )
        )
    for prop_id in sorted({item for shot in shots for item in shot.prop_ids}):
        anchor_id = f"prop-{prop_id}"
        anchors.append(
            ProductionAnchor(
                anchor_id=anchor_id,
                kind="prop",
                subject_id=prop_id,
                prompt=f"Canonical isolated hero-object reference for {prop_id}.",
                required_by_shot_ids=tuple(usage.get(anchor_id, ())),
            )
        )
    return tuple(anchors)


def _semantic_location_id(scene: Any, clips: tuple[Any, ...]) -> str | None:
    explicit = scene.metadata.get("location_id") or scene.metadata.get("setting")
    if isinstance(explicit, str) and explicit.strip():
        return _slug(explicit)
    text = " ".join(
        str(value or "")
        for value in (
            scene.title,
            scene.narration,
            *(clip.visual_brief for clip in clips),
            *(clip.metadata.get("visual_moment") for clip in clips),
        )
    ).casefold()
    if any(
        term in text
        for term in (
            "aftercare",
            "recovery shelter",
            "recovery area",
            "patient lying on a hide",
            "patient is visible inside, resting",
        )
    ):
        return "recovery-shelter"
    if "shelter" in text and any(
        term in text
        for term in (
            "healer",
            "flint",
            "scraping",
            "patient is awake",
            "procedure",
            "tool",
        )
    ):
        return "treatment-shelter"
    if any(
        term in text
        for term in (
            "burial site",
            "burial pit",
            "burial context",
            "grave site",
            "graveside",
            "shallow grave",
        )
    ):
        return "burial-site"
    if any(
        term in text
        for term in (
            "riverside settlement",
            "river settlement",
            "river village",
            "river valley",
            "riverbank",
            "river bank",
            "riverside",
            "near a river",
        )
    ):
        return "riverside-settlement"
    patterns = (
        ("rock-shelter", ("rock shelter", "stone shelter", "cave interior", "cave mouth")),
        ("prehistoric-settlement", ("neolithic settlement", "prehistoric settlement")),
        ("woodland", ("woodland", "forest clearing", "forest path")),
        ("museum-archive", ("museum archive", "museum storage", "archive room")),
        ("laboratory", ("laboratory", "forensic lab", "research lab")),
    )
    return next(
        (location_id for location_id, terms in patterns if any(term in text for term in terms)),
        None,
    )


def _location_context(scene: Any, clips: tuple[Any, ...]) -> str:
    candidates = tuple(
        dict.fromkeys(
            str(value).strip()
            for value in (
                *(clip.visual_brief for clip in clips),
                *(clip.metadata.get("visual_moment") for clip in clips),
                scene.narration,
            )
            if isinstance(value, str) and value.strip()
        )
    )
    return " ".join(candidates[:3])[:1600]


def _location_anchor_prompt(
    location_id: str,
    scenes: tuple[SceneVisualPlan, ...],
    *,
    bible: EpisodeVisualBible,
) -> str:
    contexts = tuple(
        str(scene.metadata.get("location_context") or "").strip()
        for scene in scenes
        if str(scene.metadata.get("location_context") or "").strip()
    )
    moods = tuple(dict.fromkeys(scene.mood for scene in scenes if scene.mood))
    times = tuple(dict.fromkeys(scene.time_context for scene in scenes if scene.time_context))
    return " ".join(
        (
            f"Canonical reusable illustrated environment reference for {location_id}.",
            f"Story-grounded location context: {' '.join(contexts)}",
            f"Scene mood: {', '.join(moods)}. Time context: {', '.join(times)}.",
            f"Channel medium and style: {bible.medium}",
            f"Channel palette: {bible.palette}",
            f"Channel lighting: {bible.lighting}",
            f"Composition: {' '.join(bible.composition_rules)}",
            f"Text rule: {bible.text_treatment}.",
            "Create one clean establishing environment with stable geography, architecture, "
            "materials, paths, and landmarks for reuse across shots. Do not create a location "
            "reference board, map, contact sheet, production slate, caption, label, or overlay.",
            "No modern infrastructure, clothing, tools, signage, or technology unless explicitly "
            "required by the story context.",
            "Do not use photorealism, realistic actor photography, or live-action production "
            "design. The result must visibly follow the channel's illustrated medium.",
            f"Prohibited styles and content: {', '.join(bible.prohibited_styles)}.",
        )
    )


def _validate_visual_plan(context: PipelineContext, state: PipelineState) -> None:
    plan = state.visual_plan
    if plan is None or plan.bible is None:
        raise VisualProductionError("visual plan and episode bible are required")
    if state.clips is None:
        raise VisualProductionError("clip plan is required")
    clips = state.clips.clips
    shots = plan.shots
    clip_ids = tuple(clip.clip_id for clip in clips)
    shot_clip_ids = tuple(shot.clip_id for shot in shots)
    if len(set(shot_clip_ids)) != len(shot_clip_ids):
        raise VisualProductionError("duplicate shot cards are not allowed")
    if set(clip_ids) != set(shot_clip_ids):
        missing = sorted(set(clip_ids) - set(shot_clip_ids))
        extra = sorted(set(shot_clip_ids) - set(clip_ids))
        raise VisualProductionError(f"shot-card coverage mismatch; missing={missing} extra={extra}")
    clip_by_id = {clip.clip_id: clip for clip in clips}
    known_scenes = {scene.scene_id for scene in state.scenes}
    anchor_ids = {anchor.anchor_id for anchor in plan.anchors.anchors}
    for shot in shots:
        clip = clip_by_id[shot.clip_id]
        if shot.scene_id != clip.scene_id or shot.scene_id not in known_scenes:
            raise VisualProductionError(f"{shot.clip_id} has invalid scene binding")
        if round(shot.start_sec, 3) != round(clip.start_sec, 3) or round(shot.end_sec, 3) != round(
            clip.end_sec, 3
        ):
            raise VisualProductionError(f"{shot.clip_id} timing differs from the clip plan")
        required_text = (
            shot.purpose,
            shot.subject,
            shot.action,
            shot.shot_size,
            shot.camera_angle,
            shot.composition,
            shot.transition,
            shot.prompt,
        )
        if any(not str(value).strip() for value in required_text):
            raise VisualProductionError(f"{shot.clip_id} has an incomplete production card")
        unknown_anchors = set(shot.required_anchor_ids) - anchor_ids
        if unknown_anchors:
            raise VisualProductionError(
                f"{shot.clip_id} references unknown anchors {sorted(unknown_anchors)}"
            )
        clip_source_ids = set(_strings(_mapping(clip.metadata).get("source_ids")))
        missing_sources = clip_source_ids - set(shot.source_ids)
        if missing_sources:
            raise VisualProductionError(
                f"{shot.clip_id} loses required evidence/source IDs {sorted(missing_sources)}"
            )
    for index in range(max(0, len(shots) - 2)):
        window = shots[index : index + 3]
        signature = {(item.subject.casefold(), item.shot_size.casefold()) for item in window}
        if len(signature) == 1:
            raise VisualProductionError(
                f"{window[0].clip_id} begins three repetitive subject/framing choices"
            )
    scene_ids = {item.scene_id for item in plan.scenes}
    if scene_ids != known_scenes:
        raise VisualProductionError("scene visual plans must cover every scene exactly once")
    for scene in plan.scenes:
        if not scene.visual_progression or not scene.transition_in or not scene.transition_out:
            raise VisualProductionError(f"{scene.scene_id} lacks progression or transition intent")
    capacity = _reference_capacity(context.settings)
    if capacity is not None:
        for shot in shots:
            if len(shot.required_anchor_ids) > capacity:
                raise VisualProductionError(
                    f"{shot.clip_id} requires {len(shot.required_anchor_ids)} references but the "
                    f"image provider allows {capacity}; split or reframe the shot"
                )


def _reference_capacity(settings: dict[str, Any]) -> int | None:
    generation = _mapping(settings.get("generation"))
    image = _mapping(generation.get("image"))
    value = image.get("max_reference_images")
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return None


def _require_visual_director_when_enabled(
    context: PipelineContext, agents: AgentRegistry | None
) -> None:
    config = _mapping(context.settings.get("agents"))
    if config.get("enabled") is not True:
        return
    if agents is None or agents.get("visual_director") is None:
        raise VisualProductionError(
            "agents.enabled is true but visual_director is not configured; "
            "visual production stops before asset generation"
        )


def _without_visual_requests(state: PipelineState) -> PipelineState:
    if state.assets is None:
        return state
    return state.with_assets(
        AssetPlan(
            requests=tuple(
                request
                for request in state.assets.requests
                if request.metadata.get("stage") != "visual"
            ),
            assets=tuple(
                asset for asset in state.assets.assets if asset.metadata.get("stage") != "visual"
            ),
            metadata=state.assets.metadata,
        )
    )


def _invalidate_after_visual_change(
    state: PipelineState, *, clear_visual_requests: bool
) -> PipelineState:
    current = _without_visual_requests(state) if clear_visual_requests else state
    return replace(
        current,
        asset_decisions=None,
        character_plan=None,
        continuity=None,
        motion=None,
        render=None,
        assembly=None,
        review=None,
        approval=None,
    )


def _visual_requests(state: PipelineState) -> tuple[AssetRequest, ...]:
    if state.assets is None:
        return ()
    return tuple(
        request for request in state.assets.requests if request.metadata.get("stage") == "visual"
    )


def _clips_by_scene(state: PipelineState) -> dict[str, tuple[Any, ...]]:
    grouped: dict[str, list[Any]] = {}
    for clip in state.clips.clips if state.clips is not None else ():
        grouped.setdefault(clip.scene_id, []).append(clip)
    return {key: tuple(value) for key, value in grouped.items()}


def _cast_members(metadata: dict[str, Any]) -> tuple[dict[str, Any], ...]:
    raw = metadata.get("cast") or metadata.get("visual_director_cast") or ()
    return (
        tuple(item for item in raw if isinstance(item, dict))
        if isinstance(raw, (list, tuple))
        else ()
    )


def _identity_anchor_character_ids(
    character_ids: tuple[str, ...],
    cast: tuple[dict[str, Any], ...],
) -> tuple[str, ...]:
    cast_by_id = {
        str(member.get("entity_id") or member.get("character_id") or "").strip(): member
        for member in cast
    }
    return tuple(
        character_id
        for character_id in character_ids
        if not (member := cast_by_id.get(character_id)) or _cast_member_uses_identity_anchor(member)
    )


def _cast_member_uses_identity_anchor(member: dict[str, Any]) -> bool:
    entity_type = str(member.get("entity_type") or "").strip().casefold()
    return entity_type not in {"anonymous_ensemble", "generic_extra"}


def _json_native(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _json_native(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_native(item) for item in value]
    return value


def _mapping(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _strings(value: object) -> tuple[str, ...]:
    if isinstance(value, str):
        value = (value,)
    if not isinstance(value, (list, tuple, set)):
        return ()
    return tuple(dict.fromkeys(str(item).strip() for item in value if str(item).strip()))


def _required_text(value: object, fallback: object) -> str:
    text = str(value or "").strip()
    return text or str(fallback or "").strip()


def _slug(value: object) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(value or "").casefold()).strip("-")
    return slug or "unspecified-location"


def _fingerprint(value: object) -> str:
    payload = json.dumps(value, default=str, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _write_visual_plan_markdown(context: PipelineContext, plan: VisualPlan) -> None:
    bible = plan.bible
    if bible is None:
        return
    lines = [
        "# Episode Visual Plan",
        "",
        "## Visual Bible",
        "",
        f"- Medium: {bible.medium}",
        f"- Palette: {bible.palette}",
        f"- Lighting: {bible.lighting}",
        f"- Camera language: {bible.camera_language}",
        f"- Edit rhythm: {bible.edit_rhythm}",
        "",
        "## Scenes",
        "",
    ]
    for scene in plan.scenes:
        lines.extend(
            (
                f"### {scene.scene_id}",
                "",
                f"- Objective: {scene.objective}",
                f"- Mood/location: {scene.mood} / {scene.location_id}",
                f"- Transition: {scene.transition_in} → {scene.transition_out}",
                "",
            )
        )
    lines.extend(("## Shot Cards", ""))
    for shot in plan.shots:
        lines.extend(
            (
                f"### {shot.shot_id} — {shot.clip_id}",
                "",
                f"- Purpose: {shot.purpose}",
                f"- Subject/action: {shot.subject} / {shot.action}",
                f"- Framing: {shot.shot_size}, {shot.camera_angle}",
                f"- Anchors: {', '.join(shot.required_anchor_ids) or 'none'}",
                "",
            )
        )
    path = Path(context.project.plans_dir) / "visual-plan.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
