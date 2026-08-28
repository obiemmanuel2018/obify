from __future__ import annotations

import os
from pathlib import Path
import subprocess

import pytest

from obify.agents import AgentInput, AgentRegistry, AgentResult
from obify.agents.structured_outputs import output_model_for_input
from obify.domain import (
    AssetPlan,
    AssetRef,
    Clip,
    ClipPlan,
    MotionClip,
    MotionDecision,
    MotionPlan,
    MotionProviderRequest,
    MotionProviderResult,
)
from obify.motion.providers import (
    DEPTHFLOW_INTENSITY_ENVELOPES,
    DEPTHFLOW_MOVE_PROGRESS_MODE,
    DEPTHFLOW_PRESET_LIBRARY_VERSION,
    DEPTHFLOW_PRESETS,
    DepthFlowPresetError,
    depthflow_camera_state,
    depthflow_move_progress,
    validate_depthflow_controls,
)
from obify.motion.quality import MotionOutputInspection
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.runtime.persistence import PipelineStatePersistence, load_state_from_plans
from obify.pipeline.stages.prepare.motion.motion_stage import MotionStage
from obify.pipeline.stages.render.motion.motion_quality_stage import MotionQualityStage
from obify.pipeline.stages.render.finishing.render_stage import _rendered_motion_by_clip
from obify.pipeline.contracts.state import PipelineState


def test_depthflow_structured_output_accepts_still_and_bounded_motion() -> None:
    model = output_model_for_input(
        AgentInput(role="motion_director", task="Direct motion.", context={"provider": "depthflow"})
    )
    assert model is not None

    parsed = model.model_validate(
        {
            "intent": {
                "clip_directions": [
                    {
                        "clip_id": "clip-still",
                        "treatment": "still",
                        "risk_flags": ["readable_text"],
                        "confidence": 0.98,
                        "reason": "Readable evidence should remain stable.",
                    },
                    {
                        "clip_id": "clip-motion",
                        "treatment": "depthflow",
                        "preset": "soft_depth_float",
                        "intensity": "micro",
                        "direction": "right",
                        "risk_flags": [],
                        "confidence": 0.91,
                        "reason": "Wide layered environment supports a restrained float.",
                    },
                ]
            }
        }
    )

    assert parsed.intent.clip_directions[0].treatment == "still"
    assert parsed.intent.clip_directions[1].preset == "soft_depth_float"


def test_depthflow_expressive_controls_require_high_confidence_and_no_risks() -> None:
    with pytest.raises(DepthFlowPresetError, match="confidence >= 0.85"):
        validate_depthflow_controls(
            "pressure_drift_push",
            intensity="expressive",
            direction="right",
            confidence=0.84,
        )
    with pytest.raises(DepthFlowPresetError, match="no risk flags"):
        validate_depthflow_controls(
            "pressure_drift_push",
            intensity="expressive",
            direction="right",
            confidence=0.95,
            risk_flags=("face",),
        )


def test_all_depthflow_v3_camera_states_stay_inside_intensity_envelopes() -> None:
    assert DEPTHFLOW_INTENSITY_ENVELOPES["micro"].max_zoom_change == 0.025
    assert DEPTHFLOW_INTENSITY_ENVELOPES["subtle"].max_zoom_change == 0.10
    assert DEPTHFLOW_INTENSITY_ENVELOPES["subtle"].max_offset_x == 0.09
    assert DEPTHFLOW_INTENSITY_ENVELOPES["expressive"].max_zoom_change == 0.14
    assert DEPTHFLOW_INTENSITY_ENVELOPES["expressive"].max_offset_x == 0.14
    for preset in DEPTHFLOW_PRESETS.values():
        for intensity in preset.supported_intensities:
            envelope = DEPTHFLOW_INTENSITY_ENVELOPES[intensity]
            for direction in preset.supported_directions:
                for progress in (0.0, 0.25, 0.5, 0.75, 1.0):
                    state = depthflow_camera_state(
                        preset.name,
                        intensity=intensity,
                        direction=direction,
                        progress=progress,
                    )
                    offset_x, offset_y = state["offset"]
                    assert abs(float(offset_x)) <= envelope.max_offset_x + 1e-9
                    assert abs(float(offset_y)) <= envelope.max_offset_y + 1e-9
                    assert float(state["height"]) <= envelope.max_height + 1e-9
                    assert abs(float(state["zoom"]) - 1.0) <= envelope.max_zoom_change + 1e-9


