from pathlib import Path

import yaml

from obify.mcp import tools


class _FakeStoryDevelopmentAgent:
    def __init__(self, settings):
        self.settings = settings

    def develop(self, request):
        from obify.planning.development import develop_story

        return develop_story(request, settings=self.settings)


def _stub_story_development_agent(monkeypatch):
    monkeypatch.setattr(
        "obify.services.scripts.StoryDevelopmentService",
        _FakeStoryDevelopmentAgent,
    )


def test_mcp_initialize_config_creates_settings_and_env_template(tmp_path: Path):
    config_dir = tmp_path / "config"
    content_root = tmp_path / "content"

    result = tools.initialize_config(
        config_dir=str(config_dir),
        content_root=str(content_root),
    )

    assert result["ok"] is True
    assert result["settings_path"] == str(config_dir / "settings.yaml")
    assert result["env_path"] == str(config_dir / ".env")
    assert (config_dir / "settings.yaml").exists()
    assert (config_dir / ".env").exists()
    assert (content_root / "channels").is_dir()
    data = yaml.safe_load((config_dir / "settings.yaml").read_text(encoding="utf-8"))
    assert data["content_root"] == content_root.as_posix()
    assert data["generation"]["providers"]["elevenlabs"]["api_key_env"] == "ELEVENLABS_API_KEY"
    assert "Run generation_readiness before paid generation." in result["next_steps"]


