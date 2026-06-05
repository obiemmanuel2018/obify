import json
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml
from click.testing import CliRunner

from obify.cli.main import cli
from obify.core.settings import Settings
from obify.core.transcription import Word
from obify.generation.timing import VoiceoverAlignmentEntry, write_voiceover_alignment_cache
from obify.presentation.review import assert_presentation_prepared, inspect_presentation_review
from obify.services.presentation import (
    prepare_presentation,
    presentation_history_path,
    qa_presentation,
    refresh_presentation_contract,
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


def test_prepare_presentation_writes_operating_contract_for_news(tmp_path: Path):
    video_dir = tmp_path / "video"
    _write_manifest(video_dir)
    artifact = video_dir / "cache" / "development" / "04-presentation-director.json"
    artifact.parent.mkdir(parents=True)
    artifact.write_text(
        json.dumps(
            {
                "stage": "presentation_director",
                "summary": "News framing.",
                "data": {
                    "version": 1,
                    "treatment": {
                        "template_family": "news",
                        "style_pack": "news_editorial",
                    },
                    "scenes": [
                        {
                            "scene_id": "scene-01",
                            "pattern": "headline_card",
                            "intensity": "medium",
                            "props": {
                                "title": "Control follows the company",
                                "caption": "US AI-chip controls",
                            },
                        }
                    ],
                },
            }
        ),
        encoding="utf-8",
    )

    result = prepare_presentation(video_dir, settings=Settings())

    assert result.contract is not None
    assert "contract.json" in [path.name for path in result.artifact_paths]
    payload = json.loads((video_dir / "cache" / "presentation" / "contract.json").read_text(encoding="utf-8"))
    assert payload["content_mode"] == "news"
    assert payload["format_profile"] == "reported_update"
    assert payload["communication"]["scenes"][0]["jobs"][0]["type"] == "headline"
    assert payload["communication"]["scenes"][0]["jobs"][1]["type"] == "verified_claim"
    assert payload["layout"]["scenes"][0]["elements"][0]["zone_id"] == "headline_main"


def test_prepare_presentation_normalizes_news_events_into_contract_jobs(tmp_path: Path):
    video_dir = tmp_path / "video"
    _write_manifest(video_dir)
    image = video_dir / "assets" / "stills" / "scene-01.png"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"image")
    artifact = video_dir / "cache" / "development" / "04-presentation-director.json"
    artifact.parent.mkdir(parents=True)
    artifact.write_text(
        json.dumps(
            {
                "stage": "presentation_director",
                "summary": "News event framing.",
                "data": {
                    "version": 1,
                    "treatment": {
                        "template_family": "news",
                        "style_pack": "news_editorial",
                    },
                    "scenes": [
                        {
                            "scene_id": "scene-01",
                            "pattern": "headline_card",
                            "intensity": "medium",
                            "props": {
                                "title": "Control follows the company",
                            },
                            "events": [
                                {
                                    "id": "scene-01-source",
                                    "anchor": "company",
                                    "component": "source_lower_third",
                                    "duration_sec": 1.0,
                                    "props": {
                                        "source": "Reuters",
                                        "context": "Commerce guidance update",
                                    },
                                },
                                {
                                    "id": "scene-01-fact",
                                    "anchor": "control",
                                    "component": "fact_card",
                                    "duration_sec": 1.0,
                                    "props": {
                                        "value": "AI chips",
                                        "label": "controls tightened",
                                    },
                                    "metadata": {
                                        "claim_id": "claim_29",
                                        "source_id": "source_29",
                                    },
                                },
                            ],
                        }
                    ],
                },
            }
        ),
        encoding="utf-8",
    )
    write_voiceover_alignment_cache(
        video_dir,
        [
            VoiceoverAlignmentEntry(
                scene_id="scene-01",
                voiceover="assets/voiceover/scene-01.mp3",
                duration_sec=3.0,
                words=(
                    Word(start=0.0, end=0.4, text="Control"),
                    Word(start=0.4, end=0.8, text="follows"),
                    Word(start=0.8, end=1.2, text="the"),
                    Word(start=1.2, end=1.6, text="company."),
                ),
            )
        ],
    )

    result = prepare_presentation(video_dir, settings=Settings())

    assert result.contract is not None
    payload = json.loads((video_dir / "cache" / "presentation" / "contract.json").read_text(encoding="utf-8"))
    jobs = payload["communication"]["scenes"][0]["jobs"]
    assert [job["type"] for job in jobs] == [
        "headline",
        "source_citation",
        "verified_claim",
    ]
    assert jobs[1]["text"] == "Reuters: Commerce guidance update"
    assert jobs[1]["source_ids"] == ["scene-01-scene-01-source-source"]
    assert jobs[2]["claim_ids"] == ["claim_29"]
    assert jobs[2]["source_ids"] == ["source_29"]
    assert jobs[2]["metadata"]["source_event_id"] == "scene-01-fact"


