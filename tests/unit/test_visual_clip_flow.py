from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from obify.agents import AgentInput, AgentRegistry, AgentResult
from obify.domain import AssetPlan, AssetRequest, Clip, ClipPlan, EpisodePlan, ScenePlan, TimingPlan
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.runtime.persistence import PipelineStatePersistence
from obify.pipeline.stages.prepare.visuals.prompts import (
    apply_prompt_style,
    compile_visual_language,
    shot_direction_for_clip,
)
from obify.pipeline.stages.prepare.visuals.stage import VisualStage, VisualStageError
from obify.pipeline.stages.prepare.visuals.store import VisualRequestStore
from obify.pipeline.stages.prepare.visuals.casting import (
    _resolve_cast,
    _resolve_visible_character_ids,
)


class _ClipAgent:
    name = "clip-agent"
    role = "visual_director"

    def __init__(self) -> None:
        self.inputs: list[AgentInput] = []

    def run(self, inputs: AgentInput) -> AgentResult:
        self.inputs.append(inputs)
        return AgentResult(intent={"prompt": f"strong prompt for {inputs.context['clip_id']}"})


class _ProgressRecorder:
    def __init__(self) -> None:
        self.events = []

    def emit(self, event: object) -> None:
        self.events.append(event)


def _context(tmp_path: Path) -> PipelineContext:
    return PipelineContext(project_root=tmp_path, episode_id="ep-001", settings={"agents": {"fallback_policy": "warn"}})

def _state(clips: tuple[Clip, ...] | None) -> PipelineState:
    return PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="Episode"),
        scenes=(ScenePlan(scene_id="scene-001", title="Scene", narration="Narration"),),
        timing=TimingPlan(duration_sec=8.0),
        clips=ClipPlan(clips=clips) if clips is not None else None,
    )

def test_visual_stage_requires_timed_clips(tmp_path: Path) -> None:
    with pytest.raises(VisualStageError, match="requires timed clips"):
        VisualStage().run(_context(tmp_path), _state(None))

def test_visual_director_runs_once_per_clip(tmp_path: Path) -> None:
    agent = _ClipAgent()
    clips = (
        Clip(clip_id="clip-001", scene_id="scene-001", start_sec=0, end_sec=4, visual_brief="First"),
        Clip(clip_id="clip-002", scene_id="scene-001", start_sec=4, end_sec=8, visual_brief="Second"),
    )
    result = VisualStage(agents=AgentRegistry(agents={}).with_agent(agent)).run(
        _context(tmp_path), _state(clips)
    )
    assert [item.context["clip_id"] for item in agent.inputs] == ["clip-001", "clip-002"]
    assert [request.beat_id for request in result.assets.requests] == ["clip-001", "clip-002"]  # type: ignore[union-attr]
    assert [shot.clip_id for shot in result.visual_plan.shots] == ["clip-001", "clip-002"]  # type: ignore[union-attr]
    assert (tmp_path / "cache" / "plans" / "visuals" / "manifest.json").exists()
    assert (tmp_path / "cache" / "plans" / "visuals" / "requests" / "clip-001.json").exists()
    metadata = result.assets.requests[0].metadata  # type: ignore[union-attr]
    assert "asset_action" not in metadata
    assert "word_timings" not in metadata
    assert "tts_text" not in metadata
    assert "visual_language" not in metadata
    assert "visual_director_prompt" not in metadata


def test_compact_prompt_style_keeps_only_generation_safe_constraints() -> None:
    language = compile_visual_language(
        {
            "visual_identity": {
                "preset": "custom_later",
                "variant": "premium_illustrated_history",
                "art_direction": {
                    "medium": "Illustrated historical animation with painted color blocks. This sentence is omitted.",
                    "lighting": "Warm practical light with clear separation. This sentence is omitted.",
                    "palette": "A varied documentary palette. This sentence is omitted.",
                    "composition": "One dominant subject with negative space. This sentence is omitted.",
                },
                "channel_rules": {
                    "no_readable_text": True,
                    "avoid": [
                        "photorealism",
                        "invented evidence artifacts",
                        "fantasy barbarian costumes",
                        "readable text inside generated images",
                    ],
                },
            }
        }
    )

    prompt = apply_prompt_style("Show the signed napkin as decisive evidence.", language)

    assert "This sentence is omitted" not in prompt
    assert "photorealism" in prompt
    assert "invented evidence artifacts" in prompt
    assert "fantasy barbarian costumes" not in prompt
    assert len(prompt) < 600