def test_depthflow_move_spans_the_full_duration_of_short_and_long_clips() -> None:
    assert depthflow_move_progress(tau=0.5, duration_sec=2.0) == 0.5
    assert depthflow_move_progress(tau=1.0, duration_sec=2.0) == 1.0
    assert depthflow_move_progress(tau=0.25, duration_sec=12.0) == 0.25
    assert depthflow_move_progress(tau=0.5, duration_sec=12.0) == 0.5
    assert depthflow_move_progress(tau=1.0, duration_sec=12.0) == 1.0


def test_motion_stage_records_mixed_still_and_depthflow_decisions(tmp_path: Path) -> None:
    class _MotionDirector:
        name = "motion_director"
        role = "motion_director"

        def run(self, _inputs: AgentInput) -> AgentResult:
            return AgentResult(
                intent={
                    "clip_directions": [
                        {
                            "clip_id": "clip-still",
                            "treatment": "still",
                            "risk_flags": ["ui_or_document"],
                            "confidence": 0.99,
                            "reason": "Preserve readable UI.",
                        },
                        {
                            "clip_id": "clip-motion",
                            "treatment": "depthflow",
                            "preset": "soft_depth_float",
                            "intensity": "micro",
                            "direction": "right",
                            "risk_flags": [],
                            "confidence": 0.92,
                            "reason": "Layered environment supports micro motion.",
                        },
                    ]
                }
            )

    context = PipelineContext(
        project_root=tmp_path / "episode",
        episode_id="episode",
        settings={"motion": {"enabled": True, "provider": "depthflow"}},
    )
    clips = tuple(
        Clip(
            clip_id=clip_id,
            scene_id="scene-001",
            start_sec=float(index),
            end_sec=float(index + 1),
            narration="Narration",
            visual_brief="Visual",
        )
        for index, clip_id in enumerate(("clip-still", "clip-motion"))
    )
    assets = []
    for clip in clips:
        path = context.project.root / "cache" / "assets" / "image" / f"{clip.clip_id}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"image")
        assets.append(
            AssetRef(
                asset_id=f"asset-{clip.clip_id}",
                kind="image",
                path=context.project.relative_path(path),
                beat_id=clip.clip_id,
                metadata={"clip_id": clip.clip_id},
            )
        )
    state = PipelineState(clips=ClipPlan(clips=clips), assets=AssetPlan(assets=tuple(assets)))

    result = MotionStage(
        agents=AgentRegistry(agents={}).with_agent(_MotionDirector())
    ).run(context, state)

    assert result.motion is not None
    assert tuple(decision.treatment for decision in result.motion.decisions) == (
        "still",
        "depthflow",
    )
    assert tuple(clip.clip_id for clip in result.motion.clips) == ("clip-motion",)
    assert tuple(request.clip_id for request in result.motion.requests) == ("clip-motion",)
    assert result.motion.metadata["preset_library_version"] == DEPTHFLOW_PRESET_LIBRARY_VERSION
    assert result.motion.metadata["move_progress_mode"] == DEPTHFLOW_MOVE_PROGRESS_MODE
    assert result.motion.metadata["still_count"] == 1
    assert result.motion.metadata["depthflow_count"] == 1
    assert result.motion.requests[0].params["move_progress_mode"] == DEPTHFLOW_MOVE_PROGRESS_MODE