def test_refresh_presentation_contract_rebuilds_stale_news_contract(tmp_path: Path):
    video_dir = tmp_path / "video"
    _write_manifest(video_dir)
    artifact = video_dir / "cache" / "development" / "04-presentation-director.json"
    artifact.parent.mkdir(parents=True)
    artifact.write_text(
        json.dumps(
            {
                "stage": "presentation_director",
                "summary": "News framing.",
                "data": {
                    "version": 1,
                    "treatment": {
                        "template_family": "news",
                        "style_pack": "news_editorial",
                    },
                    "scenes": [
                        {
                            "scene_id": "scene-01",
                            "pattern": "headline_card",
                            "intensity": "medium",
                            "props": {
                                "title": "Control follows the company",
                                "caption": "US AI-chip controls",
                            },
                        }
                    ],
                },
            }
        ),
        encoding="utf-8",
    )
    prepare_presentation(video_dir, settings=Settings())
    contract_path = video_dir / "cache" / "presentation" / "contract.json"
    contract_path.write_text(json.dumps({"version": 1, "stale": True}), encoding="utf-8")

    result = refresh_presentation_contract(video_dir, settings=Settings())

    payload = json.loads(contract_path.read_text(encoding="utf-8"))
    assert result.contract_path == contract_path
    assert payload["draft"]["metadata"]["news_tone"] == "general"
    assert payload["layout"]["metadata"]["news_tone"] == "general"
    assert payload["layout"]["scenes"][0]["elements"][0]["zone_id"] == "headline_main"


