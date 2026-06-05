from pathlib import Path
from subprocess import CompletedProcess

import pytest

from obify.core.settings import DepthFlowProviderSettings, Settings
from obify.generation.errors import NonRetryableProviderError, RetryableProviderError
from obify.generation.models import AssetType, GenerationJob
from obify.generation.providers import build_provider_registry
from obify.generation.providers.depthflow import (
    DepthFlowMotionProvider,
    depthflow_command,
    depthflow_depth_command,
    ensure_depthflow_depthmap,
)


def test_build_provider_registry_registers_depthflow_motion_provider():
    registry = build_provider_registry(Settings(), include_depthflow=True)
    job = GenerationJob(
        scene_id="s1",
        asset_type=AssetType.MOTION,
        output_path=Path("motion.mp4"),
        source_path=Path("still.png"),
        provider="depthflow",
    )

    assert isinstance(registry.provider_for(job), DepthFlowMotionProvider)


def test_depthflow_command_maps_motion_intent(tmp_path: Path):
    source = tmp_path / "still.png"
    output = tmp_path / "motion.mp4"
    job = GenerationJob(
        scene_id="s1",
        asset_type=AssetType.MOTION,
        output_path=output,
        source_path=source,
        provider="depthflow",
        model="cinematic-parallax",
        params={
            "duration_sec": 4.5,
            "resolution": "720p",
            "seed": 42,
            "depth_path": tmp_path / "depth.png",
            "motion_intent": {
                "move": "pan",
                "direction": "right",
                "intensity": "dramatic",
                "anchor": "object_right",
                "zoom_scale": 1.2,
                "parallax_strength": 0.75,
                "settle_last_sec": 1.0,
            },
        },
    )

    command = depthflow_command(
        job,
        DepthFlowProviderSettings(exe="depthflow.exe", default_model="fallback-model"),
    )

    assert command == [
        "depthflow.exe",
        "input",
        "-i",
        str(source),
        "-d",
        str(tmp_path / "depth.png"),
        "horizontal",
        "--intensity",
        "0.75",
        "--no-loop",
        "main",
        "--render",
        "--no-turbo",
        "-o",
        str(output),
        "--time",
        "4.5",
        "-h",
        "720",
    ]


def test_depthflow_command_maps_compound_motion_intent(tmp_path: Path):
    source = tmp_path / "still.png"
    output = tmp_path / "motion.mp4"
    job = GenerationJob(
        scene_id="s1",
        asset_type=AssetType.MOTION,
        output_path=output,
        source_path=source,
        provider="depthflow",
        params={
            "motion_intent": {
                "move": "push_pan",
                "direction": "left",
                "zoom_scale": 1.08,
                "parallax_strength": 0.35,
            },
        },
    )

    command = depthflow_command(job, DepthFlowProviderSettings(exe="depthflow"))

    assert command[:16] == [
        "depthflow",
        "input",
        "-i",
        str(source),
        "horizontal",
        "--intensity",
        "0.35",
        "--no-loop",
        "--reverse",
        "linear",
        "--target",
        "zoom",
        "--low",
        "1",
        "--high",
        "0.925926",
    ]


def test_depthflow_command_maps_native_depthflow_camera_intents(tmp_path: Path):
    source = tmp_path / "still.png"
    output = tmp_path / "motion.mp4"

    def command_for(move: str) -> list[str]:
        job = GenerationJob(
            scene_id="s1",
            asset_type=AssetType.MOTION,
            output_path=output,
            source_path=source,
            provider="depthflow",
            params={"motion_intent": {"move": move, "direction": "center"}},
        )
        return depthflow_command(job, DepthFlowProviderSettings(exe="depthflow"))

    assert "orbital" in command_for("orbit")
    assert "dolly" in command_for("dolly_zoom")
    assert "blur" in command_for("rack_focus")


