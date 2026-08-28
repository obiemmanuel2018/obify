from __future__ import annotations

import pytest
from pathlib import Path

from obify.domain import AssetPlan, AssetRef, AssetRequest, SoundCue, SoundTimeline
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages.prepare.sound.readiness import (
    AudioCueReadinessError,
    AudioCueReadinessStage,
)
from obify.pipeline.stages.render.finishing.audio_mix_stage import (
    _AudioInput,
    _AudioMixPolicy,
    _apply_music_transition_gaps,
    _playback_parts,
)


def test_short_music_repeats_with_non_overlapping_gap() -> None:
    audio = _AudioInput(
        "music",
        path=Path("music.mp3"),
        start_sec=10.0,
        end_sec=20.0,
        source_duration_sec=3.0,
        loop_allowed=True,
        loop_gap_sec=0.25,
    )

    parts = _playback_parts(audio)

    assert parts[0] == (10.0, 3.0)
    assert all(next_start >= start + duration for (start, duration), (next_start, _) in zip(parts, parts[1:]))
    assert parts[-1][0] + parts[-1][1] == pytest.approx(20.0)


def test_adjacent_music_cues_receive_a_silent_transition_gap() -> None:
    policy = _AudioMixPolicy(music_transition_gap_sec=0.25)
    left = _AudioInput("music", path=Path("left.mp3"), start_sec=0, end_sec=5)
    right = _AudioInput("music", path=Path("right.mp3"), start_sec=5, end_sec=10)

    mixed = _apply_music_transition_gaps([left, right], policy=policy)

    assert mixed[0].end_sec == 4.75
    assert mixed[1].start_sec == 5


def _state(kind: str = "music", source_duration: float = 5.0) -> PipelineState:
    cue = SoundCue(
        cue_id="cue-001",
        kind=kind,  # type: ignore[arg-type]
        playback_mode="under_voiceover",
        start_sec=0.0,
        end_sec=5.0,
        story_purpose="Build tension.",
        prompt="restrained strings",
    )
    request = AssetRequest(
        request_id="sound-music-001" if kind == "music" else "sound-sfx-001",
        kind="music" if kind == "music" else "sfx",
        required=True,
        metadata={"stage": "sound", "sound_cue_id": cue.cue_id},
    )
    asset = AssetRef(
        asset_id=request.request_id,
        kind=request.kind,
        path="assets/audio.mp3",
        duration_sec=source_duration,
        metadata={"placeholder": False},
    )
    return PipelineState(
        sound_timeline=SoundTimeline(duration_sec=5.0, cues=(cue,)),
        assets=AssetPlan(requests=(request,), assets=(asset,)),
    )


def test_readiness_records_real_audio_metadata(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        "obify.pipeline.stages.prepare.sound.readiness._inspect_audio",
        lambda *args, **kwargs: {"duration_sec": 2.0, "sample_rate": 48000, "channels": 2, "mean_volume_db": -22.0},
    )
    context = PipelineContext(
        project_root=tmp_path,
        episode_id="episode-001",
        settings={"generation": {"music": {"enabled": True}, "sfx": {"enabled": False}}},
    )

    updated = AudioCueReadinessStage().run(context, _state())

    assert updated.assets is not None
    assert updated.assets.assets[0].metadata["sound_cue_ready"] is True
    assert updated.assets.assets[0].metadata["audio_inspection"]["duration_sec"] == 2.0


def test_readiness_blocks_short_sfx(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        "obify.pipeline.stages.prepare.sound.readiness._inspect_audio",
        lambda *args, **kwargs: {"duration_sec": 1.0, "sample_rate": 48000, "channels": 2, "mean_volume_db": -22.0},
    )
    context = PipelineContext(
        project_root=tmp_path,
        episode_id="episode-001",
        settings={"generation": {"music": {"enabled": False}, "sfx": {"enabled": True}}},
    )

    with pytest.raises(AudioCueReadinessError, match="shorter"):
        AudioCueReadinessStage().run(context, _state(kind="sfx", source_duration=1.0))