def test_turn_direction_requires_a_new_shot_relationship() -> None:
    direction = shot_direction_for_clip("turn", {"scene_changed": False})

    assert direction is not None
    assert "not another static evidence macro" in direction
    assert "Change the focal relationship" in direction


def test_character_aliases_resolve_to_one_canonical_visual_identity() -> None:
    catalog = (
        {
            "character_id": "rexach",
            "aliases": ("carles_rexach", "carles-rexach"),
            "entity_type": "named_identity",
        },
    )

    visible = _resolve_visible_character_ids(
        agent_intent={"visible_character_ids": ["carles-rexach"]},
        explicit=None,
        candidates=(),
        character_catalog=catalog,
        texts=(),
    )
    cast = _resolve_cast(
        agent_intent={"cast": [{"entity_id": "carles_rexach"}]},
        explicit=None,
        character_ids=visible,
        character_catalog=catalog,
    )

    assert visible == ("rexach",)
    assert cast == ({"entity_id": "rexach", "entity_type": "named_identity"},)


def test_visual_casting_rejects_an_unconfigured_named_identity() -> None:
    visible = _resolve_visible_character_ids(
        agent_intent={"visible_character_ids": ["unconfigured_historical_person"]},
        explicit=None,
        candidates=(),
        character_catalog=(),
        texts=(),
    )

    assert visible == ()


def test_visual_stage_relinks_existing_aliases_without_calling_director(tmp_path: Path) -> None:
    clips = (Clip(clip_id="clip-001", scene_id="scene-001", start_sec=0, end_sec=4),)
    saved = AssetRequest(
        request_id="visual-001",
        kind="image",
        beat_id="clip-001",
        prompt="A period office.",
        character_ids=("carles-rexach",),
        metadata={
            "stage": "visual",
            "clip_id": "clip-001",
            "cast": [{"entity_id": "carles-rexach", "entity_type": "named_identity"}],
        },
    )
    agent = _ClipAgent()
    context = replace(
        _context(tmp_path),
        settings={
            "agents": {"fallback_policy": "warn"},
            "characters": {
                "episode": {"rexach": {"aliases": ["carles-rexach"]}},
            },
        },
    )

    result = VisualStage(agents=AgentRegistry(agents={}).with_agent(agent)).run(
        context,
        _state(clips).with_assets(AssetPlan(requests=(saved,))),
    )

    assert agent.inputs == []
    assert result.assets.requests[0].character_ids == ("rexach",)  # type: ignore[union-attr]
    assert result.assets.metadata["visual_cache_status"] == "relinked"  # type: ignore[union-attr]


def test_visual_request_store_compacts_legacy_timing_metadata(tmp_path: Path) -> None:
    context = _context(tmp_path)
    store = VisualRequestStore(context)
    store.save(
        AssetRequest(
            request_id="visual-001",
            kind="image",
            beat_id="clip-001",
            prompt="Show the napkin.",
            metadata={
                "stage": "visual",
                "clip_id": "clip-001",
                "narration": "The napkin matters.",
                "visual_purpose": "turn",
                "word_timings": [{"word": "napkin"}],
                "tts_text": "The napkin matters.",
                "visual_director_prompt": "Show the napkin.",
                "visual_director_asset_action": "generate",
                "previous_clip_summary": {
                    "clip_id": "clip-000",
                    "scene_id": "scene-001",
                    "narration": "Old narration.",
                    "visual_purpose": "develop",
                },
            },
        ),
        clip_id="clip-001",
        input_fingerprint="fingerprint",
    )

    assert store.compact_existing() == 1

    payload = context.manifests.read_json(store.request_path("clip-001"))
    metadata = payload["request"]["metadata"]
    assert "asset_action" not in metadata
    assert metadata["previous_clip"] == {
        "clip_id": "clip-000",
        "scene_id": "scene-001",
        "visual_purpose": "develop",
    }
    assert "word_timings" not in metadata
    assert "tts_text" not in metadata
    assert "visual_director_prompt" not in metadata