def _write_project(video: Path) -> None:
    channel = video.parents[1]
    channel.mkdir(parents=True, exist_ok=True)
    (channel / "channel.yaml").write_text(
        yaml.safe_dump(
            {
                "name": "The Footnoted",
                "defaults": {
                    "generation": {
                        "defaults": {
                            "voiceover": {"provider": "fake", "model": "voice"},
                            "stills": {"provider": "fake", "model": "image"},
                            "motion": {"provider": "fake", "model": "motion"},
                        }
                    }
                },
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    video.mkdir(parents=True, exist_ok=True)
    (video / "story.md").write_text(
        """---
title: The Gate
---

A widow stood at the gate with two sticks and one final decision.
""",
        encoding="utf-8",
    )
    (video / "obify.yaml").write_text(
        yaml.safe_dump({"title": "Episode 04", "slug": "episode-04"}, sort_keys=False),
        encoding="utf-8",
    )


def _write_generated_manifest(video: Path) -> None:
    video.mkdir(parents=True, exist_ok=True)
    (video / "assets" / "voiceover").mkdir(parents=True, exist_ok=True)
    (video / "assets" / "stills").mkdir(parents=True, exist_ok=True)
    (video / "assets" / "stills" / "scene-01.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (video / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "Generated Video",
                "slug": "generated-video",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "scenes": [
                    {
                        "id": "scene-01",
                        "voiceover": {
                            "type": "generated",
                            "output": "assets/voiceover/scene-01.mp3",
                            "generation": {
                                "provider": "fake",
                                "text": "A calm production test.",
                            },
                        },
                        "visual": {
                            "type": "still",
                            "path": "assets/stills/scene-01.png",
                        },
                    }
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )


def test_mcp_authoring_tools_create_channel_episode_and_story(tmp_path: Path, monkeypatch):
    _stub_story_development_agent(monkeypatch)
    content_root = tmp_path / "content"

    empty = tools.list_channels(content_root=str(content_root))
    assert empty["ok"], empty
    assert empty["channels"] == []

    created_channel = tools.create_channel(
        "the-footnoted",
        name="The Footnoted",
        content_root=str(content_root),
    )
    assert created_channel["ok"], created_channel
    channel = content_root / "channels" / "the-footnoted"
    assert (channel / "channel.yaml").exists()
    assert (channel / "videos").is_dir()

    channels = tools.list_channels(content_root=str(content_root))
    assert channels["ok"], channels
    assert channels["channel_count"] == 1
    assert channels["channels"][0]["slug"] == "the-footnoted"

    status = tools.channel_status("the-footnoted", content_root=str(content_root))
    assert status["ok"], status
    assert status["channel"]["episode_count"] == 0

    created_episode = tools.create_episode(
        "the-footnoted",
        "Daniel in Babylon",
        episode_slug="episode-11-daniel-in-babylon",
        story="---\ntitle: Daniel in Babylon\n---\n\nDaniel enters Babylon with a quiet resolve.",
        content_root=str(content_root),
    )
    assert created_episode["ok"], created_episode
    video = channel / "videos" / "episode-11-daniel-in-babylon"
    assert (video / "story.md").exists()
    assert (video / "obify.yaml").exists()
    assert not (video / "script.md").exists()
    assert not (video / "manifest.yaml").exists()

    episodes = tools.list_episodes("the-footnoted", content_root=str(content_root))
    assert episodes["ok"], episodes
    assert episodes["episode_count"] == 1
    assert episodes["episodes"][0]["story_exists"] is True
    assert episodes["episodes"][0]["script_exists"] is False

    blocked = tools.write_story(
        "episode-11-daniel-in-babylon",
        "replacement",
        content_root=str(content_root),
    )
    assert not blocked["ok"]
    assert blocked["error"]["code"] == "FileExistsError"

    replaced = tools.write_story(
        "episode-11-daniel-in-babylon",
        "---\ntitle: Daniel in Babylon\n---\n\nA better story for production.",
        force=True,
        content_root=str(content_root),
    )
    assert replaced["ok"], replaced
    assert replaced["replaced_existing"] is True

    developed = tools.develop_script(
        "episode-11-daniel-in-babylon",
        content_root=str(content_root),
    )
    assert developed["ok"], developed
    assert (video / "script.md").exists()


def test_mcp_authoring_tools_rename_and_update_metadata(tmp_path: Path):
    content_root = tmp_path / "content"
    created_channel = tools.create_channel(
        "draft-channel",
        name="Draft Channel",
        content_root=str(content_root),
    )
    assert created_channel["ok"], created_channel

    updated_channel = tools.update_channel_metadata(
        "draft-channel",
        name="Renamed Channel",
        content_root=str(content_root),
    )
    assert updated_channel["ok"], updated_channel
    channel_config = yaml.safe_load(
        (content_root / "channels" / "draft-channel" / "channel.yaml").read_text(encoding="utf-8")
    )
    assert channel_config["name"] == "Renamed Channel"

    renamed_channel = tools.rename_channel(
        "draft-channel",
        "final-channel",
        new_name="Final Channel",
        content_root=str(content_root),
    )
    assert renamed_channel["ok"], renamed_channel
    assert not (content_root / "channels" / "draft-channel").exists()
    channel = content_root / "channels" / "final-channel"
    assert channel.exists()

    created_episode = tools.create_episode(
        "final-channel",
        "Original Episode",
        episode_slug="episode-original",
        content_root=str(content_root),
    )
    assert created_episode["ok"], created_episode

    updated_episode = tools.update_episode_metadata(
        "episode-original",
        title="Updated Episode",
        content_root=str(content_root),
    )
    assert updated_episode["ok"], updated_episode
    episode = channel / "videos" / "episode-original"
    config = yaml.safe_load((episode / "obify.yaml").read_text(encoding="utf-8"))
    assert config["title"] == "Updated Episode"

    renamed_clean_episode = tools.rename_episode(
        "episode-original",
        "episode-final",
        content_root=str(content_root),
    )
    assert renamed_clean_episode["ok"], renamed_clean_episode
    assert not episode.exists()
    final_episode = channel / "videos" / "episode-final"
    assert final_episode.exists()

    (final_episode / "script.md").write_text("## Scene 01\n\nVoiceover:\nTest.\n\nVisual:\nTest.", encoding="utf-8")

    blocked = tools.rename_episode(
        "episode-final",
        "episode-revised",
        content_root=str(content_root),
    )
    assert not blocked["ok"]
    assert blocked["error"]["code"] == "AuthoringError"
    assert "force=True" in blocked["error"]["message"]

    renamed_episode = tools.rename_episode(
        "episode-final",
        "episode-revised",
        new_title="Final Episode",
        force=True,
        content_root=str(content_root),
    )
    assert renamed_episode["ok"], renamed_episode
    assert not final_episode.exists()
    revised_episode = channel / "videos" / "episode-revised"
    assert revised_episode.exists()
    config = yaml.safe_load((revised_episode / "obify.yaml").read_text(encoding="utf-8"))
    assert config["slug"] == "episode-revised"
    assert config["title"] == "Final Episode"


def test_mcp_tools_prepare_project_from_story(tmp_path: Path, monkeypatch):
    _stub_story_development_agent(monkeypatch)
    content_root = tmp_path / "content"
    video = content_root / "channels" / "the-footnoted" / "videos" / "episode-04"
    _write_project(video)

    resolved = tools.resolve_project("episode-04", content_root=str(content_root))
    assert resolved["ok"]
    assert resolved["video_dir"] == str(video)

    story = tools.read_story("episode-04", content_root=str(content_root))
    assert story["ok"]
    assert "two sticks" in story["content"]

    developed = tools.develop_script(
        "episode-04",
        content_root=str(content_root),
    )
    assert developed["ok"], developed
    assert developed["wrote"]
    assert developed["scene_count"] == 1
    assert (video / "script.md").exists()

    validation = tools.validate_script("episode-04", content_root=str(content_root))
    assert validation["ok"]
    assert validation["valid"]

    planned = tools.plan_production("episode-04", content_root=str(content_root))
    assert planned["ok"], planned
    assert planned["wrote"]
    assert planned["asset_counts"]["voiceover"] == 1

    manifest = tools.compile_project_manifest(
        "episode-04",
        force=True,
        content_root=str(content_root),
    )
    assert manifest["ok"], manifest
    assert manifest["wrote"]
    assert (video / "manifest.yaml").exists()

    status = tools.project_status("episode-04", content_root=str(content_root))
    assert status["ok"]
    assert status["status"]["script_exists"]
    assert status["status"]["plan_exists"]
    assert status["status"]["manifest_exists"]


def test_mcp_server_reports_missing_optional_dependency():
    from obify.mcp.server import create_server

    try:
        create_server()
    except RuntimeError as exc:
        assert "pip install -e .[mcp]" in str(exc)
    else:
        # The optional dependency is installed in some developer environments.
        assert True


def test_mcp_character_reference_workflow(tmp_path: Path):
    content_root = tmp_path / "content"
    video = content_root / "channels" / "the-footnoted" / "videos" / "episode-04"
    _write_project(video)
    (video / "script.md").write_text(
        """## Scene 01

Characters:
widow-of-zarephath

Voiceover:
At the gate, a widow picks up two sticks.

Visual:
A widow at a city gate.
""",
        encoding="utf-8",
    )

    synced = tools.sync_characters("episode-04", content_root=str(content_root))
    assert synced["ok"], synced
    assert synced["character_count"] == 1
    assert synced["characters"][0]["id"] == "widow-of-zarephath"

    status = tools.character_status("episode-04", content_root=str(content_root))
    assert status["ok"], status
    assert status["ready"] is False
    assert status["characters"][0]["next_command"]

    blocked = tools.generate_character_references(
        "episode-04",
        provider_override="fake",
        content_root=str(content_root),
    )
    assert not blocked["ok"]
    assert blocked["error"]["code"] == "PermissionError"
    assert "confirm_paid_generation=True" in blocked["error"]["message"]

    generated = tools.generate_character_references(
        "episode-04",
        provider_override="fake",
        confirm_paid_generation=True,
        content_root=str(content_root),
    )
    assert generated["ok"], generated
    candidate = video / "assets" / "references" / "characters" / "widow-of-zarephath" / "candidate.png"
    assert candidate.exists()

    references = tools.list_character_references("episode-04", content_root=str(content_root))
    assert references["ok"], references
    assert references["references"][0]["candidate_exists"] is True
    assert references["references"][0]["approved"] is False

    approved = tools.approve_character_reference(
        "episode-04",
        "widow-of-zarephath",
        content_root=str(content_root),
    )
    assert approved["ok"], approved
    assert approved["character"]["approved"] is True

    duplicate = tools.approve_character_reference(
        "episode-04",
        "widow-of-zarephath",
        content_root=str(content_root),
    )
    assert not duplicate["ok"]
    assert "already approved" in duplicate["error"]["message"]


def test_mcp_generation_tools_guard_paid_runs_and_generate_with_fake_provider(tmp_path: Path):
    video = tmp_path / "video"
    _write_generated_manifest(video)

    planned = tools.plan_generation_assets(str(video))
    assert planned["ok"], planned
    assert planned["pending_jobs"] == 1
    assert planned["jobs"][0]["asset_type"] == "voiceover"

    readiness = tools.generation_readiness(str(video), provider_override="fake")
    assert readiness["ok"], readiness
    assert readiness["ready"] is True

    estimate = tools.estimate_generation_cost(str(video))
    assert estimate["ok"], estimate
    assert estimate["total_usd"] > 0

    blocked = tools.generate_assets(
        str(video),
        stage="voiceover",
        provider_override="fake",
        allow_unapproved_plan=True,
    )
    assert not blocked["ok"]
    assert blocked["error"]["code"] == "PermissionError"
    assert "confirm_paid_generation=True" in blocked["error"]["message"]

    dry_run = tools.generate_assets(
        str(video),
        stage="voiceover",
        dry_run=True,
        provider_override="fake",
    )
    assert dry_run["ok"], dry_run
    assert dry_run["summary"]["status_counts"]["pending"] == 1
    assert not (video / "assets" / "voiceover" / "scene-01.mp3").exists()

    generated = tools.generate_assets(
        str(video),
        stage="voiceover",
        provider_override="fake",
        allow_unapproved_plan=True,
        confirm_paid_generation=True,
    )
    assert generated["ok"], generated
    assert generated["summary"]["status_counts"]["succeeded"] == 1
    assert (video / "assets" / "voiceover" / "scene-01.mp3").exists()


def test_mcp_render_tools_check_readiness_and_build_with_fake_renderer(
    tmp_path: Path,
    monkeypatch,
):
    from obify.core.quality import QualityCheck, QualityReport

    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda path: 2.0)
    video = tmp_path / "video"
    _write_project(video)
    (video / "assets" / "voiceover").mkdir(parents=True, exist_ok=True)
    (video / "assets" / "stills").mkdir(parents=True, exist_ok=True)
    (video / "assets" / "voiceover" / "vo.mp3").write_bytes(b"voice")
    (video / "assets" / "stills" / "img.png").write_bytes(b"image")
    (video / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "Renderable",
                "slug": "renderable",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "scenes": [
                    {
                        "id": "scene-01",
                        "voiceover": "assets/voiceover/vo.mp3",
                        "visual": {"type": "still", "path": "assets/stills/img.png"},
                    }
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    readiness = tools.render_readiness(str(video))
    assert readiness["ok"], readiness
    assert readiness["ready"] is True
    assert readiness["scene_count"] == 1
    assert readiness["duration_sec"] == 2.0

    blocked = tools.build_video(str(video), renderer="fake")
    assert not blocked["ok"]
    assert "manifest is not ready" in blocked["error"]["message"]

    built = tools.build_video(
        str(video),
        renderer="fake",
        allow_unapproved_plan=True,
    )
    assert built["ok"], built
    assert built["outcome"] == "rendered"
    assert (video / "output" / "renderable.mp4").exists()
    assert (video / "cache" / "render" / "summary.json").exists()

    def fake_inspect_output(output_path, scene_list):
        return QualityReport(
            output_path=output_path,
            checks=[QualityCheck("output_exists", True, "ok")],
            expected_duration_sec=scene_list.total_duration_sec,
            actual_duration_sec=scene_list.total_duration_sec,
        )

    monkeypatch.setattr("obify.core.quality.inspect_output", fake_inspect_output)

    qa = tools.quality_check(str(video))
    assert qa["ok"], qa
    assert qa["report"]["ok"] is True
    assert qa["report"]["production"]["rendered_output_path"] == "output/renderable.mp4"
    assert (video / "cache" / "qa" / "report.json").exists()

    status = tools.production_status(str(video))
    assert status["ok"], status
    assert status["status"]["ok"] is False
    assert any(check["name"] == "qa" and check["ok"] for check in status["status"]["checks"])

    report = tools.production_report(str(video))
    assert report["ok"], report
    assert (video / "cache" / "production" / "report.json").exists()


def test_mcp_presentation_tools_prepare_preview_approve_and_status(
    tmp_path: Path,
    monkeypatch,
):
    video = tmp_path / "video"
    _write_project(video)
    (video / "assets" / "stills").mkdir(parents=True, exist_ok=True)
    (video / "assets" / "stills" / "img.png").write_bytes(b"image")
    (video / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "Renderable",
                "slug": "renderable",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "scenes": [
                    {
                        "id": "scene-01",
                        "duration_sec": 2,
                        "visual": {"type": "still", "path": "assets/stills/img.png"},
                    }
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    def fake_still(self, props_path, output_path, *, public_dir, frame):
        del self, props_path, public_dir, frame
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"preview")
        return output_path

    monkeypatch.setattr(
        "obify.services.presentation.RemotionRenderer.render_preview_still",
        fake_still,
    )

    prepared = tools.prepare_project_presentation(str(video))
    assert prepared["ok"], prepared
    assert prepared["qa"]["ok"] is True
    assert (video / "cache" / "presentation" / "review.html").exists()

    preview = tools.preview_project_presentation(str(video), frame=3)
    assert preview["ok"], preview
    assert Path(preview["preview_path"]).exists()

    status = tools.presentation_status(str(video))
    assert status["ok"], status
    assert status["approved"] is False

    approved = tools.approve_project_presentation(str(video), reviewer="Editor")
    assert approved["ok"], approved
    assert approved["approved"] is True

    ready = tools.render_readiness(str(video), renderer="hybrid")
    assert ready["ok"], ready
    assert ready["ready"] is True