def test_depthflow_command_can_use_custom_template(tmp_path: Path):
    source = tmp_path / "still.png"
    output = tmp_path / "motion.mp4"
    job = GenerationJob(
        scene_id="s1",
        asset_type=AssetType.MOTION,
        output_path=output,
        source_path=source,
        provider="depthflow",
        params={
            "duration_sec": 6,
            "resolution": "1280x720",
            "motion_intent": {
                "move": "pull",
                "direction": "out",
                "parallax_strength": 0.5,
            },
        },
    )

    command = depthflow_command(
        job,
        DepthFlowProviderSettings(
            exe="depthflow",
            command_template=(
                "{exe}",
                "input",
                "-i",
                "{input}",
                "{animation_args}",
                "main",
                "-o",
                "{output}",
                "--time",
                "{duration}",
                "{resolution_args}",
            ),
        ),
    )

    assert command == [
        "depthflow",
        "input",
        "-i",
        str(source),
        "linear",
        "--target",
        "zoom",
        "--low",
        "0.925926",
        "--high",
        "1",
        "zoom",
        "--intensity",
        "0.5",
        "--reverse",
        "main",
        "-o",
        str(output),
        "--time",
        "6",
        "-w",
        "1280",
        "-h",
        "720",
    ]


def test_depthflow_depth_command_uses_estimator_settings(tmp_path: Path):
    source = tmp_path / "still.png"
    depth = tmp_path / "depth.png"
    job = GenerationJob(
        scene_id="s1",
        asset_type=AssetType.MOTION,
        output_path=tmp_path / "motion.mp4",
        source_path=source,
        provider="depthflow",
    )

    command = depthflow_depth_command(
        job,
        DepthFlowProviderSettings(
            exe="depthflow.exe",
            depth_estimator="anything2",
            depth_model="base",
            depth_dtype="uint8",
        ),
        depth,
    )

    assert command == [
        "depthflow.exe",
        "estimator",
        "anything2",
        "-i",
        str(source),
        "-o",
        str(depth),
        "--dtype",
        "uint8",
        "--model",
        "base",
    ]


def test_ensure_depthflow_depthmap_reuses_existing_depth(tmp_path: Path, monkeypatch):
    source = tmp_path / "still.png"
    depth = tmp_path / "depth.png"
    source.write_bytes(b"still")
    depth.write_bytes(b"depth")
    job = GenerationJob(
        scene_id="s1",
        asset_type=AssetType.MOTION,
        output_path=tmp_path / "motion.mp4",
        source_path=source,
        provider="depthflow",
        params={"depth_path": str(depth)},
    )

    def fail_run(command, **kwargs):
        raise AssertionError("depth cache hit should not run subprocess")

    monkeypatch.setattr("obify.generation.providers.depthflow.subprocess.run", fail_run)

    assert ensure_depthflow_depthmap(job, Settings().generation.providers.depthflow) == depth


def test_depthflow_motion_provider_generates_depth_before_video(tmp_path: Path, monkeypatch):
    source = tmp_path / "still.png"
    depth = tmp_path / "depth.png"
    output = tmp_path / "motion.mp4"
    source.write_bytes(b"still")
    provider = DepthFlowMotionProvider(
        DepthFlowProviderSettings(exe="depthflow.exe", default_model="cinematic-parallax")
    )
    monkeypatch.setattr("obify.generation.providers.depthflow.probe_duration_sec", lambda path: 5.0)
    job = GenerationJob(
        scene_id="s1",
        asset_type=AssetType.MOTION,
        output_path=output,
        source_path=source,
        provider="depthflow",
        params={
            "depth_path": str(depth),
            "motion_intent": {"move": "push", "direction": "in"},
        },
    )
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        if command[:3] == ["depthflow.exe", "estimator", "anything2"]:
            depth.write_bytes(b"depth")
        else:
            output.write_bytes(b"video")
        return CompletedProcess(command, 0, stdout="ok", stderr="")

    monkeypatch.setattr("obify.generation.providers.depthflow.subprocess.run", fake_run)

    result = provider.generate_video(job)

    assert result.output_path == str(output)
    assert result.metadata["depth_path"] == str(depth)
    assert calls[0][:3] == ["depthflow.exe", "estimator", "anything2"]
    assert calls[1][:4] == ["depthflow.exe", "input", "-i", str(source)]
    assert "-d" in calls[1]
    assert str(depth) in calls[1]


