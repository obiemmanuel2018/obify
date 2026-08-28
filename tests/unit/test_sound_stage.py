from __future__ import annotations

import pytest

from obify.domain import (
    AssetDecisionPlan,
    AssetPlan,
    EpisodePlan,
    ScenePlan,
    SoundDirectionCue,
    SoundDirectionPlan,
    TimingPlan,
)
from obify.pipeline.contracts.graph import stage_is_complete
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.runtime.persistence import PipelineStatePersistence, load_state_from_plans
from obify.pipeline.stages import SoundStage
from obify.pipeline.stages.prepare.sound.director import (
    deterministic_sound_design,
    normalize_agent_sound_design,
)
from obify.pipeline.stages.prepare.sound.prompts import fit_provider_text
from obify.pipeline.stages.prepare.sound.requests import requests_from_sound_design
from obify.pipeline.stages.prepare.sound.timeline import (
    SoundTimelineError,
    resolve_sound_timeline,
    validate_sound_timeline,
)
from obify.pipeline.stages.prepare.voiceover.direction import _chunk_plan
from obify.domain import ScriptPlan, ScriptSegment
from obify.domain import SoundCue, SoundTimeline, TimingCue


def _state() -> PipelineState:
    return PipelineState(
        episode=EpisodePlan(episode_id="episode-001", title="A Sound Story", tone="reflective"),
        timing=TimingPlan(duration_sec=8.0),
        scenes=(
            ScenePlan(
                scene_id="scene-001",
                title="The opening",
                narration="The story begins here.",
                role="intro",
                actual_duration_sec=8.0,
                metadata={"start_sec": 0.0, "end_sec": 8.0},
            ),
        ),
    )


def test_deterministic_sound_design_remains_available_for_legacy_callers() -> None:
    design = deterministic_sound_design(_state())

    assert design["source"] == "deterministic_sound_design"
    assert len(design["music_beds"]) == 1
    assert len(design["ambience_beds"]) == 1
    assert design["sfx_moments"] == ()


def test_agent_sound_design_normalizes_requests_and_enforces_music_policy() -> None:
    design = normalize_agent_sound_design(
        {
            "music_beds": [{"prompt": "warm piano", "start_sec": 0, "end_sec": 8}],
            "ambience_beds": [],
            "sfx_moments": [{"prompt": "soft impact", "scene_id": "scene-001"}],
        },
        state=_state(),
    )

    assert design["music_beds"][0]["id"] == "music-001"
    assert "no vocals" in design["music_beds"][0]["prompt"].lower()
    assert design["sfx_moments"][0]["duration_sec"] == 1.2


def test_prompt_limit_is_deterministic() -> None:
    result = fit_provider_text("word " * 200)

    assert len(result) <= 450
    assert result.endswith("...")


def test_sound_stage_builds_requests_and_rehydrates_saved_plan(tmp_path) -> None:
    context = PipelineContext(project_root=tmp_path, episode_id="episode-001")
    state = _state().with_sound_direction(
        SoundDirectionPlan(
            cues=(
                SoundDirectionCue(
                    cue_id="music-001", kind="music", playback_mode="under_voiceover",
                    story_purpose="Build opening tension.", prompt="low strings",
                ),
            )
        )
    )
    first = SoundStage().run(context, state)

    assert first.assets is not None
    assert [request.request_id for request in first.assets.requests] == ["sound-music-001"]
    assert first.sound_timeline is not None
    assert context.cache.plan_artifact("sound-timeline").with_suffix(".md").exists()
    assert context.cache.plan_artifact("sound-director-plan").exists()

    second = SoundStage().run(context, state)

    assert second.assets is not None
    assert [request.request_id for request in second.assets.requests] == ["sound-music-001"]
    assert second.sound_timeline == first.sound_timeline



def test_sound_stage_reuses_existing_requests(tmp_path) -> None:
    context = PipelineContext(project_root=tmp_path, episode_id="episode-001")
    first = SoundStage().run(context, _state())
    assert first.assets is not None

    reused = SoundStage().run(context, first)

    assert reused.assets == first.assets


def test_sound_stage_allows_music_only_timeline_when_sfx_is_available(tmp_path) -> None:
    context = PipelineContext(
        project_root=tmp_path,
        episode_id="episode-001",
        settings={"generation": {"music": {"enabled": True}, "sfx": {"enabled": True}}},
    )
    state = _state().with_sound_direction(
        SoundDirectionPlan(
            cues=(
                SoundDirectionCue(
                    cue_id="music", kind="music", playback_mode="under_voiceover",
                    story_purpose="Build tension.", prompt="low strings",
                ),
            )
        )
    )

    prepared = SoundStage(include_music=True, include_sfx=True).run(context, state)

    assert prepared.assets is not None
    assert [request.request_id for request in prepared.assets.requests] == ["sound-music-001"]


