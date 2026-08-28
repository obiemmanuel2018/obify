from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Literal

from obify.pipeline.contracts.state import PipelineState


PIPELINE_STAGE_GRAPH_VERSION = 5
PipelinePhase = Literal["plan", "prepare", "render", "review"]


@dataclass(frozen=True)
class ProductionStageSpec:
    """Canonical description of one creator-visible production milestone."""

    name: str
    phase: PipelinePhase
    title: str
    purpose: str
    idle_work: str
    complete: Callable[[PipelineState], bool]
    option_flags: tuple[str, ...] = ()


def _research_complete(state: PipelineState) -> bool:
    brief = state.production_brief
    return (
        brief is not None
        and not _contains_corrupt_text(brief.title, brief.premise, brief.hook, brief.story_arc)
        and (brief.research_need == "none" or state.research is not None)
    )


def _story_complete(state: PipelineState) -> bool:
    quality = state.artifacts.get("script_quality")
    artifact_status = quality.get("status") if isinstance(quality, dict) else None
    metadata_status = (
        state.script.metadata.get("script_quality_status") if state.script is not None else None
    )
    if "blocked" in {artifact_status, metadata_status}:
        return False
    return (
        state.retention is not None
        and state.editorial is not None
        and state.script is not None
        and state.sound_direction is not None
        and bool(state.scenes)
        and (
            "script_quality" in state.artifacts
            or bool(state.script.metadata.get("script_quality_status"))
        )
    )


def _contains_corrupt_text(*values: object) -> bool:
    markers = ("\ufeff", "ï»¿", "â€”", "â€™", "�")
    return any(
        isinstance(value, str) and any(marker in value for marker in markers)
        for value in values
    )


def _plan_validation_complete(state: PipelineState) -> bool:
    gate = state.artifacts.get("production_gate")
    return (
        state.publish_package is not None
        and "evidence_binder" in state.artifacts
        and "plan_quality" in state.artifacts
        and isinstance(gate, dict)
        and gate.get("ready") is True
    )


def _voiceover_complete(state: PipelineState) -> bool:
    return (
        state.voiceover_chunks is not None
        and state.timing is not None
        and state.timing.voiceover is not None
    )


def _timing_complete(state: PipelineState) -> bool:
    return (
        state.timing is not None
        and bool(state.timing.cues)
        and state.clips is not None
        and bool(state.clips.clips)
    )


def _visual_complete(state: PipelineState) -> bool:
    """Require the visual stage's explicit terminal handoff, never partial requests.

    The visual stage checkpoints each completed clip so an interrupted provider run can
    resume.  Those checkpoints are deliberately not a completed visual milestone:
    advancing to character or asset generation would turn a partial direction pass into
    paid production work.
    """
    if (
        state.visual_plan is None
        or state.visual_plan.metadata.get("flow") not in {
            "clip_prompt_asset",
            "storyboard_prompt_asset",
        }
        or state.assets is None
        or state.assets.metadata.get("visual_direction_status") != "completed"
        or state.clips is None
        or not state.clips.clips
    ):
        return False

    clip_ids = {clip.clip_id for clip in state.clips.clips}
    visual_requests = tuple(
        request for request in state.assets.requests if request.metadata.get("stage") == "visual"
    )
    request_clip_ids = {
        str(request.metadata.get("clip_id") or request.beat_id)
        for request in visual_requests
    }
    shot_clip_ids = {shot.clip_id for shot in state.visual_plan.shots}
    return (
        len(visual_requests) == len(clip_ids)
        and request_clip_ids == clip_ids
        and len(state.visual_plan.shots) == len(clip_ids)
        and shot_clip_ids == clip_ids
    )


def _characters_complete(state: PipelineState) -> bool:
    if state.characters is None:
        return False
    if state.assets is None:
        return not state.characters.profiles
    return all(
        len(request.reference_images) == len(request.character_ids)
        for request in state.assets.requests
        if request.purpose == "shot" and request.character_ids
    )