def test_depthflow_motion_provider_executes_and_returns_metadata(tmp_path: Path, monkeypatch):
    source = tmp_path / "still.png"
    output = tmp_path / "motion.mp4"
    source.write_bytes(b"still")
    provider = DepthFlowMotionProvider(
        DepthFlowProviderSettings(exe="depthflow.exe", default_model="cinematic-parallax")
    )
    monkeypatch.setattr("obify.generation.providers.depthflow.probe_duration_sec", lambda path: 5.0)
    job = GenerationJob(
        scene_id="s1",
        asset_type=AssetType.MOTION,
        output_path=output,
        source_path=source,
        provider="depthflow",
        params={"motion_intent": {"move": "push", "direction": "in"}},
    )
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        output.write_bytes(b"video")
        return CompletedProcess(command, 0, stdout="ok", stderr="")

    monkeypatch.setattr("obify.generation.providers.depthflow.subprocess.run", fake_run)

    result = provider.generate_video(job)

    assert result.output_path == str(output)
    assert result.metadata["model_id"] == "cinematic-parallax"
    assert result.metadata["motion_intent"] == {"move": "push", "direction": "in"}
    assert calls[0][0][0] == "depthflow.exe"
    assert calls[0][1]["capture_output"] is True
    assert calls[0][1]["text"] is True
    assert calls[0][1]["encoding"] == "utf-8"
    assert calls[0][1]["errors"] == "replace"
    assert calls[0][1]["check"] is False
    assert calls[0][1]["env"]["PYTHONUTF8"] == "1"
    assert calls[0][1]["env"]["PYTHONIOENCODING"] == "utf-8"
    assert calls[0][1]["env"]["BROKEN_TORCH"] == "0"


def test_depthflow_motion_provider_rejects_truncated_output(tmp_path: Path, monkeypatch):
    source = tmp_path / "still.png"
    output = tmp_path / "motion.mp4"
    source.write_bytes(b"still")
    provider = DepthFlowMotionProvider(Settings().generation.providers.depthflow)
    job = GenerationJob(
        scene_id="s1",
        asset_type=AssetType.MOTION,
        output_path=output,
        source_path=source,
        provider="depthflow",
        params={"duration_sec": 5},
    )

    def fake_run(command, **kwargs):
        output.write_bytes(b"partial video")
        return CompletedProcess(command, 0, stdout="ok", stderr="")

    monkeypatch.setattr("obify.generation.providers.depthflow.subprocess.run", fake_run)
    monkeypatch.setattr("obify.generation.providers.depthflow.probe_duration_sec", lambda path: 0.016667)

    with pytest.raises(RetryableProviderError, match="truncated output"):
        provider.generate_video(job)
    assert not output.exists()


def test_depthflow_motion_provider_requires_existing_source(tmp_path: Path):
    provider = DepthFlowMotionProvider(Settings().generation.providers.depthflow)
    job = GenerationJob(
        scene_id="s1",
        asset_type=AssetType.MOTION,
        output_path=tmp_path / "motion.mp4",
        source_path=tmp_path / "missing.png",
        provider="depthflow",
    )

    with pytest.raises(NonRetryableProviderError, match="motion source image missing"):
        provider.generate_video(job)


def test_depthflow_motion_provider_reports_command_failure(tmp_path: Path, monkeypatch):
    source = tmp_path / "still.png"
    source.write_bytes(b"still")
    provider = DepthFlowMotionProvider(Settings().generation.providers.depthflow)
    job = GenerationJob(
        scene_id="s1",
        asset_type=AssetType.MOTION,
        output_path=tmp_path / "motion.mp4",
        source_path=source,
        provider="depthflow",
    )

    def fake_run(command, **kwargs):
        return CompletedProcess(command, 1, stdout="", stderr="bad args")

    monkeypatch.setattr("obify.generation.providers.depthflow.subprocess.run", fake_run)

    with pytest.raises(RetryableProviderError, match="bad args"):
        provider.generate_video(job)