def test_visual_stage_resumes_partial_requests_and_reports_clip_progress(tmp_path: Path) -> None:
    clips = (
        Clip(clip_id="clip-001", scene_id="scene-001", start_sec=0, end_sec=4, visual_brief="First"),
        Clip(clip_id="clip-002", scene_id="scene-001", start_sec=4, end_sec=8, visual_brief="Second"),
    )
    context = _context(tmp_path)
    initial_agent = _ClipAgent()
    initial = VisualStage(agents=AgentRegistry(agents={}).with_agent(initial_agent)).run(
        context, _state(clips)
    )
    VisualRequestStore(context).request_path("clip-002").unlink()
    partial = _state(clips).with_assets(AssetPlan(requests=(initial.assets.requests[0],)))  # type: ignore[union-attr]
    PipelineStatePersistence().persist(
        context, partial, stage_name="visual", prune_missing_plans=False
    )

    resumed_agent = _ClipAgent()
    progress = _ProgressRecorder()
    resumed = VisualStage(agents=AgentRegistry(agents={}).with_agent(resumed_agent)).run(
        replace(context, progress=progress), _state(clips)
    )

    assert [item.context["clip_id"] for item in resumed_agent.inputs] == ["clip-002"]
    assert [request.beat_id for request in resumed.assets.requests] == ["clip-001", "clip-002"]  # type: ignore[union-attr]
    assert any(getattr(event, "metadata", {}).get("progress") == "2/2" for event in progress.events)


def test_visual_stage_reuses_valid_requests_despite_an_obsolete_global_fingerprint(tmp_path: Path) -> None:
    clips = (
        Clip(clip_id="clip-001", scene_id="scene-001", start_sec=0, end_sec=4, visual_brief="First"),
        Clip(clip_id="clip-002", scene_id="scene-001", start_sec=4, end_sec=8, visual_brief="Second"),
    )
    context = _context(tmp_path)
    VisualStage(agents=AgentRegistry(agents={}).with_agent(_ClipAgent())).run(
        context, _state(clips)
    )
    request_store = VisualRequestStore(context)
    for clip in clips:
        path = request_store.request_path(clip.clip_id)
        payload = context.manifests.read_json(path)
        payload["input_fingerprint"] = "stale"
        context.manifests.write_json(path, payload)

    resumed_agent = _ClipAgent()
    VisualStage(agents=AgentRegistry(agents={}).with_agent(resumed_agent)).run(context, _state(clips))

    assert resumed_agent.inputs == []


def test_visual_stage_regenerates_only_a_request_whose_timed_clip_changed(tmp_path: Path) -> None:
    clips = (
        Clip(clip_id="clip-001", scene_id="scene-001", start_sec=0, end_sec=4, narration="First"),
        Clip(clip_id="clip-002", scene_id="scene-001", start_sec=4, end_sec=8, narration="Second"),
    )
    context = _context(tmp_path)
    VisualStage(agents=AgentRegistry(agents={}).with_agent(_ClipAgent())).run(context, _state(clips))
    changed = (
        Clip(clip_id="clip-001", scene_id="scene-001", start_sec=0, end_sec=4, narration="Changed"),
        clips[1],
    )

    resumed_agent = _ClipAgent()
    VisualStage(agents=AgentRegistry(agents={}).with_agent(resumed_agent)).run(
        context, _state(changed)
    )

    assert [item.context["clip_id"] for item in resumed_agent.inputs] == ["clip-001"]


def test_visual_stage_drops_stale_character_reference_requests(tmp_path: Path) -> None:
    clips = (Clip(clip_id="clip-001", scene_id="scene-001", start_sec=0, end_sec=4),)
    stale_reference = AssetRequest(
        request_id="character-reference-old-alias",
        kind="image",
        purpose="character_reference",
        prompt="Old character reference.",
        metadata={"stage": "characters", "character_id": "old-alias"},
    )

    result = VisualStage(agents=AgentRegistry(agents={}).with_agent(_ClipAgent())).run(
        _context(tmp_path),
        _state(clips).with_assets(AssetPlan(requests=(stale_reference,))),
    )

    assert [request.request_id for request in result.assets.requests] == ["visual-001"]  # type: ignore[union-attr]