def test_prepare_presentation_adds_default_for_synthetic_channel_announcement(
    tmp_path: Path,
):
    video_dir = tmp_path / "video"
    _write_manifest(video_dir)
    manifest_path = video_dir / "manifest.yaml"
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    manifest["scenes"].insert(
        1,
        {
            "id": "channel_announcement",
            "duration_sec": 3,
            "visual": {
                "type": "still",
                "path": "assets/brand/ident.png",
            },
        },
    )
    manifest_path.write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")
    artifact = video_dir / "cache" / "development" / "04-presentation-director.json"
    artifact.parent.mkdir(parents=True)
    artifact.write_text(
        json.dumps(
            {
                "stage": "presentation_director",
                "summary": "Authored scene framing.",
                "data": {
                    "version": 1,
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

    assert [scene.scene_id for scene in result.plan.scenes] == [
        "scene-01",
        "channel_announcement",
    ]
    assert result.plan.scenes[1].pattern == "full_frame_visual"
    assert result.intent.metadata["synthetic_scene_defaults"] == ["channel_announcement"]


def test_prepare_presentation_uses_semantic_quote_props_for_pattern_compatibility(
    tmp_path: Path,
):
    video_dir = tmp_path / "video"
    _write_manifest(video_dir)
    artifact = video_dir / "cache" / "development" / "04-presentation-director.json"
    artifact.parent.mkdir(parents=True)
    artifact.write_text(
        json.dumps(
            {
                "stage": "presentation_director",
                "summary": "Quote emphasis.",
                "data": {
                    "version": 1,
                    "treatment": {
                        "template_family": "documentary",
                        "style_pack": "documentary_editorial",
                    },
                    "scenes": [
                        {
                            "scene_id": "scene-01",
                            "pattern": "kinetic_quote",
                            "intensity": "medium",
                            "props": {
                                "quote": "The records disappeared before anyone asked why.",
                                "attribution": "Archive interview, 1987",
                            },
                        }
                    ],
                },
            }
        ),
        encoding="utf-8",
    )

    result = prepare_presentation(video_dir, settings=Settings())

    assert result.plan.scenes[0].pattern == "kinetic_quote"
    assert result.plan.scenes[0].props["attribution"] == "Archive interview, 1987"


def test_prepare_presentation_resolves_director_events_from_voiceover_alignment(
    tmp_path: Path,
):
    video_dir = tmp_path / "video"
    _write_manifest(video_dir)
    image = video_dir / "assets" / "stills" / "scene-01.png"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"image")
    artifact = video_dir / "cache" / "development" / "04-presentation-director.json"
    artifact.parent.mkdir(parents=True)
    artifact.write_text(
        json.dumps(
            {
                "stage": "presentation_director",
                "summary": "Voiceover anchored emphasis.",
                "data": {
                    "version": 1,
                    "treatment": {
                        "template_family": "documentary",
                        "style_pack": "documentary_editorial",
                    },
                    "scenes": [
                        {
                            "scene_id": "scene-01",
                            "pattern": "full_frame_visual",
                            "intensity": "medium",
                            "events": [
                                {
                                    "id": "scene-01-event-01",
                                    "anchor": "loved money",
                                    "component": "kinetic_quote",
                                    "duration_sec": 1.0,
                                    "props": {"quote": "but loved money"},
                                }
                            ],
                        }
                    ],
                },
            }
        ),
        encoding="utf-8",
    )
    write_voiceover_alignment_cache(
        video_dir,
        [
            VoiceoverAlignmentEntry(
                scene_id="scene-01",
                voiceover="assets/voiceover/scene-01.mp3",
                duration_sec=3.0,
                words=(
                    Word(start=0.0, end=0.5, text="Judas"),
                    Word(start=0.5, end=1.0, text="loved"),
                    Word(start=1.0, end=1.5, text="money."),
                ),
            )
        ],
    )

    result = prepare_presentation(video_dir, settings=Settings())

    assert len(result.plan.events) == 1
    event = result.plan.events[0]
    assert event.scene_id == "scene-01"
    assert event.component == "kinetic_quote"
    assert event.from_frame == 15
    assert event.duration_in_frames == 30
    assert event.metadata["resolution"] == "voiceover_phrase"


def test_prepare_presentation_validates_cached_director_props(tmp_path: Path):
    video_dir = tmp_path / "video"
    _write_manifest(video_dir)
    artifact = video_dir / "cache" / "development" / "04-presentation-director.json"
    artifact.parent.mkdir(parents=True)
    artifact.write_text(
        json.dumps(
            {
                "stage": "presentation_director",
                "summary": "Invalid quote emphasis.",
                "data": {
                    "version": 1,
                    "treatment": {
                        "template_family": "documentary",
                        "style_pack": "documentary_editorial",
                    },
                    "scenes": [
                        {
                            "scene_id": "scene-01",
                            "pattern": "kinetic_quote",
                            "props": {"css": "position: absolute"},
                        }
                    ],
                },
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="unsupported props: css"):
        prepare_presentation(video_dir, settings=Settings())


def test_presentation_status_requires_plan(tmp_path: Path):
    video_dir = tmp_path / "video"
    _write_manifest(video_dir)

    status = inspect_presentation_review(video_dir)
    assert not status.ready
    assert status.readiness == "not_prepared"
    assert "cache/presentation/plan.json is missing" in status.issues

    prepare_presentation(video_dir, settings=Settings())
    status = inspect_presentation_review(video_dir)
    assert status.ready
    assert status.readiness == "needs_review"
    assert status.plan_hash is not None

    assert_presentation_prepared(video_dir)


def test_presentation_status_reports_soft_risk_without_blocking(tmp_path: Path):
    video_dir = tmp_path / "video"
    _write_manifest(video_dir)
    presentation_dir = video_dir / "cache" / "presentation"
    presentation_dir.mkdir(parents=True)
    (presentation_dir / "plan.json").write_text("{}", encoding="utf-8")
    (presentation_dir / "qa.json").write_text(
        json.dumps({"errors": 0, "warnings": 12}),
        encoding="utf-8",
    )
    (presentation_dir / "contract.json").write_text("{}", encoding="utf-8")
    (presentation_dir / "review.html").write_text("<html></html>", encoding="utf-8")
    (presentation_dir / "contact-sheet.html").write_text("<html></html>", encoding="utf-8")

    status = inspect_presentation_review(video_dir)

    assert status.ready
    assert status.readiness == "risky"
    assert status.qa_errors == 0
    assert status.qa_warnings == 12
    assert status.contract_exists
    assert status.contact_sheet_exists


def test_presentation_cli_prepare_and_status(tmp_path: Path):
    video_dir = tmp_path / "video"
    _write_manifest(video_dir)
    runner = CliRunner()

    prepared = runner.invoke(cli, ["presentation", "prepare", str(video_dir)])
    assert prepared.exit_code == 0, prepared.output
    assert "Presentation: documentary / documentary_editorial" in prepared.output

    status = runner.invoke(cli, ["presentation", "status", str(video_dir)])
    assert status.exit_code == 0, status.output
    assert "Presentation status: needs_review" in status.output
    assert "plan.json: yes" in status.output
    assert "review.html: yes" in status.output


def test_presentation_cli_refresh_contract(tmp_path: Path):
    video_dir = tmp_path / "video"
    _write_manifest(video_dir)
    artifact = video_dir / "cache" / "development" / "04-presentation-director.json"
    artifact.parent.mkdir(parents=True)
    artifact.write_text(
        json.dumps(
            {
                "stage": "presentation_director",
                "summary": "News framing.",
                "data": {
                    "version": 1,
                    "treatment": {
                        "template_family": "news",
                        "style_pack": "news_editorial",
                    },
                    "scenes": [
                        {
                            "scene_id": "scene-01",
                            "pattern": "headline_card",
                            "intensity": "medium",
                            "props": {"title": "Control follows the company"},
                        }
                    ],
                },
            }
        ),
        encoding="utf-8",
    )
    runner = CliRunner()
    prepared = runner.invoke(cli, ["presentation", "prepare", str(video_dir)])
    assert prepared.exit_code == 0, prepared.output
    contract_path = video_dir / "cache" / "presentation" / "contract.json"
    contract_path.write_text(json.dumps({"version": 1, "stale": True}), encoding="utf-8")

    refreshed = runner.invoke(cli, ["presentation", "refresh-contract", str(video_dir)])

    assert refreshed.exit_code == 0, refreshed.output
    assert "Presentation contract: news / reported_update" in refreshed.output
    payload = json.loads(contract_path.read_text(encoding="utf-8"))
    assert payload["draft"]["metadata"]["news_tone"] == "general"


def test_review_presentation_records_channel_history(tmp_path: Path):
    channel = tmp_path / "channels" / "the-footnoted"
    video_dir = channel / "videos" / "episode-01"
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
        result = review_presentation(video_dir, settings=Settings(), frames=(0,))

    assert result.review.ready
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
        assert public_dir == video_dir / "assets" / "stills"
        assert frame == 15
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"preview")
        return output_path

    with patch(
        "obify.services.presentation.RemotionRenderer.render_preview_still",
        new=fake_still,
    ):
        events: list[str] = []
        result = render_presentation_preview(
            video_dir,
            settings=Settings(),
            frame=15,
            status_cb=events.append,
        )

    assert result.props_path.exists()
    assert result.public_dir == video_dir / "assets" / "stills"
    assert result.preview_path.read_bytes() == b"preview"
    assert events == [
        "preparing presentation plan",
        "assembling manifest timeline",
        "exporting Remotion props",
        "rendering preview frame 15",
    ]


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
        events: list[str] = []
        result = review_presentation(
            video_dir,
            settings=Settings(),
            frames=(0, 15, 89),
            status_cb=events.append,
        )

    assert rendered == [0, 15, 89]
    assert result.public_dir == video_dir / "assets" / "stills"
    assert len(result.preview_paths) == 3
    assert result.contact_sheet_path.exists()
    contact_sheet = result.contact_sheet_path.read_text(encoding="utf-8")
    assert "frame-000015.png" in contact_sheet
    assert "Rendered Frames" in contact_sheet
    assert "QA Issues" in contact_sheet
    assert "Copy Audit" in contact_sheet
    assert "Layout Audit" in contact_sheet
    assert events == [
        "preparing presentation plan",
        "assembling manifest timeline",
        "exporting Remotion props",
        "rendering 3 preview frame(s): 0, 15, 89",
        "rendering preview frame 1/3 (frame 0)",
        "rendering preview frame 2/3 (frame 15)",
        "rendering preview frame 3/3 (frame 89)",
        "writing presentation contact sheet",
        "checking presentation plan status",
    ]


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
    assert "[presentation] preparing presentation plan" in result.output
    assert "[presentation] rendering preview frame 1/2 (frame 0)" in result.output
    assert "[presentation] rendering preview frame 2/2 (frame 15)" in result.output
    assert "public dir:" in result.output
    assert "contact sheet:" in result.output
    assert (video_dir / "cache" / "presentation" / "contact-sheet.html").exists()


def test_qa_presentation_packages_stills_clip_and_summary(tmp_path: Path):
    video_dir = tmp_path / "video"
    _write_manifest(video_dir)
    image = video_dir / "assets" / "stills" / "scene-01.png"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"image")
    rendered_stills: list[int] = []
    rendered_clips: list[tuple[int, int]] = []

    def fake_still(self, props_path, output_path, *, public_dir, frame):
        del self, props_path, public_dir
        rendered_stills.append(frame)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(f"preview {frame}".encode("utf-8"))
        return output_path

    def fake_clip(self, props_path, output_path, *, public_dir, frames):
        del self, props_path, public_dir
        rendered_clips.append(frames)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"clip")
        return output_path

    with patch("obify.services.presentation.RemotionRenderer.render_preview_still", new=fake_still):
        with patch("obify.services.presentation.RemotionRenderer.render_preview_clip", new=fake_clip):
            result = qa_presentation(
                video_dir,
                settings=Settings(),
                frames=(0, 15),
                clip_frames=(10, 40),
            )

    assert rendered_stills == [0, 15]
    assert rendered_clips == [(10, 40)]
    assert result.preview_clip_path is not None
    assert result.preview_frames == (0, 15)
    assert result.preview_clip_frames == (10, 40)
    assert result.preview_clip_path.read_bytes() == b"clip"
    summary = json.loads(result.summary_path.read_text(encoding="utf-8"))
    assert summary["ok"] is True
    assert summary["preview_frames"] == [0, 15]
    assert summary["preview_clip_path"] == str(result.preview_clip_path)
    assert summary["preview_clip_frames"] == [10, 40]
    assert summary["public_dir"] == str(video_dir / "assets" / "stills")
    contact_sheet = result.contact_sheet_path.read_text(encoding="utf-8")
    assert "Motion Preview" in contact_sheet
    assert "clip-000010-000040.mp4" in contact_sheet
    assert "Render Artifacts" in contact_sheet
    assert "qa-bundle.json" in contact_sheet
    assert "public dir" in contact_sheet
    assert str(video_dir / "assets" / "stills") in contact_sheet


def test_qa_presentation_auto_selects_contract_overlay_timing(tmp_path: Path):
    video_dir = tmp_path / "video"
    _write_manifest(video_dir)
    manifest_path = video_dir / "manifest.yaml"
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    manifest["scenes"][0]["duration_sec"] = 12
    manifest_path.write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")
    image = video_dir / "assets" / "stills" / "scene-01.png"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"image")
    artifact = video_dir / "cache" / "development" / "04-presentation-director.json"
    artifact.parent.mkdir(parents=True)
    artifact.write_text(
        json.dumps(
            {
                "stage": "presentation_director",
                "summary": "News event framing.",
                "data": {
                    "version": 1,
                    "treatment": {
                        "template_family": "news",
                        "style_pack": "news_editorial",
                    },
                    "scenes": [
                        {
                            "scene_id": "scene-01",
                            "pattern": "headline_card",
                            "intensity": "medium",
                            "props": {"title": "Control follows the company"},
                            "events": [
                                {
                                    "id": "scene-01-policy",
                                    "anchor": "policy",
                                    "component": "fact_card",
                                    "duration_sec": 1.0,
                                    "props": {
                                        "value": "New policy",
                                        "label": "announced after market close",
                                    },
                                }
                            ],
                        }
                    ],
                },
            }
        ),
        encoding="utf-8",
    )
    write_voiceover_alignment_cache(
        video_dir,
        [
            VoiceoverAlignmentEntry(
                scene_id="scene-01",
                voiceover="assets/voiceover/scene-01.mp3",
                duration_sec=12.0,
                words=(
                    Word(start=0.0, end=0.3, text="A"),
                    Word(start=6.0, end=6.4, text="policy"),
                    Word(start=6.4, end=6.9, text="shift"),
                ),
            )
        ],
    )
    rendered_stills: list[int] = []
    rendered_clips: list[tuple[int, int]] = []

    def fake_still(self, props_path, output_path, *, public_dir, frame):
        del self, props_path, public_dir
        rendered_stills.append(frame)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(f"preview {frame}".encode("utf-8"))
        return output_path

    def fake_clip(self, props_path, output_path, *, public_dir, frames):
        del self, props_path, public_dir
        rendered_clips.append(frames)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"clip")
        return output_path

    with patch("obify.services.presentation.RemotionRenderer.render_preview_still", new=fake_still):
        with patch("obify.services.presentation.RemotionRenderer.render_preview_clip", new=fake_clip):
            result = qa_presentation(video_dir, settings=Settings())

    assert rendered_stills == list(result.preview_frames)
    assert rendered_stills[0] == 0
    assert rendered_stills[-1] == 359
    assert 180 not in rendered_stills
    assert rendered_clips == [result.preview_clip_frames]
    assert result.preview_clip_frames is not None
    assert result.preview_clip_frames[0] > 0
    assert result.preview_clip_frames[1] > 180
    summary = json.loads(result.summary_path.read_text(encoding="utf-8"))
    assert summary["preview_frames"] == list(result.preview_frames)
    assert summary["preview_clip_frames"] == list(result.preview_clip_frames)


