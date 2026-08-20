from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Literal

from obify.pipeline.state import PipelineState


PIPELINE_STAGE_GRAPH_VERSION = 2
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
    return (
        state.visual_plan is not None
        and state.visual_plan.metadata.get("location_anchor_strategy") == "semantic-v2"
        and bool(state.visual_plan.shots)
        and state.assets is not None
        and any(
            request.metadata.get("stage") == "visual"
            for request in state.assets.requests
        )
    )


def _character_continuity_complete(state: PipelineState) -> bool:
    return (
        state.character_plan is not None
        and state.continuity is not None
        and "character_reference" in state.artifacts
        and "production_anchors" in state.artifacts
        and state.visual_plan is not None
        and all(
            anchor.status == "ready" and bool(anchor.path)
            for anchor in state.visual_plan.anchors.anchors
        )
    )


def _assets_complete(state: PipelineState) -> bool:
    if state.assets is None or state.asset_decisions is None:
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
        "character_continuity",
        "prepare",
        "Character Continuity",
        "creating balanced identity, look, location, and prop anchors",
        "generating canonical references and binding every required anchor",
        _character_continuity_complete,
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
