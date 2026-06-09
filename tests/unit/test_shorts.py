from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import yaml
from click.testing import CliRunner

from obify.cli.main import cli
from obify.core.settings import Settings
from obify.shorts.manifest_builder import compile_shorts
from obify.shorts.package import package_shorts
from obify.shorts.planner import plan_shorts
from obify.shorts.qa import qa_shorts


def _write_video(base: Path) -> Path:
    video = base / "episode-01"
    (video / "assets" / "stills").mkdir(parents=True)
    (video / "assets" / "voiceover").mkdir(parents=True)
    (video / "assets" / "music").mkdir(parents=True)
    for path in (
        video / "assets" / "stills" / "s1.png",
        video / "assets" / "stills" / "s2.png",
        video / "assets" / "stills" / "s3.png",
        video / "assets" / "voiceover" / "s1.mp3",
        video / "assets" / "voiceover" / "s2.mp3",
        video / "assets" / "voiceover" / "s3.mp3",
        video / "assets" / "music" / "bed.mp3",
    ):
        path.write_bytes(b"asset")
    manifest = {
        "version": 1,
        "title": "Episode 01",
        "slug": "episode-01",
        "output": {
            "resolution": "1920x1080",
            "framerate": 30,
            "format": "mp4",
            "codec": "h264",
            "style": "documentary",
        },
        "scenes": [
            {
                "id": "scene_01",
                "duration_sec": 12,
                "title_card": "The first witness changed the timeline.",
                "voiceover": "assets/voiceover/s1.mp3",
                "visual": {"type": "still", "path": "assets/stills/s1.png"},
            },
            {
                "id": "scene_02",
                "duration_sec": 18,
                "text_overlays": [
                    {
                        "text": "The route was shorter than the statement claimed.",
                        "kind": "caption",
                    }
                ],
                "voiceover": "assets/voiceover/s2.mp3",
                "visual": {
                    "type": "still",
                    "path": "assets/stills/s2.png",
                    "edit": {"emphasis": "high"},
                },
            },
            {
                "id": "scene_03",
                "duration_sec": 20,
                "voiceover": "assets/voiceover/s3.mp3",
                "visual": {"type": "still", "path": "assets/stills/s3.png"},
            },
        ],
        "audio": {
            "music": [
                {
                    "path": "assets/music/bed.mp3",
                    "role": "bed",
                    "mix": {"role": "score", "base_gain_db": -18},
                }
            ],
            "voiceover_gain_db": 0,
        },
    }
    (video / "manifest.yaml").write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")
    return video


def test_plan_shorts_writes_ranked_candidates(tmp_path: Path):
    video = _write_video(tmp_path)

    result = plan_shorts(video, count=2, max_duration_sec=58, force=True)

    assert result.json_path.exists()
    assert result.markdown_path.exists()
    assert len(result.plan.candidates) == 2
    assert result.plan.candidates[0].id == "short-01"
    assert result.plan.candidates[0].duration_sec <= 58
    assert result.plan.candidates[0].source_scenes == ("scene_02", "scene_03")
    assert "route was shorter" in result.plan.candidates[0].hook


def test_compile_shorts_writes_vertical_manifest_and_copies_assets(tmp_path: Path):
    video = _write_video(tmp_path)
    plan_shorts(video, count=1, max_duration_sec=58, force=True)

    result = compile_shorts(video, force=True)

    manifest_path = result.outputs[0].manifest_path
    assert manifest_path.exists()
    data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    assert data["output"]["resolution"] == "1080x1920"
    assert data["output"]["style"] == "shorts"
    assert data["scenes"][0]["title_card"]["kind"] == "title"
    assert (result.outputs[0].short_dir / "assets" / "stills" / "s2.png").exists()
    assert (result.outputs[0].short_dir / "assets" / "voiceover" / "s2.mp3").exists()