def test_presentation_qa_cli_writes_bundle(tmp_path: Path):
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

    def fake_clip(self, props_path, output_path, *, public_dir, frames):
        del self, props_path, public_dir, frames
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"clip")
        return output_path

    with patch("obify.services.presentation.RemotionRenderer.render_preview_still", new=fake_still):
        with patch("obify.services.presentation.RemotionRenderer.render_preview_clip", new=fake_clip):
            result = CliRunner().invoke(
                cli,
                [
                    "presentation",
                    "qa",
                    str(video_dir),
                    "--frames",
                    "0,15",
                    "--clip-frames",
                    "10-40",
                ],
            )

    assert result.exit_code == 0, result.output
    assert "Presentation QA:" in result.output
    assert "preview clip:" in result.output
    assert "summary:" in result.output
    assert (video_dir / "cache" / "presentation" / "qa-bundle.json").exists()


def test_prepare_news_review_sheet_includes_contract_audit(tmp_path: Path):
    video_dir = tmp_path / "video"
    _write_manifest(video_dir)
    artifact = video_dir / "cache" / "development" / "04-presentation-director.json"
    artifact.parent.mkdir(parents=True)
    artifact.write_text(
        json.dumps(
            {
                "stage": "presentation_director",
                "summary": "News framing.",
                "data": {
                    "version": 1,
                    "treatment": {
                        "template_family": "news",
                        "style_pack": "news_editorial",
                    },
                    "scenes": [
                        {
                            "scene_id": "scene-01",
                            "pattern": "headline_card",
                            "intensity": "medium",
                            "props": {
                                "title": "Control follows the company",
                                "caption": "US AI-chip controls",
                            },
                        }
                    ],
                },
            }
        ),
        encoding="utf-8",
    )

    prepare_presentation(video_dir, settings=Settings())

    review = (video_dir / "cache" / "presentation" / "review.html").read_text(encoding="utf-8")
    assert "QA Issues" in review
    assert "Copy Audit" in review
    assert "Layout Audit" in review
    assert "US AI-chip controls" in review
