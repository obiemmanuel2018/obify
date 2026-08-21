from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from obify.app.cli.commands import _channel_config
from obify.app.projects import load_project_config
from obify.domain import (
    ScriptPlan,
    ScriptSegment,
    VoiceoverAlignment,
    VoiceoverAlignmentSegment,
    VoiceoverChunk,
    VoiceoverChunkPlan,
    VoiceoverPlan,
)
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages.prepare.voiceover import processing as processing_module
from obify.pipeline.stages.prepare.voiceover import cache as cache_module
from obify.pipeline.stages.prepare.voiceover.alignment import retime_alignment
from obify.pipeline.stages.prepare.voiceover.policy import (
    VoiceoverConfigurationError,
    voiceover_processing_policy,
)
from obify.pipeline.stages.prepare.voiceover.processing import process_voiceover_media
from obify.pipeline.stages.prepare.voiceover.providers import FakeVoiceoverProvider
from obify.pipeline.stages.prepare.voiceover.stage import VoiceoverStage


def test_policy_default_range_and_channel_override(tmp_path: Path) -> None:
    assert voiceover_processing_policy({}).speed_multiplier == 1.0
    assert voiceover_processing_policy(
        {"voiceover": {"speed_multiplier": "1.15"}}
    ).speed_multiplier == 1.15
    for value in (True, "fast", 0, 0.89, 1.16):
        with pytest.raises(
            VoiceoverConfigurationError, match=r"voiceover\.speed_multiplier"
        ):
            voiceover_processing_policy({"voiceover": {"speed_multiplier": value}})
    assert _channel_config(
        channel_id="history", name="History"
    )["voiceover"]["speed_multiplier"] == 1.08
    channel = tmp_path / "channels" / "history"
    episode = channel / "videos" / "episode"
    episode.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        "voiceover:\n  speed_multiplier: 1.08\n  mode: chunked\n", encoding="utf-8"
    )
    (episode / "obify.yaml").write_text(
        "voiceover:\n  speed_multiplier: 1.0\n", encoding="utf-8"
    )
    assert load_project_config(episode).effective_config["voiceover"] == {
        "speed_multiplier": 1.0,
        "mode": "chunked",
    }


def test_ffmpeg_atempo_uses_temporary_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "raw.mp3"
    output = tmp_path / "voiceover.mp3"
    source.write_bytes(b"raw")
    captured: list[str] = []

    def run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        captured.extend(command)
        Path(command[-1]).write_bytes(b"processed")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(processing_module.subprocess, "run", run)
    monkeypatch.setattr(processing_module, "probe_duration_with_exe", lambda *args: 9.25)
    assert process_voiceover_media(
        source, output, raw_duration_sec=10, speed_multiplier=1.08,
        ffmpeg_exe="ffmpeg", ffprobe_exe="ffprobe"
    ) == 9.25
    assert captured[captured.index("-filter:a") + 1] == "atempo=1.080000"
    assert Path(captured[-1]).name == ".voiceover.tempo.tmp.mp3"
    assert output.read_bytes() == b"processed"


def test_copy_and_placeholder_paths_do_not_run_ffmpeg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        processing_module.subprocess,
        "run",
        lambda *args, **kwargs: pytest.fail("unexpected FFmpeg"),
    )
    monkeypatch.setattr(processing_module, "probe_duration_with_exe", lambda *args: 10.0)
    audio = tmp_path / "raw.mp3"
    audio.write_bytes(b"raw")
    assert process_voiceover_media(
        audio, tmp_path / "voiceover.mp3", raw_duration_sec=10,
        speed_multiplier=1.0, ffmpeg_exe="ffmpeg", ffprobe_exe="ffprobe"
    ) == 10
    text = tmp_path / "raw.fake.txt"
    text.write_text("Narration", encoding="utf-8")
    assert process_voiceover_media(
        text, tmp_path / "voiceover.fake.txt", raw_duration_sec=10,
        speed_multiplier=1.1, ffmpeg_exe="ffmpeg", ffprobe_exe="ffprobe"
    ) == 9.091


