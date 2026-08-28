from __future__ import annotations

from pathlib import Path

from click.testing import CliRunner

from obify.app.cli import commands
from obify.pipeline.contracts.state import PipelineState


def _patch_prepare_dependencies(monkeypatch, *, stops: list[str]) -> None:
    context = type("Context", (), {"settings": {}})()

    def guided(*args, **kwargs):
        stops.append(kwargs["stop_after"])
        return context, object()

    def run(*args, **kwargs):
        stops.append(kwargs["stop_after"])
        return PipelineState()

    monkeypatch.setattr(commands, "_guided_pipeline_context_and_options", guided)
    monkeypatch.setattr(commands, "_load_required_pipeline_state", lambda *args, **kwargs: PipelineState())
    monkeypatch.setattr(commands, "_run_guided_until", run)
    monkeypatch.setattr(commands, "_print_visual_output_command_summary", lambda *args, **kwargs: None)
    monkeypatch.setattr(commands, "_print_upload_package_summary", lambda *args, **kwargs: None)
    monkeypatch.setattr(commands, "_print_motion_prepare_command_summary", lambda *args, **kwargs: None)


def test_prepare_stops_after_visual_without_entering_assets(monkeypatch, tmp_path: Path) -> None:
    stops: list[str] = []
    _patch_prepare_dependencies(monkeypatch, stops=stops)

    result = CliRunner().invoke(
        commands.v2_prepare_cmd,
        ["--stop-after", "visual", str(tmp_path / "episode")],
    )

    assert result.exit_code == 0, result.output
    assert stops == ["visual", "visual"]
    assert "stopped after: visual" in result.output
    assert "cache/plans/visuals/storyboards/" in result.output
    assert "next: obify prepare" in result.output
    assert "next: obify render" not in result.output


def test_prepare_defaults_to_assets(monkeypatch, tmp_path: Path) -> None:
    stops: list[str] = []
    _patch_prepare_dependencies(monkeypatch, stops=stops)

    result = CliRunner().invoke(commands.v2_prepare_cmd, [str(tmp_path / "episode")])

    assert result.exit_code == 0, result.output
    assert stops == ["assets", "assets"]
    assert "next: obify render" in result.output


def test_prepare_rejects_a_non_preparation_stop_stage(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        commands.v2_prepare_cmd,
        ["--stop-after", "render", str(tmp_path / "episode")],
    )

    assert result.exit_code == 2
    assert "Invalid value for '--stop-after'" in result.output
