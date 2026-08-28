from __future__ import annotations

from pathlib import Path

import pytest

from obify.domain import RenderJob, RenderPlan
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.stages.render.finishing.render_stage import (
    _can_reuse_render_plan,
    _color_preset_resolution,
)
from obify.renderers.ffmpeg.color import (
    COLOR_PRESET_LIBRARY_VERSION,
    COLOR_PRESET_NAMES,
    resolve_color_preset,
)
from obify.renderers.ffmpeg.transitions import TRANSITION_PRESET_LIBRARY_VERSION
from obify.renderers.ffmpeg.v2 import _segment_command, _timed_segment_command


@pytest.mark.parametrize(
    ("name", "expected_filter"),
    [
        ("neutral", None),
        ("warm", "colorbalance=rm=0.015:bm=-0.010:pl=1"),
        ("cool", "colorbalance=rm=-0.010:bm=0.015:pl=1"),
        ("vivid", "eq=brightness=0.005:contrast=1.07:saturation=1.10"),
        ("archive", "colorbalance=rm=0.018:gm=0.006:bm=-0.014:pl=1"),
    ],
)
def test_color_presets_resolve_to_stable_filter_chains(name: str, expected_filter: str | None) -> None:
    resolution = resolve_color_preset(name)

    assert resolution.name == name
    assert resolution.filter_chain is None or expected_filter in resolution.filter_chain
    assert resolution.fallback_reason is None


def test_color_preset_library_has_the_creator_facing_names() -> None:
    assert COLOR_PRESET_NAMES == ("neutral", "warm", "cool", "vivid", "archive")


@pytest.mark.parametrize("value", [None, 4, "unknown"])
def test_invalid_color_preset_falls_back_to_neutral_with_warning(value: object) -> None:
    resolution = resolve_color_preset(value)

    assert resolution.name == "neutral"
    assert resolution.filter_chain is None
    assert resolution.fallback_reason is not None
    assert resolution.warning is not None


def test_scene_and_timed_clip_commands_apply_the_same_color_preset() -> None:
    metadata = {"color_preset": "archive"}
    segment = _segment_command(
        "ffmpeg",
        Path("scene.mp4"),
        duration_sec=3.0,
        scene_id="scene-001",
        source_path=Path("scene.png"),
        metadata=metadata,
    )
    timed = _timed_segment_command(
        "ffmpeg",
        Path("timed.mp4"),
        duration_sec=3.0,
        timed_clips=((Path("scene.png"), 3.0, {}),),
        metadata=metadata,
        scene_id="scene-001",
    )

    assert "colorbalance=rm=0.018:gm=0.006:bm=-0.014:pl=1" in " ".join(segment)
    assert "colorbalance=rm=0.018:gm=0.006:bm=-0.014:pl=1" in " ".join(timed)


def test_missing_color_preset_is_recorded_as_a_render_warning(tmp_path: Path) -> None:
    resolution = _color_preset_resolution(
        PipelineContext(project_root=tmp_path, episode_id="episode", settings={})
    )

    assert resolution.name == "neutral"
    assert resolution.fallback_reason == "missing"


def test_color_preset_change_invalidates_render_plan_reuse() -> None:
    plan = RenderPlan(
        jobs=(
            RenderJob(
                job_id="render-1",
                renderer="ffmpeg",
                scene_id="scene-1",
                output_path="cache/renders/scene-1.mp4",
                duration_sec=1.0,
            ),
        ),
        metadata={
            "available_renderers": ("ffmpeg",),
            "unavailable_renderer_policy": "block",
            "color_preset": "archive",
            "color_preset_library_version": COLOR_PRESET_LIBRARY_VERSION,
            "transition_preset": "dark",
            "transition_preset_library_version": TRANSITION_PRESET_LIBRARY_VERSION,
        },
    )

    assert _can_reuse_render_plan(
        plan,
        available_renderers=("ffmpeg",),
        unavailable_renderer_policy="block",
        color_preset="archive",
    )
    assert not _can_reuse_render_plan(
        plan,
        available_renderers=("ffmpeg",),
        unavailable_renderer_policy="block",
        color_preset="vivid",
    )
