import json
from pathlib import Path
from unittest.mock import patch

import yaml
from click.testing import CliRunner

from obify.cli.main import cli
from obify.core.settings import Settings
from obify.presentation.review import (
    approve_presentation_plan,
    assert_presentation_approved,
    inspect_presentation_review,
)
from obify.services.presentation import (
    prepare_presentation,
    presentation_history_path,
    render_presentation_preview,
    review_presentation,
)


def _write_manifest(video_dir: Path) -> None:
    video_dir.mkdir(parents=True)
    (video_dir / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "Documentary",
                "slug": "documentary",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "scenes": [
                    {
                        "id": "scene-01",
                        "duration_sec": 3,
                        "visual": {
                            "type": "generated_still",
                            "output": "assets/stills/scene-01.png",
                            "generation": {"prompt": "Archive photograph"},
                        },
                    }
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )


def test_prepare_presentation_writes_deterministic_fallback_artifacts(tmp_path: Path):
    video_dir = tmp_path / "video"
    _write_manifest(video_dir)

    result = prepare_presentation(video_dir, settings=Settings())

    assert result.qa.ok
    assert result.intent.metadata["source"] == "deterministic_fallback"
    assert result.plan.scenes[0].scene_id == "scene-01"
    assert result.plan.scenes[0].pattern == "full_frame_visual"
    assert [path.name for path in result.artifact_paths] == [
        "intent.json",
        "plan.json",
        "qa.json",
        "variation.json",
        "review.html",
    ]
    assert result.variation.summary().startswith("OK:")
    assert (video_dir / "cache" / "presentation" / "review.html").exists()


def test_prepare_presentation_uses_development_director_artifact(tmp_path: Path):
    video_dir = tmp_path / "video"
    _write_manifest(video_dir)
    artifact = video_dir / "cache" / "development" / "04-presentation-director.json"
    artifact.parent.mkdir(parents=True)
    artifact.write_text(
        json.dumps(
            {
                "stage": "presentation_director",
                "summary": "Archive framing.",
                "data": {
                    "version": 1,
                    "cache_version": "role-agent-development-v7",
                    "treatment": {
                        "template_family": "documentary",
                        "style_pack": "documentary_editorial",
                    },
                    "scenes": [
                        {
                            "scene_id": "scene-01",
                            "pattern": "archive_focus",
                            "intensity": "low",
                        }
                    ],
                },
            }
        ),
        encoding="utf-8",
    )

    result = prepare_presentation(video_dir, settings=Settings())

    assert result.intent.metadata["source"] == "development_pipeline"
    assert result.plan.scenes[0].pattern == "archive_focus"


def test_presentation_approval_is_invalidated_when_plan_changes(tmp_path: Path):
    video_dir = tmp_path / "video"
    _write_manifest(video_dir)
    prepare_presentation(video_dir, settings=Settings())

    approved = approve_presentation_plan(video_dir, reviewer="Editor")

    assert approved.approved
    assert approved.reviewer == "Editor"
    plan_path = video_dir / "cache" / "presentation" / "plan.json"
    plan_path.write_text(plan_path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    status = inspect_presentation_review(video_dir)
    assert not status.approved
    assert "presentation approval is stale" in status.issues

    try:
        assert_presentation_approved(video_dir)
    except ValueError as exc:
        assert "presentation is not approved" in str(exc)
    else:
        raise AssertionError("stale presentation approval should fail")


def test_presentation_cli_prepare_approve_and_status(tmp_path: Path):
    video_dir = tmp_path / "video"
    _write_manifest(video_dir)
    runner = CliRunner()

    prepared = runner.invoke(cli, ["presentation", "prepare", str(video_dir)])
    assert prepared.exit_code == 0, prepared.output
    assert "Presentation: documentary / documentary_editorial" in prepared.output

    approved = runner.invoke(
        cli,
        ["presentation", "approve", str(video_dir), "--reviewer", "Editor"],
    )
    assert approved.exit_code == 0, approved.output
    assert "approved: sha256:" in approved.output

    status = runner.invoke(cli, ["presentation", "status", str(video_dir)])
    assert status.exit_code == 0, status.output
    assert "Presentation status: approved" in status.output


def test_approve_presentation_records_channel_history(tmp_path: Path):
    channel = tmp_path / "channels" / "the-footnoted"
    video_dir = channel / "videos" / "episode-01"
    _write_manifest(video_dir)
    prepare_presentation(video_dir, settings=Settings())
    runner = CliRunner()

    approved = runner.invoke(cli, ["presentation", "approve", str(video_dir)])

    assert approved.exit_code == 0, approved.output
    history = json.loads(presentation_history_path(video_dir).read_text(encoding="utf-8"))
    assert history["episodes"][0]["episode_id"] == "episode-01"
    assert history["episodes"][0]["style_pack"] == "documentary_editorial"
    assert history["episodes"][0]["patterns"]


def test_prepare_presentation_uses_channel_history_for_variation(tmp_path: Path):
    channel = tmp_path / "channels" / "the-footnoted"
    first = channel / "videos" / "episode-01"
    second = channel / "videos" / "episode-02"
    _write_manifest(first)
    _write_manifest(second)
    history_path = presentation_history_path(first)
    history_path.parent.mkdir(parents=True)
    history_path.write_text(
        json.dumps(
            {
                "episodes": [
                    {
                        "episode_id": "a",
                        "patterns": ["full_frame_visual"],
                        "style_pack": "documentary_editorial",
                    },
                    {
                        "episode_id": "b",
                        "patterns": ["full_frame_visual"],
                        "style_pack": "documentary_editorial",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )

    result = prepare_presentation(second, settings=Settings())

    assert result.plan.scenes[0].pattern != "full_frame_visual"
    assert result.plan.metadata["recent_pattern_usage"]["full_frame_visual"] == 2


def test_render_presentation_preview_exports_props_and_still(tmp_path: Path):
    video_dir = tmp_path / "video"
    _write_manifest(video_dir)
    image = video_dir / "assets" / "stills" / "scene-01.png"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"image")

    def fake_still(self, props_path, output_path, *, public_dir, frame):
        del self
        assert props_path == video_dir / "cache" / "render" / "remotion" / "props.json"
        assert public_dir == video_dir
        assert frame == 15
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"preview")
        return output_path

    with patch(
        "obify.services.presentation.RemotionRenderer.render_preview_still",
        new=fake_still,
    ):
        result = render_presentation_preview(video_dir, settings=Settings(), frame=15)

    assert result.props_path.exists()
    assert result.preview_path.read_bytes() == b"preview"


def test_review_presentation_renders_multiple_frames_and_contact_sheet(tmp_path: Path):
    video_dir = tmp_path / "video"
    _write_manifest(video_dir)
    image = video_dir / "assets" / "stills" / "scene-01.png"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"image")
    rendered: list[int] = []

    def fake_still(self, props_path, output_path, *, public_dir, frame):
        del self, props_path, public_dir
        rendered.append(frame)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(f"preview {frame}".encode("utf-8"))
        return output_path

    with patch(
        "obify.services.presentation.RemotionRenderer.render_preview_still",
        new=fake_still,
    ):
        result = review_presentation(video_dir, settings=Settings(), frames=(0, 15, 89))

    assert rendered == [0, 15, 89]
    assert len(result.preview_paths) == 3
    assert result.contact_sheet_path.exists()
    assert "frame-000015.png" in result.contact_sheet_path.read_text(encoding="utf-8")


def test_presentation_review_cli_writes_contact_sheet(tmp_path: Path):
    video_dir = tmp_path / "video"
    _write_manifest(video_dir)
    image = video_dir / "assets" / "stills" / "scene-01.png"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"image")

    def fake_still(self, props_path, output_path, *, public_dir, frame):
        del self, props_path, public_dir, frame
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"preview")
        return output_path

    with patch(
        "obify.services.presentation.RemotionRenderer.render_preview_still",
        new=fake_still,
    ):
        result = CliRunner().invoke(
            cli,
            ["presentation", "review", str(video_dir), "--frames", "0,15"],
        )

    assert result.exit_code == 0, result.output
    assert "contact sheet:" in result.output
    assert (video_dir / "cache" / "presentation" / "contact-sheet.html").exists()