def test_alignment_and_chunk_offsets_are_retimed(tmp_path: Path) -> None:
    alignment = VoiceoverAlignment(
        "voiceover-main", 10,
        segments=(VoiceoverAlignmentSegment(
            "a-1", 1.08, 5.4, "One",
            metadata={"word_timings": (
                {"text": "One", "start_sec": 1.08, "end_sec": 5.4},
            )},
        ),),
    )
    scaled = retime_alignment(alignment, speed_multiplier=1.08, duration_sec=9.259)
    assert (scaled.segments[0].start_sec, scaled.segments[0].end_sec) == (1.0, 5.0)
    script = ScriptPlan("Two", segments=(
        ScriptSegment("s1", "c1", "First", estimated_duration_sec=10),
        ScriptSegment("s2", "c2", "Second", estimated_duration_sec=10),
    ))
    chunks = VoiceoverChunkPlan(chunks=(
        VoiceoverChunk("v1", ("s1",), ("c1",), "First", "First", pause_after_sec=0.5),
        VoiceoverChunk("v2", ("s2",), ("c2",), "Second", "Second", pause_after_sec=0.5),
    ))
    context = PipelineContext(
        tmp_path / "episode", "episode",
        settings={"voiceover": {"speed_multiplier": 1.1}},
    )
    result = VoiceoverStage(FakeVoiceoverProvider()).run(
        context, PipelineState(script=script, voiceover_chunks=chunks)
    )
    voiceover = result.require_timing().voiceover
    assert voiceover is not None
    assert voiceover.metadata["chunks"][1]["offset_sec"] == 9.591
    assert voiceover.metadata["processed_duration_sec"] == 18.682
    assert voiceover.metadata["raw_duration_sec"] == 20.5


def test_legacy_migration_and_failure_preserve_canonical(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "voiceover.mp3"
    raw = tmp_path / "raw" / "voiceover.mp3"
    output.write_bytes(b"legacy")
    output.with_suffix(".mp3.alignment.json").write_text("{}", encoding="utf-8")
    cache_module.migrate_legacy_raw_source(output, raw)
    assert raw.read_bytes() == b"legacy"
    assert raw.with_suffix(".mp3.alignment.json").exists()
    monkeypatch.setattr(
        processing_module.subprocess, "run",
        lambda command, **kwargs: subprocess.CompletedProcess(command, 1, "", "failed")
    )
    with pytest.raises(ValueError, match="FFmpeg voiceover speed processing failed"):
        process_voiceover_media(
            raw, output, raw_duration_sec=10, speed_multiplier=1.08,
            ffmpeg_exe="ffmpeg", ffprobe_exe="ffprobe"
        )
    assert output.read_bytes() == b"legacy"


class _CountingProvider:
    name = "counting"
    voice_id = "voice"

    def __init__(self) -> None:
        self.calls = 0

    def output_suffix(self) -> str:
        return ".mp3"

    def synthesize(self, script: ScriptPlan, output_path: Path) -> VoiceoverPlan:
        self.calls += 1
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"raw")
        return VoiceoverPlan(
            "voiceover-main",
            output_path.as_posix(),
            10.0,
            provider=self.name,
            voice_id=self.voice_id,
            metadata={
                "forced_alignment": {
                    "words": [{"text": "Narration", "start": 0.0, "end": 10.0}]
                },
                "alignment_source": "test",
            },
        )


def test_speed_change_reuses_paid_raw_and_invalidates_timing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _CountingProvider()
    script = ScriptPlan(
        "Narration",
        segments=(ScriptSegment("s1", "c1", "Narration"),),
    )

    def process(source: Path, output: Path, **kwargs: object) -> float:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(source.read_bytes())
        return round(10.0 / float(kwargs["speed_multiplier"]), 3)

    monkeypatch.setattr(processing_module, "process_voiceover_media", process)
    monkeypatch.setattr(cache_module, "probe_cached_duration_with_exe", lambda *args: 10.0)
    first_context = PipelineContext(
        tmp_path / "episode",
        "episode",
        settings={"voiceover": {"speed_multiplier": 1.08}},
    )
    first = VoiceoverStage(provider).run(first_context, PipelineState(script=script))
    second_context = PipelineContext(
        tmp_path / "episode",
        "episode",
        settings={"voiceover": {"speed_multiplier": 1.1}},
    )

    second = VoiceoverStage(provider).run(second_context, first)

    assert provider.calls == 1
    assert second.require_timing().duration_sec == 9.091
    assert second.require_timing().metadata["speed_multiplier"] == 1.1
    assert second.require_timing().voiceover is not None
    assert second.require_timing().voiceover.metadata["raw_source_path"].endswith(
        "cache/assets/voiceover/raw/voiceover.mp3"
    )
