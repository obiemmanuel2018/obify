from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from obify.agents import AgentInput, AgentRegistry, AgentResult
from obify.domain import AssetPlan, AssetRequest, Clip, ClipPlan, EpisodePlan, ScenePlan, TimingPlan
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.graph import stage_is_complete
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.runtime.persistence import PipelineStatePersistence
from obify.pipeline.stages.prepare.visuals.prompts import (
    apply_prompt_style,
    build_style_lock,
    build_clip_prompt,
    compile_visual_language,
    shot_direction_for_clip,
)
from obify.pipeline.stages.prepare.visuals.stage import VisualStage, VisualStageError
from obify.pipeline.stages.prepare.visuals.store import VisualRequestStore
from obify.pipeline.stages.prepare.visuals.requests import VISUAL_PROVIDER_PROMPT_CONTRACT_VERSION
from obify.pipeline.stages.prepare.visuals.casting import (
    _resolve_cast,
    _resolve_visible_character_ids,
)
from obify.pipeline.stages.prepare.visuals.director import (
    _apply_evidence_composition_guards,
    _limit_visible_hands,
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
    assert metadata["provider_prompt"] == "strong prompt for clip-001"
    assert result.assets.requests[0].prompt == "strong prompt for clip-001"  # type: ignore[union-attr]
    assert "asset_action" not in metadata
    assert "word_timings" not in metadata
    assert "tts_text" not in metadata
    assert "visual_language" not in metadata
    assert "visual_director_prompt" not in metadata
    assert result.assets.metadata["visual_direction_status"] == "completed"  # type: ignore[union-attr]
    assert stage_is_complete(result, "visual")


def test_partial_visual_checkpoint_is_not_a_completed_visual_stage(tmp_path: Path) -> None:
    agent = _ClipAgent()
    clips = (
        Clip(clip_id="clip-001", scene_id="scene-001", start_sec=0, end_sec=4, visual_brief="First"),
    )
    completed = VisualStage(agents=AgentRegistry(agents={}).with_agent(agent)).run(
        _context(tmp_path), _state(clips)
    )
    partial = completed.with_assets(
        replace(
            completed.assets,  # type: ignore[arg-type]
            metadata={**completed.assets.metadata, "visual_direction_status": "in_progress"},  # type: ignore[union-attr]
        )
    )

    assert stage_is_complete(partial, "visual") is False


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
    assert "anatomically coherent human form" in prompt
    assert "distorted or malformed human anatomy" in prompt
    assert "fantasy barbarian costumes" not in prompt
    assert len(prompt) < 850


def test_style_lock_preserves_channel_medium_and_linework() -> None:
    lock = build_style_lock(
        {
            "style_anchor": "premium stylized historical animation",
            "medium": "stylized 2D/3D-hybrid illustration with painted color blocks",
            "linework": "clean readable contours and sculpted shapes",
            "human_style": "believable illustrated people",
        }
    )

    assert "2D/3D-hybrid" in lock
    assert "painted color blocks" in lock
    assert "clean readable contours" in lock


def test_style_lock_uses_full_channel_colour_and_lighting_at_provider_boundary() -> None:
    language = compile_visual_language(
        {
            "visual_identity": {
                "art_direction": {
                    "palette": "muted cobalt, terracotta, and parchment with no orange wash",
                    "lighting": "cool daylight with restrained warm practical accents",
                }
            }
        }
    )

    lock = build_style_lock(language)

    assert "muted cobalt, terracotta, and parchment" in lock
    assert "no orange wash" in lock
    assert "cool daylight" in lock


def test_provider_style_contract_overrides_long_human_facing_art_direction() -> None:
    language = compile_visual_language(
        {
            "visual_identity": {
                "provider_style_contract": "Illustrated 2D/3D hybrid; never photorealistic.",
                "art_direction": {
                    "medium": "A long human-facing explanation that should not enter the provider contract.",
                },
                "channel_rules": {"no_readable_text": False},
            }
        }
    )

    assert build_style_lock(language) == "Illustrated 2D/3D hybrid; never photorealistic."
    assert "readable text" not in language["negative_constraints"]


def test_turn_direction_requires_a_new_shot_relationship() -> None:
    direction = shot_direction_for_clip("turn", {"scene_changed": False})

    assert direction is not None
    assert "not another static evidence macro" in direction
    assert "Change the focal relationship" in direction


def test_evidence_macro_limits_unsupported_crowds_of_hands() -> None:
    prompt = _limit_visible_hands(
        "Three adult pairs of hands frame the napkin while one person writes."
    )

    assert "three adult pairs" not in prompt.lower()
    assert "one writing hand and one observing hand" in prompt


def test_evidence_macro_does_not_use_an_isolated_hand_for_scale() -> None:
    prompt = _apply_evidence_composition_guards(
        "Place one open adult hand beside the napkin as an immediate scale reference, fingers "
        "relaxed and clearly separated from the evidence object."
    )

    assert "open adult hand" not in prompt
    assert "period-appropriate pen beside the napkin as the scale reference" in prompt
    assert "show no hands or limbs" in prompt


def test_fallback_prompt_uses_references_for_continuity_not_copying() -> None:
    clip = Clip(
        clip_id="clip-002",
        scene_id="scene-001",
        start_sec=4,
        end_sec=8,
        narration="The family faced a difficult financial choice.",
        visual_brief="Focus on the wallet and the worried hands.",
        visual_purpose="consequence",
        viewer_takeaway="Treatment carried a serious cost for the family.",
    )

    prompt = build_clip_prompt(
        clip,
        scene=ScenePlan(scene_id="scene-001", title="The decision", narration=""),
        tone="restrained",
        visual_language={},
        previous_clip={"visual_purpose": "evidence", "scene_changed": False},
    )

    assert "current narration" not in prompt.lower()
    assert "identity and surrounding clip context for continuity" in prompt
    assert "not as a composition to copy" in prompt
    assert "worried hands" in prompt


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


def test_discovered_profile_context_is_carried_into_visual_casting() -> None:
    catalog = (
        {
            "character_id": "joseph-lockard",
            "name": "Joseph Lockard",
            "description": "Conservative illustrated historical depiction; no claimed likeness.",
            "aliases": ("lockard",),
            "source_ids": ("src-001",),
            "claim_ids": ("claim-001",),
            "depiction_policy": "conservative_illustrated",
        },
    )

    cast = _resolve_cast(
        agent_intent=None,
        explicit=None,
        character_ids=("joseph-lockard",),
        character_catalog=catalog,
    )

    assert cast[0]["entity_id"] == "joseph-lockard"
    assert cast[0]["visual_description"].startswith("Conservative")
    assert cast[0]["depiction_policy"] == "conservative_illustrated"
    assert cast[0]["source_ids"] == ("src-001",)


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
            "visual_provider_prompt_contract_version": VISUAL_PROVIDER_PROMPT_CONTRACT_VERSION,
            "cast": [{"entity_id": "carles-rexach", "entity_type": "named_identity"}],
            "recent_shot_history_fingerprint": (
                "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945"
            ),
            "shot_summary": {
                "dominant_subject": "office",
                "primary_action": "decision",
                "setting": "Barcelona",
                "framing": "medium",
                "visual_strategy": "consequence",
            },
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


def test_visual_stage_refreshes_following_history_when_a_clip_changes(tmp_path: Path) -> None:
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

    assert [item.context["clip_id"] for item in resumed_agent.inputs] == ["clip-001", "clip-002"]


def test_visual_director_receives_compact_last_three_same_scene_shots(tmp_path: Path) -> None:
    clips = tuple(
        Clip(
            clip_id=f"clip-{index:03d}",
            scene_id="scene-001",
            start_sec=float(index - 1),
            end_sec=float(index),
            visual_brief=f"Visual {index}",
        )
        for index in range(1, 6)
    )
    agent = _ClipAgent()

    VisualStage(agents=AgentRegistry(agents={}).with_agent(agent)).run(
        _context(tmp_path), _state(clips)
    )

    clip_inputs = [item for item in agent.inputs if "clip_id" in item.context]
    histories = [item.context["recent_shot_history"] for item in clip_inputs]
    assert [len(history) for history in histories] == [0, 1, 2, 3, 3]
    assert all("prompt" not in shot for history in histories for shot in history)


def test_changed_shot_refreshes_only_the_next_three_same_scene_requests(tmp_path: Path) -> None:
    clips = tuple(
        Clip(
            clip_id=f"clip-{index:03d}",
            scene_id="scene-001",
            start_sec=float(index - 1),
            end_sec=float(index),
            narration=f"Narration {index}",
        )
        for index in range(1, 6)
    )
    context = _context(tmp_path)
    VisualStage(agents=AgentRegistry(agents={}).with_agent(_ClipAgent())).run(context, _state(clips))
    changed = (replace(clips[0], narration="A changed first narration."), *clips[1:])
    agent = _ClipAgent()

    VisualStage(agents=AgentRegistry(agents={}).with_agent(agent)).run(context, _state(changed))

    assert [item.context["clip_id"] for item in agent.inputs if "clip_id" in item.context] == [
        "clip-001",
        "clip-002",
        "clip-003",
        "clip-004",
    ]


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