def _assets_complete(state: PipelineState) -> bool:
    if state.assets is None or state.asset_decisions is None:
        return False
    sound_source = state.sound_timeline.source if state.sound_timeline is not None else None
    sound_required = state.assets.metadata.get("sound_generation_required")
    if sound_source == "narration_only_fallback" and sound_required is not False:
        # Older caches did not persist whether audio generation was enabled. Treat their
        # narration-only fallback as incomplete once so the current sound policy can decide.
        return False
    if sound_required is True and (
        state.sound_timeline is None
        or sound_source.startswith("narration_only")
        or not int(state.assets.metadata.get("sound_request_count") or 0)
    ):
        return False
    request_ids = {request.request_id for request in state.assets.requests}
    decision_ids = {decision.request_id for decision in state.asset_decisions.decisions}
    resolved_ids = {asset.asset_id for asset in state.assets.assets}
    return request_ids.issubset(decision_ids) and request_ids.issubset(resolved_ids)


def _render_complete(state: PipelineState) -> bool:
    return state.render is not None and bool(state.render.jobs)


def _finalize_complete(state: PipelineState) -> bool:
    return (
        state.assembly is not None
        and "audio_mix_status" in state.assembly.metadata
        and (
            state.assembly.metadata.get("sound_quality_status") in {"approved", "fixed", "legacy"}
            or state.assembly.metadata.get("sound_timeline_mode") == "legacy"
        )
        and "subtitle_status" in state.assembly.metadata
    )


PRODUCTION_STAGE_SPECS: tuple[ProductionStageSpec, ...] = (
    ProductionStageSpec(
        "plan_foundation",
        "plan",
        "Plan Foundation",
        "shaping the production brief and source-grounded research",
        "loading strategy, deciding research need, and preparing evidence",
        _research_complete,
    ),
    ProductionStageSpec(
        "story",
        "plan",
        "Story",
        "building retention, editorial structure, script, and scenes",
        "writing and validating the episode story",
        _story_complete,
    ),
    ProductionStageSpec(
        "plan_validation",
        "plan",
        "Plan Validation",
        "checking evidence, readiness, packaging, and cost",
        "binding evidence and preparing the production decision",
        _plan_validation_complete,
    ),

    ProductionStageSpec(
        "voiceover",
        "prepare",
        "Voiceover",
        "directing and generating aligned narration",
        "preparing narration chunks and provider timing",
        _voiceover_complete,
    ),
    ProductionStageSpec(
        "timing",
        "prepare",
        "Timing",
        "aligning narration, scenes, and visual clips",
        "building concrete timing cues and clip boundaries",
        _timing_complete,
    ),
    ProductionStageSpec(
        "visual",
        "prepare",
        "Visual Direction",
        "building the episode bible, scene plans, and timed shot cards",
        "planning visual language, progression, framing, and production anchors",
        _visual_complete,
    ),
    ProductionStageSpec(
        "characters",
        "prepare",
        "Characters",
        "creating named character profiles and reference requests",
        "attaching one reusable reference image to each character-bearing shot",
        _characters_complete,
    ),
    ProductionStageSpec(
        "assets",
        "prepare",
        "Asset Production",
        "deciding, generating, and validating production media",
        "producing or loading media assets",
        _assets_complete,
    ),
    ProductionStageSpec(
        "render",
        "render",
        "Render",
        "rendering optional motion and final scene segments",
        "preparing render jobs and producing scene outputs",
        _render_complete,
        ("--execute-render",),
    ),
    ProductionStageSpec(
        "finalize",
        "render",
        "Finalize",
        "assembling picture, voiceover, audio, and captions",
        "building the final creator-review video",
        _finalize_complete,
        ("--require-rendered-assembly",),
    ),
    ProductionStageSpec(
        "review",
        "review",
        "Final Review",
        "checking deterministic publish readiness",
        "checking evidence, packaging, media integrity, and release gates",
        lambda state: state.review is not None,
    ),
)


PRODUCTION_STAGE_ORDER = tuple(spec.name for spec in PRODUCTION_STAGE_SPECS)
PRODUCTION_STAGE_BY_NAME = {spec.name: spec for spec in PRODUCTION_STAGE_SPECS}
def production_stage_spec(stage_name: str) -> ProductionStageSpec:
    try:
        return PRODUCTION_STAGE_BY_NAME[stage_name]
    except KeyError as exc:
        raise ValueError(f"Unsupported v2 production stage {stage_name!r}.") from exc


def stage_is_complete(state: PipelineState, stage_name: str) -> bool:
    return production_stage_spec(stage_name).complete(state)
