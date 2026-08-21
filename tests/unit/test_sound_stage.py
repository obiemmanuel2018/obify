from __future__ import annotations

from obify.domain import EpisodePlan, ScenePlan, TimingPlan
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages import SoundStage
from obify.pipeline.stages.prepare.sound.director import (
    deterministic_sound_design,
    normalize_agent_sound_design,
)
from obify.pipeline.stages.prepare.sound.prompts import fit_provider_text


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


def test_deterministic_sound_design_creates_music_and_ambience() -> None:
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
    first = SoundStage().run(context, _state())

    assert first.assets is not None
    assert [request.request_id for request in first.assets.requests] == [
        "sound-music-001",
        "sound-ambience-001",
    ]
    assert context.cache.plan_artifact("sound-director-plan").exists()

    second = SoundStage().run(context, _state())

    assert second.assets is not None
    assert [request.request_id for request in second.assets.requests] == [
        "sound-music-001",
        "sound-ambience-001",
    ]
    assert second.assets.metadata["sound_cache_status"] == "sound_director_plan_reused"


def test_sound_stage_reuses_existing_requests(tmp_path) -> None:
    context = PipelineContext(project_root=tmp_path, episode_id="episode-001")
    first = SoundStage().run(context, _state())
    assert first.assets is not None

    reused = SoundStage().run(context, first)

    assert reused is first
