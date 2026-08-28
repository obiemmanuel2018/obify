from __future__ import annotations

import json
from pathlib import Path

import pytest

from obify.domain import RenderJob, RenderPlan
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.stages.render.finishing.assembly_stage import _write_assembly_manifest
from obify.pipeline.stages.render.finishing.render_stage import (
    _can_reuse_render_plan,
    _transition_preset_resolution,
)
from obify.renderers.ffmpeg.transitions import (
    TRANSITION_PRESET_LIBRARY_VERSION,
    TRANSITION_PRESET_NAMES,
    resolve_transition_preset,
    transition_for_timed_boundary,
)
from obify.renderers.ffmpeg.v2 import _segment_command, _timed_segment_command


def _filter_graph(command: list[str]) -> str:
    return command[command.index("-filter_complex") + 1]


def _timed_command(
    preset: str, durations: tuple[float, ...] = (3.0, 3.0), scene_id: str = "scene-001"
) -> list[str]:
    clips = tuple((Path(f"clip-{index}.png"), duration, {"clip_id": f"clip-{index}"}) for index, duration in enumerate(durations))
    return _timed_segment_command(
        "ffmpeg",
        Path("timed.mp4"),
        duration_sec=sum(durations),
        timed_clips=clips,
        metadata={"transition_preset": preset},
        scene_id=scene_id,
    )


def test_transition_preset_library_has_creator_facing_names() -> None:
    assert TRANSITION_PRESET_NAMES == ("cut", "soft", "dark", "story")


@pytest.mark.parametrize("value", [None, 4, "unknown"])
def test_invalid_transition_preset_falls_back_to_dark_with_warning(value: object) -> None:
    resolution = resolve_transition_preset(value)

    assert resolution.name == "dark"
    assert resolution.fallback_reason is not None
    assert resolution.warning is not None


def test_story_uses_the_deterministic_70_25_5_bucket_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    class Digest:
        def __init__(self, bucket: int) -> None:
            self.bucket = bucket

        def digest(self) -> bytes:
            return self.bucket.to_bytes(8, "big")

    resolution = resolve_transition_preset("story")
    for bucket, expected in ((0, "dark"), (1, "soft"), (5, "soft"), (6, "cut")):
        monkeypatch.setattr(
            "obify.renderers.ffmpeg.transitions.sha256", lambda _key, bucket=bucket: Digest(bucket)
        )
        assert transition_for_timed_boundary(
            resolution, scene_id="scene", left_clip_id="left", right_clip_id="right"
        ) == expected


def test_soft_transition_uses_xfade_and_preserves_scene_duration() -> None:
    command = _timed_command("soft")
    graph = _filter_graph(command)

    assert "xfade=transition=fade:duration=0.180:offset=2.820" in graph
    assert "trim=duration=3.180" in graph
    assert command[command.index("-t") + 1] == "6.000"


def test_cut_and_story_cut_selection_have_no_unconditional_timed_dark_fades() -> None:
    story_resolution = resolve_transition_preset("story")
    story_scene_id = next(
        scene_id
        for scene_id in (f"scene-{index}" for index in range(100))
        if transition_for_timed_boundary(
            story_resolution,
            scene_id=scene_id,
            left_clip_id="clip-0",
            right_clip_id="clip-1",
        )
        == "cut"
    )

    for command in (_timed_command("cut"), _timed_command("story", scene_id=story_scene_id)):
        graph = _filter_graph(command)

        assert "fade=t=" not in graph
        assert "xfade=" not in graph


def test_dark_transition_uses_fade_through_black() -> None:
    graph = _filter_graph(_timed_command("dark"))

    assert "fade=t=out:st=2.840:d=0.160" in graph
    assert "fade=t=in:st=0:d=0.160" in graph
    assert "xfade=" not in graph


def test_short_soft_boundaries_safely_degrade_to_cuts() -> None:
    graph = _filter_graph(_timed_command("soft", (0.8, 3.0)))

    assert "xfade=" not in graph
    assert "fade=t=" not in graph


def test_isolated_segments_fade_only_for_dark() -> None:
    dark = _segment_command(
        "ffmpeg", Path("dark.mp4"), duration_sec=3.0, scene_id="scene", source_path=None,
        metadata={"transition_preset": "dark"},
    )
    story = _segment_command(
        "ffmpeg", Path("story.mp4"), duration_sec=3.0, scene_id="scene", source_path=None,
        metadata={"transition_preset": "story"},
    )

    assert "fade=t=in" in " ".join(dark)
    assert "fade=t=in" not in " ".join(story)


def test_missing_transition_preset_is_recorded_as_a_render_warning(tmp_path: Path) -> None:
    resolution = _transition_preset_resolution(
        PipelineContext(project_root=tmp_path, episode_id="episode", settings={})
    )

    assert resolution.name == "dark"
    assert resolution.fallback_reason == "missing"


def test_transition_preset_change_or_legacy_metadata_invalidates_render_plan_reuse() -> None:
    plan = RenderPlan(
        jobs=(
            RenderJob(
                job_id="render-1", renderer="ffmpeg", scene_id="scene-1",
                output_path="cache/renders/scene-1.mp4", duration_sec=1.0,
            ),
        ),
        metadata={
            "available_renderers": ("ffmpeg",),
            "unavailable_renderer_policy": "block",
            "color_preset": "neutral",
            "color_preset_library_version": 1,
            "transition_preset": "story",
            "transition_preset_library_version": TRANSITION_PRESET_LIBRARY_VERSION,
        },
    )

    assert _can_reuse_render_plan(
        plan, available_renderers=("ffmpeg",), unavailable_renderer_policy="block",
        transition_preset="story",
    )
    assert not _can_reuse_render_plan(
        plan, available_renderers=("ffmpeg",), unavailable_renderer_policy="block",
        transition_preset="dark",
    )
    assert not _can_reuse_render_plan(
        RenderPlan(jobs=plan.jobs, metadata={}),
        available_renderers=("ffmpeg",), unavailable_renderer_policy="block",
    )


def test_assembly_manifest_records_transition_provenance(tmp_path: Path) -> None:
    path = tmp_path / "final.obify.json"
    job = RenderJob(
        job_id="render-1", renderer="ffmpeg", scene_id="scene-1",
        output_path="cache/renders/scene-1.mp4", duration_sec=1.0,
        metadata={
            "transition_preset": "dark",
            "requested_transition_preset": "mistyped",
            "transition_preset_fallback_reason": "unknown",
        },
    )

    _write_assembly_manifest(
        path,
        jobs=(job,),
        output_path="dist/final.mp4",
        audio_path=None,
        require_rendered=True,
        final_output_status="assembled",
        final_output_error=None,
    )

    segment = json.loads(path.read_text(encoding="utf-8"))["segments"][0]
    assert segment["transition_preset"] == "dark"
    assert segment["requested_transition_preset"] == "mistyped"
    assert segment["transition_preset_fallback_reason"] == "unknown"