def test_sound_stage_blocks_empty_direction_when_music_is_enabled(tmp_path) -> None:
    context = PipelineContext(
        project_root=tmp_path,
        episode_id="episode-001",
        settings={"generation": {"music": {"enabled": True}, "sfx": {"enabled": False}}},
    )

    with pytest.raises(SoundTimelineError, match="produced no music cue"):
        SoundStage(include_music=True, include_sfx=False).run(context, _state())


def test_assets_cache_does_not_skip_a_legacy_narration_only_fallback() -> None:
    state = PipelineState(
        assets=AssetPlan(metadata={"sound_request_count": 0}),
        asset_decisions=AssetDecisionPlan(),
        sound_timeline=SoundTimeline(duration_sec=8.0, source="narration_only_fallback"),
    )

    assert stage_is_complete(state, "assets") is False


def test_music_only_resolves_to_reserved_narration_gap() -> None:
    direction = SoundDirectionPlan(
        cues=(
            SoundDirectionCue(
                cue_id="music-only", kind="music", playback_mode="music_only",
                story_purpose="Let the consequence land.", prompt="slow strings",
                pause_after_segment_id="segment-001", pause_duration_sec=3.0,
            ),
        )
    )
    timing = TimingPlan(
        duration_sec=8.0,
        cues=(
            TimingCue(
                cue_id="cue-001", scene_id="scene-001", script_segment_id="segment-001",
                start_sec=0.0, end_sec=5.0, text="First.",
                metadata={"spoken_end_sec": 2.0},
            ),
            TimingCue(
                cue_id="cue-002", scene_id="scene-001", script_segment_id="segment-002",
                start_sec=5.0, end_sec=8.0, text="Second.",
                metadata={"spoken_end_sec": 8.0},
            ),
        ),
    )

    timeline = resolve_sound_timeline(direction, timing)

    assert timeline.cues[0].start_sec == 2.0
    assert timeline.cues[0].end_sec == 5.0


def test_validator_rejects_music_with_sfx_and_sound_in_silence() -> None:
    timeline = SoundTimeline(
        duration_sec=10.0,
        cues=(
            SoundCue(
                cue_id="music", kind="music", playback_mode="under_voiceover",
                start_sec=0.0, end_sec=5.0, story_purpose="Tension.", prompt="strings",
            ),
            SoundCue(
                cue_id="sfx", kind="sfx", playback_mode="under_voiceover",
                start_sec=3.0, end_sec=4.0, story_purpose="Impact.", prompt="impact",
            ),
        ),
    )

    with pytest.raises(SoundTimelineError, match="music may not overlap"):
        validate_sound_timeline(timeline)


def test_editorial_pause_forces_a_voiceover_chunk_boundary() -> None:
    script = ScriptPlan(
        title="Pauses",
        segments=(
            ScriptSegment("segment-001", "scene-001", "First sentence.", estimated_duration_sec=2.0),
            ScriptSegment("segment-002", "scene-001", "Second sentence.", estimated_duration_sec=2.0),
        ),
    )

    chunks = _chunk_plan(
        script,
        config={"mode": "chunked", "target_duration_sec": 60.0, "max_duration_sec": 90.0,
                "pause_between_chunks_sec": 0.35},
        pauses_after_segment={"segment-001": 3.0},
    )

    assert [chunk.script_segment_ids for chunk in chunks.chunks] == [
        ("segment-001",),
        ("segment-002",),
    ]
    assert chunks.chunks[0].pause_after_sec == 3.0


def test_timeline_sfx_and_ambience_keep_exact_cue_times() -> None:
    requests = requests_from_sound_design(
        state=_state(),
        design={
            "source": "timeline",
            "music_beds": (),
            "ambience_beds": (
                {"prompt": "rain", "start_sec": 1.0, "end_sec": 3.0, "sound_cue_id": "amb"},
            ),
            "sfx_moments": (
                {"prompt": "seal", "start_sec": 4.0, "end_sec": 5.5, "sound_cue_id": "sfx"},
            ),
            "mix_notes": {},
        },
        include_music=False,
        include_sfx=True,
    )

    assert [(item.metadata["start_sec"], item.metadata["end_sec"]) for item in requests] == [
        (1.0, 3.0),
        (4.0, 5.5),
    ]


def test_sound_timeline_persists_and_rehydrates(tmp_path) -> None:
    context = PipelineContext(project_root=tmp_path, episode_id="episode-001")
    state = _state().with_sound_direction(SoundDirectionPlan()).with_sound_timeline(
        SoundTimeline(duration_sec=8.0)
    )

    PipelineStatePersistence().persist(context, state, stage_name="sound")
    loaded = load_state_from_plans(context)

    assert loaded.sound_direction == state.sound_direction
    assert loaded.sound_timeline == state.sound_timeline