def test_package_shorts_writes_upload_metadata(tmp_path: Path):
    video = _write_video(tmp_path)
    plan_shorts(video, count=1, max_duration_sec=58, force=True)
    compile_shorts(video, force=True)

    result = package_shorts(video, force=True)

    package = result.packages[0]
    assert package.package_json_path.exists()
    assert package.package_markdown_path.exists()
    data = yaml.safe_load(package.package_json_path.read_text(encoding="utf-8"))
    assert data["platform"] == "youtube_shorts"
    assert "#Shorts" in data["hashtags"]


def test_qa_shorts_reports_ok_with_mocked_media_checks(tmp_path: Path, monkeypatch):
    video = _write_video(tmp_path)
    plan_shorts(video, count=1, max_duration_sec=58, force=True)
    compiled = compile_shorts(video, force=True)
    short_dir = compiled.outputs[0].short_dir
    output = short_dir / "output" / "episode-01-short-01.mp4"
    output.parent.mkdir(parents=True)
    output.write_bytes(b"mp4")

    scene_list = SimpleNamespace(
        total_duration_sec=30.0,
        scenes=[
            SimpleNamespace(voiceover_path=Path("voice.mp3"), visuals=[object()]),
        ],
    )
    monkeypatch.setattr("obify.shorts.qa.assemble", lambda *_args, **_kwargs: scene_list)
    monkeypatch.setattr(
        "obify.shorts.qa.inspect_output",
        lambda *_args, **_kwargs: SimpleNamespace(checks=[]),
    )

    result = qa_shorts(video)

    assert result.ok
    assert result.report_path.exists()


def test_shorts_cli_plan_and_compile(tmp_path: Path):
    video = _write_video(tmp_path)
    runner = CliRunner()

    plan = runner.invoke(cli, ["shorts", "plan", str(video), "--count", "1", "--force"])
    assert plan.exit_code == 0, plan.output
    assert "Shorts plan ready" in plan.output

    compile_result = runner.invoke(cli, ["shorts", "compile", str(video), "--force"])
    assert compile_result.exit_code == 0, compile_result.output
    assert "Compiled 1 short manifest" in compile_result.output


class _FakeShortsProvider:
    def invoke_stage(self, agent_input, context):
        assert "shorts_editor" in str(agent_input["input"])
        return {
            "structured_response": {
                "stage": "shorts_editor",
                "summary": "Ranked Shorts candidates.",
                "data": {
                    "ranked_candidates": [
                        {
                            "id": "short-02",
                            "recommended": True,
                            "ai_score": 96,
                            "hook": "One shorter route exposed the whole timeline.",
                            "reason": "This has a cleaner contradiction and payoff.",
                            "title_options": [
                                "The Route That Broke The Story",
                                "One Detail Changed Everything",
                            ],
                            "cut_notes": ["Open on the route contradiction."],
                            "start_adjustment_sec": 1.0,
                            "end_adjustment_sec": -0.5,
                        },
                        {
                            "id": "short-01",
                            "recommended": True,
                            "ai_score": 88,
                            "hook": "The first witness changed the timeline.",
                            "reason": "Strong but less complete.",
                            "title_options": ["The Witness Who Changed The Timeline"],
                            "cut_notes": [],
                        },
                    ]
                },
            }
        }


def test_ai_strategy_reranks_and_enhances_candidates(tmp_path: Path):
    video = _write_video(tmp_path)

    result = plan_shorts(
        video,
        settings=Settings(),
        count=2,
        max_duration_sec=58,
        strategy="ai",
        ai_provider=_FakeShortsProvider(),
        force=True,
    )

    first = result.plan.candidates[0]
    assert result.plan.strategy == "ai"
    assert first.ai_score == 96
    assert first.hook == "One shorter route exposed the whole timeline."
    assert first.title_options[0] == "The Route That Broke The Story"
    assert first.cut_notes == ("Open on the route contradiction.",)
    assert first.start_adjustment_sec == 1.0
