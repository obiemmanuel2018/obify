from __future__ import annotations

import json
from pathlib import Path

from obify.domain import AssemblyPlan, AssetPlan, AssetRef, SoundCue, SoundTimeline
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages.render.finishing.sound_quality_stage import SoundQualityStage
from obify.pipeline.stages.review.review_stage import _check_sound_quality


def _context(tmp_path: Path) -> PipelineContext:
    return PipelineContext(
        project_root=tmp_path,
        episode_id="demo",
        settings={
            "sound_timeline": {"mode": "editorial"},
            "generation": {"music": {"enabled": True}, "sfx": {"enabled": True}},
        },
    )


def _state(status: str = "mixed", *, peak: float = -1.5, mean: float = -18.0) -> PipelineState:
    cue = SoundCue(
        cue_id="music-1",
        kind="music",
        playback_mode="under_voiceover",
        start_sec=0.0,
        end_sec=5.0,
        story_purpose="build tension",
        mood="tense",
    )
    return PipelineState(
        sound_timeline=SoundTimeline(duration_sec=5.0, cues=(cue,)),
        assets=AssetPlan(
            assets=(
                AssetRef(
                    asset_id="music-1",
                    kind="music",
                    path="assets/music.wav",
                    metadata={"sound_cue_id": "music-1", "sound_cue_ready": True},
                ),
            )
        ),
        assembly=AssemblyPlan(
            output_path="dist/final.audio.mp4",
            metadata={
                "audio_mix_status": status,
                "audio_mean_volume_db": mean,
                "audio_max_volume_db": peak,
            },
        ),
    )


def _write_mix_report(context: PipelineContext, *, mean: float, peak: float) -> None:
    path = context.cache.review_artifact("audio-mix")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"measurements": {"mean_volume_db": mean, "max_volume_db": peak}}),
        encoding="utf-8",
    )


def _write_music_join_report(context: PipelineContext, *, fade: float, gap: float) -> None:
    path = context.cache.review_artifact("audio-mix")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "measurements": {"mean_volume_db": -18.0, "max_volume_db": -1.5},
                "policy": {"music_fade_sec": fade, "music_transition_gap_sec": gap},
                "inputs": [
                    {"kind": "music", "start_sec": 0.0, "end_sec": 2.0},
                    {"kind": "music", "start_sec": 2.0, "end_sec": 5.0},
                ],
            }
        ),
        encoding="utf-8",
    )


def test_sound_quality_approves_clean_editorial_mix(tmp_path: Path) -> None:
    context = _context(tmp_path)
    _write_mix_report(context, mean=-18.0, peak=-1.5)

    result = SoundQualityStage().run(context, _state())

    assert result.artifacts["sound_quality"]["status"] == "approved"
    assert result.assembly.metadata["sound_quality_status"] == "approved"
    assert context.cache.review_artifact("sound-quality").exists()


def test_sound_quality_repairs_program_headroom_once(tmp_path: Path, monkeypatch) -> None:
    context = _context(tmp_path)
    _write_mix_report(context, mean=-18.0, peak=0.0)
    calls: list[float] = []

    def fake_mix(self, repaired_context, state):
        calls.append(float(repaired_context.settings["audio_mix"]["target_true_peak_db"]))
        _write_mix_report(repaired_context, mean=-18.0, peak=-2.0)
        return state.with_assembly(
            AssemblyPlan(
                output_path=state.assembly.output_path,
                metadata={**state.assembly.metadata, "audio_mix_status": "mixed"},
            )
        )

    monkeypatch.setattr(
        "obify.pipeline.stages.render.finishing.sound_quality_stage.AudioMixStage.run", fake_mix
    )
    result = SoundQualityStage().run(context, _state(peak=0.0))

    assert calls == [-2.0]
    assert result.artifacts["sound_quality"]["status"] == "fixed"
    assert result.artifacts["sound_quality"]["repair"]["reason"] == "increase_headroom"


def test_sound_quality_blocks_missing_required_cue_asset(tmp_path: Path) -> None:
    context = _context(tmp_path)
    _write_mix_report(context, mean=-18.0, peak=-1.5)
    state = _state().with_assets(AssetPlan())

    result = SoundQualityStage().run(context, state)

    assert result.artifacts["sound_quality"]["status"] == "blocked"
    assert "Resolve the reported sound issue" in result.artifacts["sound_quality"]["next_action"]


def test_sound_quality_restores_safe_music_transition_defaults(tmp_path: Path, monkeypatch) -> None:
    context = _context(tmp_path)
    _write_music_join_report(context, fade=0.0, gap=0.0)

    def fake_mix(self, repaired_context, state):
        assert repaired_context.settings["audio_mix"]["music_fade_sec"] == 0.35
        assert repaired_context.settings["audio_mix"]["music_transition_gap_sec"] == 0.25
        _write_music_join_report(repaired_context, fade=0.35, gap=0.25)
        return state

    monkeypatch.setattr(
        "obify.pipeline.stages.render.finishing.sound_quality_stage.AudioMixStage.run", fake_mix
    )
    result = SoundQualityStage().run(context, _state())

    assert result.artifacts["sound_quality"]["status"] == "fixed"
    assert "restore_music_fades" in result.artifacts["sound_quality"]["repair"]["reason"]


def test_blocked_sound_quality_becomes_a_final_review_error() -> None:
    findings = []

    _check_sound_quality(
        PipelineState().with_artifact(
            "sound_quality", {"status": "blocked", "next_action": "Approve replacement audio first."}
        ),
        findings,
    )

    assert len(findings) == 1
    assert findings[0].severity == "error"
    assert findings[0].category == "audio"