def test_depthflow_quality_failure_falls_back_to_source_still(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    context = PipelineContext(project_root=tmp_path / "episode", episode_id="episode")
    output = context.project.root / "cache" / "motion" / "clips" / "clip-001.motion.mp4"
    output.parent.mkdir(parents=True)
    output.write_bytes(b"mp4")
    request = MotionProviderRequest(
        request_id="request-001",
        clip_id="clip-001",
        provider="depthflow",
        source_path="cache/assets/image/source.png",
        output_path=context.project.relative_path(output),
        duration_sec=3.0,
    )
    result = MotionProviderResult(
        request_id=request.request_id,
        clip_id=request.clip_id,
        provider="depthflow",
        output_path=request.output_path,
        status="rendered",
        duration_sec=3.0,
    )
    clip = MotionClip(
        clip_id="clip-001",
        source_asset_id="asset-001",
        provider="depthflow",
        output_path=request.output_path,
        start_sec=0.0,
        end_sec=3.0,
        duration_sec=3.0,
        motion_intent="Micro float",
        status="rendered",
    )
    monkeypatch.setattr(
        "obify.pipeline.stages.render.motion.motion_quality_stage.inspect_motion_output",
        lambda *_args, **_kwargs: MotionOutputInspection(
            status="failed",
            path=output,
            duration_sec=3.0,
            width=1920,
            height=1080,
            has_video=True,
            issues=("motion_jump",),
        ),
    )

    updated = MotionQualityStage(enabled=True, enforce=True).run(
        context,
        PipelineState(
            motion=MotionPlan(
                provider="depthflow",
                clips=(clip,),
                requests=(request,),
                results=(result,),
            )
        ),
    )

    assert updated.motion is not None
    assert updated.motion.clips[0].status == "failed"
    assert updated.motion.requests[0].metadata["quality_fallback"] == "source_still"
    assert updated.motion.quality is not None
    assert updated.motion.quality.metadata["fallback_count"] == 1
    assert _rendered_motion_by_clip(updated.motion) == {}


def test_depthflow_decisions_persist_and_rehydrate(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode",
        episode_id="episode",
        settings={"motion": {"enabled": True, "provider": "depthflow"}},
    )
    state = PipelineState(
        motion=MotionPlan(
            provider="depthflow",
            decisions=(
                MotionDecision(
                    clip_id="clip-001",
                    treatment="still",
                    reason="Readable evidence should remain still.",
                    risk_flags=("readable_text",),
                    confidence=0.97,
                    source="motion_director",
                ),
            ),
            metadata={"preset_library_version": DEPTHFLOW_PRESET_LIBRARY_VERSION},
        )
    )
    PipelineStatePersistence().persist(context, state, stage_name="motion")

    loaded = load_state_from_plans(context)

    assert loaded.motion is not None
    assert loaded.motion.decisions[0].treatment == "still"
    assert loaded.motion.decisions[0].risk_flags == ("readable_text",)


def test_previous_depthflow_preset_version_is_invalidated_during_rehydration(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode",
        episode_id="episode",
        settings={"motion": {"enabled": True, "provider": "depthflow"}},
    )
    PipelineStatePersistence().persist(
        context,
        PipelineState(
            motion=MotionPlan(provider="depthflow", metadata={"preset_library_version": 2})
        ),
        stage_name="motion",
    )

    loaded = load_state_from_plans(context)

    assert loaded.motion is None


@pytest.mark.integration
def test_depthflow_v3_presets_optional_local_smoke(tmp_path: Path) -> None:
    image = os.environ.get("OBIFY_DEPTHFLOW_SMOKE_IMAGE")
    python = os.environ.get("OBIFY_DEPTHFLOW_SCENE_PYTHON")
    if not image or not python:
        pytest.skip("set OBIFY_DEPTHFLOW_SMOKE_IMAGE and OBIFY_DEPTHFLOW_SCENE_PYTHON")
    renderer = Path("src/obify/motion/providers/depthflow/scene_renderer.py").resolve()
    for preset in DEPTHFLOW_PRESETS.values():
        intensity = preset.supported_intensities[0]
        direction = preset.supported_directions[0]
        output = tmp_path / f"{preset.name}.mp4"
        completed = subprocess.run(
            [
                python,
                str(renderer),
                "--image",
                image,
                "--output",
                str(output),
                "--scene",
                preset.name,
                "--duration",
                "0.5",
                "--intensity",
                intensity,
                "--direction",
                direction,
                "--confidence",
                "0.95",
                "--width",
                "320",
                "--height",
                "180",
                "--fps",
                "12",
            ],
            capture_output=True,
            text=True,
            timeout=180,
        )
        assert completed.returncode == 0, completed.stderr
        assert output.exists() and output.stat().st_size > 0
