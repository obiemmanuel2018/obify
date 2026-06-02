import json
import os
from pathlib import Path

from click.testing import CliRunner

from obify.cli.main import cli
from obify.core.stages import inspect_stage_dag, write_stage_dag_report


def test_stage_dag_marks_downstream_plan_artifacts_stale_when_script_changes(tmp_path: Path):
    video = tmp_path / "episode"
    _write(video / "script.md", "# Script\n")
    _write(video / "cache" / "planning" / "plan.json", "{}")
    _write(video / "manifest.yaml", "version: 1\n")
    _write(video / "cache" / "presentation" / "plan.json", "{}")
    _write(video / "cache" / "timeline" / "timeline.json", "{}")
    _write(video / "cache" / "render" / "summary.json", "{}")
    _touch(video / "cache" / "planning" / "plan.json", 10)
    _touch(video / "manifest.yaml", 20)
    _touch(video / "cache" / "presentation" / "plan.json", 30)
    _touch(video / "cache" / "timeline" / "timeline.json", 40)
    _touch(video / "cache" / "render" / "summary.json", 50)
    _touch(video / "script.md", 100)

    report = inspect_stage_dag(video)
    by_id = {stage.id: stage for stage in report.stages}

    assert by_id["research.raw"].stale is False
    assert by_id["plan.json"].stale is True
    assert by_id["manifest.yaml"].stale is True
    assert by_id["presentation.plan"].stale is True
    assert by_id["timeline.json"].stale is True
    assert by_id["render"].stale is True
    assert by_id["plan.json"].stale_dependencies == ("script.md",)
    assert by_id["manifest.yaml"].stale_dependencies == ("cache/planning/plan.json",)
    assert report.next_command == f"obify research run {video}"


def test_stage_dag_marks_editorial_outputs_stale_when_dossier_changes(tmp_path: Path):
    video = tmp_path / "episode"
    _write(video / "cache" / "research" / "dossier.json", "{}")
    _write(video / "cache" / "development" / "01-producer.json", "{}")
    _write(video / "cache" / "development" / "03-scene-writer.json", "{}")
    _write(video / "cache" / "editorial" / "verification.json", "{}")
    _touch(video / "cache" / "development" / "01-producer.json", 10)
    _touch(video / "cache" / "development" / "03-scene-writer.json", 20)
    _touch(video / "cache" / "editorial" / "verification.json", 30)
    _touch(video / "cache" / "research" / "dossier.json", 100)

    report = inspect_stage_dag(video)
    by_id = {stage.id: stage for stage in report.stages}

    assert by_id["editorial.brief"].stale is True
    assert by_id["editorial.verification"].stale is True
    assert by_id["editorial.brief"].stale_dependencies == ("cache/research/dossier.json",)
    assert by_id["editorial.verification"].stale_dependencies == (
        "cache/development/03-scene-writer.json",
        "cache/research/dossier.json",
    )


def test_stage_dag_renderer_change_does_not_invalidate_research_or_script(tmp_path: Path):
    video = tmp_path / "episode"
    _write(video / "story.md", "# Story\n")
    _write(video / "script.md", "# Script\n")
    _write(video / "cache" / "research" / "raw.json", "{}")
    _write(video / "cache" / "research" / "dossier.json", "{}")
    _write(video / "cache" / "development" / "01-producer.json", "{}")
    _write(video / "cache" / "development" / "02-story-editor.json", "{}")
    _write(video / "cache" / "development" / "03-scene-writer.json", "{}")
    _write(video / "cache" / "editorial" / "verification.json", "{}")
    _write(video / "cache" / "development" / "04-presentation-director.json", "{}")
    _write(video / "cache" / "development" / "05-visual-director.json", "{}")
    _write(video / "cache" / "development" / "06-sound-music-designer.json", "{}")
    _write(video / "cache" / "render" / "summary.json", '{"renderer": "new"}')
    _touch(video / "story.md", 1)
    _touch(video / "cache" / "research" / "raw.json", 2)
    _touch(video / "cache" / "research" / "dossier.json", 3)
    _touch(video / "cache" / "development" / "01-producer.json", 4)
    _touch(video / "cache" / "development" / "02-story-editor.json", 5)
    _touch(video / "cache" / "development" / "03-scene-writer.json", 6)
    _touch(video / "cache" / "editorial" / "verification.json", 7)
    _touch(video / "cache" / "development" / "04-presentation-director.json", 8)
    _touch(video / "cache" / "development" / "05-visual-director.json", 9)
    _touch(video / "cache" / "development" / "06-sound-music-designer.json", 9)
    _touch(video / "script.md", 10)
    _touch(video / "cache" / "render" / "summary.json", 100)

    report = inspect_stage_dag(video)
    by_id = {stage.id: stage for stage in report.stages}

    assert by_id["research.raw"].stale is False
    assert by_id["research.dossier"].stale is False
    assert by_id["script.md"].stale is False


def test_stage_dag_report_persists_hashes_and_status(tmp_path: Path):
    video = tmp_path / "episode"
    _write(video / "story.md", "# Story\n")
    _write(video / "script.md", "# Script\n")

    report = inspect_stage_dag(video)
    path = write_stage_dag_report(report)
    payload = json.loads(path.read_text(encoding="utf-8"))

    assert path == video / "cache" / "stages" / "status.json"
    assert payload["version"] == 1
    assert payload["ok"] is False
    assert payload["stages"][0]["dependencies"][0]["sha256"].startswith("sha256:")


def test_stages_status_cli_reports_next_command(tmp_path: Path):
    video = tmp_path / "episode"
    video.mkdir()
    runner = CliRunner()

    result = runner.invoke(cli, ["--content-root", str(tmp_path), "stages", "status", str(video)])

    assert result.exit_code == 1
    assert "Stage DAG: needs work" in result.output
    assert "MISSING  research.raw" in result.output
    assert "next:" in result.output


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _touch(path: Path, second: int) -> None:
    os.utime(path, (second, second))
