from pathlib import Path
import shutil
import yaml
import pytest
from click.testing import CliRunner
from unittest.mock import patch

from obify.cli.main import cli
from obify.renderers.base import FakeRenderer


def _make_video(base: Path, slug: str = "v") -> Path:
    d = base / slug
    (d / "assets" / "voiceover").mkdir(parents=True)
    (d / "assets" / "stills").mkdir(parents=True)
    (d / "assets" / "voiceover" / "vo.mp3").write_bytes(b"x")
    (d / "assets" / "stills" / "img.png").write_bytes(b"x")
    (d / "manifest.yaml").write_text(yaml.safe_dump({
        "version": 1,
        "title": slug, "slug": slug,
        "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
        "scenes": [
            {"id": "s1",
             "voiceover": "assets/voiceover/vo.mp3",
             "visual": {"type": "still", "path": "assets/stills/img.png"}},
        ],
    }))
    return d


@pytest.fixture
def stub_duration(monkeypatch):
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 2.0)


def test_validate_command_succeeds(tmp_path: Path, stub_duration):
    v = _make_video(tmp_path)
    runner = CliRunner()
    result = runner.invoke(cli, ["validate", str(v)])
    assert result.exit_code == 0, result.output
    assert "OK" in result.output or "valid" in result.output.lower()


def test_validate_command_fails_on_missing_asset(tmp_path: Path, stub_duration):
    v = _make_video(tmp_path)
    (v / "assets" / "voiceover" / "vo.mp3").unlink()
    runner = CliRunner()
    result = runner.invoke(cli, ["validate", str(v)])
    assert result.exit_code != 0
    assert "not found" in result.output.lower() or "error" in result.output.lower()


def test_generate_plan_command_prints_generated_assets(tmp_path: Path):
    v = tmp_path / "v"
    (v / "assets" / "stills").mkdir(parents=True)
    (v / "assets" / "motion").mkdir(parents=True)
    (v / "assets" / "voiceover").mkdir(parents=True)
    (v / "manifest.yaml").write_text(yaml.safe_dump({
        "version": 1,
        "title": "v",
        "slug": "v",
        "output": {
            "resolution": "1920x1080",
            "framerate": 30,
            "format": "mp4",
            "codec": "h264",
        },
        "generation": {
            "defaults": {
                "motion": {"provider": "fal", "model": "wan-2.7-i2v"},
            },
        },
        "scenes": [
            {
                "id": "s1",
                "voiceover": "assets/voiceover/vo.mp3",
                "visual": {
                    "type": "generated_motion",
                    "source": "assets/stills/img.png",
                    "output": "assets/motion/s1.mp4",
                    "generation": {"prompt": "slow push-in"},
                },
            },
        ],
    }))

    runner = CliRunner()
    result = runner.invoke(cli, ["generate", "plan", str(v)])

    assert result.exit_code == 0, result.output
    assert "Generation plan" in result.output
    assert "motion" in result.output
    assert "assets/motion/s1.mp4" in result.output
    assert "fal/wan-2.7-i2v" in result.output


def test_generate_all_dry_run_prints_jobs_without_cache(tmp_path: Path):
    v = tmp_path / "v"
    (v / "assets" / "stills").mkdir(parents=True)
    (v / "assets" / "motion").mkdir(parents=True)
    (v / "assets" / "voiceover").mkdir(parents=True)
    (v / "manifest.yaml").write_text(yaml.safe_dump({
        "version": 1,
        "title": "v",
        "slug": "v",
        "output": {
            "resolution": "1920x1080",
            "framerate": 30,
            "format": "mp4",
            "codec": "h264",
        },
        "scenes": [
            {
                "id": "s1",
                "voiceover": "assets/voiceover/vo.mp3",
                "visual": {
                    "type": "generated_motion",
                    "source": "assets/stills/img.png",
                    "output": "assets/motion/s1.mp4",
                    "generation": {"provider": "fal", "model": "wan-2.7-i2v"},
                },
            },
        ],
    }))

    runner = CliRunner()
    result = runner.invoke(cli, ["generate", "all", str(v), "--dry-run"])

    assert result.exit_code == 0, result.output
    assert "Generation dry run" in result.output
    assert "pending" in result.output
    assert not (v / "cache" / "generation").exists()


def test_generate_all_with_fake_provider_writes_output(tmp_path: Path):
    v = tmp_path / "v"
    (v / "assets" / "stills").mkdir(parents=True)
    (v / "assets" / "motion").mkdir(parents=True)
    (v / "assets" / "voiceover").mkdir(parents=True)
    (v / "assets" / "stills" / "img.png").write_bytes(b"source")
    (v / "manifest.yaml").write_text(yaml.safe_dump({
        "version": 1,
        "title": "v",
        "slug": "v",
        "output": {
            "resolution": "1920x1080",
            "framerate": 30,
            "format": "mp4",
            "codec": "h264",
        },
        "scenes": [
            {
                "id": "s1",
                "voiceover": "assets/voiceover/vo.mp3",
                "visual": {
                    "type": "generated_motion",
                    "source": "assets/stills/img.png",
                    "output": "assets/motion/s1.mp4",
                    "generation": {"provider": "fal", "model": "wan-2.7-i2v"},
                },
            },
        ],
    }))

    runner = CliRunner()
    result = runner.invoke(cli, ["generate", "all", str(v), "--provider", "fake"])

    assert result.exit_code == 0, result.output
    assert "succeeded" in result.output
    assert (v / "assets" / "motion" / "s1.mp4").exists()


def test_generate_voiceover_with_fake_provider_writes_output(tmp_path: Path):
    v = tmp_path / "v"
    (v / "assets" / "voiceover").mkdir(parents=True)
    (v / "manifest.yaml").write_text(yaml.safe_dump({
        "version": 1,
        "title": "v",
        "slug": "v",
        "output": {
            "resolution": "1920x1080",
            "framerate": 30,
            "format": "mp4",
            "codec": "h264",
        },
        "scenes": [
            {
                "id": "s1",
                "voiceover": {
                    "type": "generated",
                    "output": "assets/voiceover/s1.mp3",
                    "generation": {"provider": "fake", "text": "Hello."},
                },
                "visual": {"type": "still", "path": "assets/stills/img.png"},
            },
        ],
    }))

    runner = CliRunner()
    result = runner.invoke(cli, ["generate", "voiceover", str(v), "--provider", "fake"])

    assert result.exit_code == 0, result.output
    assert "Voiceover generation" in result.output
    assert "succeeded" in result.output
    assert (v / "assets" / "voiceover" / "s1.mp3").exists()


def test_generate_stills_with_fake_provider_writes_output(tmp_path: Path):
    v = tmp_path / "v"
    (v / "assets" / "stills").mkdir(parents=True)
    (v / "manifest.yaml").write_text(yaml.safe_dump({
        "version": 1,
        "title": "v",
        "slug": "v",
        "output": {
            "resolution": "1920x1080",
            "framerate": 30,
            "format": "mp4",
            "codec": "h264",
        },
        "scenes": [
            {
                "id": "s1",
                "still": {
                    "type": "generated",
                    "output": "assets/stills/s1.png",
                    "generation": {"provider": "fake", "prompt": "Premium sneaker"},
                },
                "voiceover": "assets/voiceover/vo.mp3",
                "visual": {"type": "still", "path": "assets/stills/s1.png"},
            },
        ],
    }))

    runner = CliRunner()
    result = runner.invoke(cli, ["generate", "stills", str(v), "--provider", "fake"])

    assert result.exit_code == 0, result.output
    assert "Still generation" in result.output
    assert "succeeded" in result.output
    assert (v / "assets" / "stills" / "s1.png").exists()


def test_generate_motion_with_fake_provider_writes_output(tmp_path: Path):
    v = tmp_path / "v"
    (v / "assets" / "stills").mkdir(parents=True)
    (v / "assets" / "motion").mkdir(parents=True)
    (v / "assets" / "stills" / "img.png").write_bytes(b"source")
    (v / "manifest.yaml").write_text(yaml.safe_dump({
        "version": 1,
        "title": "v",
        "slug": "v",
        "output": {
            "resolution": "1920x1080",
            "framerate": 30,
            "format": "mp4",
            "codec": "h264",
        },
        "scenes": [
            {
                "id": "s1",
                "voiceover": "assets/voiceover/vo.mp3",
                "visual": {
                    "type": "generated_motion",
                    "source": "assets/stills/img.png",
                    "output": "assets/motion/s1.mp4",
                    "generation": {"provider": "fake", "preset": "slow_product_push"},
                },
            },
        ],
    }))

    runner = CliRunner()
    result = runner.invoke(cli, ["generate", "motion", str(v), "--provider", "fake"])

    assert result.exit_code == 0, result.output
    assert "Motion generation" in result.output
    assert "succeeded" in result.output
    assert (v / "assets" / "motion" / "s1.mp4").exists()


def test_generate_all_max_cost_blocks_generation(tmp_path: Path):
    v = tmp_path / "v"
    (v / "assets" / "stills").mkdir(parents=True)
    (v / "assets" / "motion").mkdir(parents=True)
    (v / "assets" / "voiceover").mkdir(parents=True)
    (v / "manifest.yaml").write_text(yaml.safe_dump({
        "version": 1,
        "title": "v",
        "slug": "v",
        "output": {
            "resolution": "1920x1080",
            "framerate": 30,
            "format": "mp4",
            "codec": "h264",
        },
        "scenes": [
            {
                "id": "s1",
                "voiceover": {
                    "type": "generated",
                    "output": "assets/voiceover/s1.mp3",
                    "generation": {"provider": "fake", "text": "Hello."},
                },
                "still": {
                    "type": "generated",
                    "output": "assets/stills/s1.png",
                    "generation": {"provider": "fake", "prompt": "Premium sneaker"},
                },
                "visual": {
                    "type": "generated_motion",
                    "source": "assets/stills/s1.png",
                    "output": "assets/motion/s1.mp4",
                    "generation": {"provider": "fake", "preset": "slow_product_push"},
                },
            },
        ],
    }))

    runner = CliRunner()
    result = runner.invoke(
        cli,
        ["generate", "all", str(v), "--provider", "fake", "--max-cost", "0.01"],
    )

    assert result.exit_code != 0
    assert "exceeds limit" in result.output
    assert not (v / "assets" / "motion" / "s1.mp4").exists()


def test_batch_generate_with_fake_provider_writes_outputs(tmp_path: Path):
    channel = tmp_path / "channel"
    video = channel / "videos" / "v1"
    (video / "assets" / "voiceover").mkdir(parents=True)
    (video / "assets" / "stills").mkdir(parents=True)
    (video / "assets" / "motion").mkdir(parents=True)
    (video / "manifest.yaml").write_text(yaml.safe_dump({
        "version": 1,
        "title": "v1",
        "slug": "v1",
        "output": {
            "resolution": "1920x1080",
            "framerate": 30,
            "format": "mp4",
            "codec": "h264",
        },
        "scenes": [
            {
                "id": "s1",
                "voiceover": {
                    "type": "generated",
                    "output": "assets/voiceover/s1.mp3",
                    "generation": {"provider": "fake", "text": "Hello."},
                },
                "still": {
                    "type": "generated",
                    "output": "assets/stills/s1.png",
                    "generation": {"provider": "fake", "prompt": "Product"},
                },
                "visual": {
                    "type": "generated_motion",
                    "source": "assets/stills/s1.png",
                    "output": "assets/motion/s1.mp4",
                    "generation": {"provider": "fake", "preset": "slow_product_push"},
                },
            },
        ],
    }))

    runner = CliRunner()
    result = runner.invoke(cli, ["batch-generate", str(channel), "--provider", "fake"])

    assert result.exit_code == 0, result.output
    assert "Batch generation" in result.output
    assert "v1" in result.output
    assert (video / "assets" / "motion" / "s1.mp4").exists()


def test_manifest_audit_command_writes_report(tmp_path: Path, monkeypatch):
    v = _make_video(tmp_path)
    (v / "cache" / "whisper").mkdir(parents=True)
    (v / "cache" / "whisper" / "vo.mp3.transcription.json").write_text(
        '{"audio_hash":"x","words":[{"start":0.0,"end":0.5,"text":"hello"}]}',
        encoding="utf-8",
    )
    monkeypatch.setattr("obify.core.manifest.audit.probe_duration_sec", lambda p: 2.0)

    runner = CliRunner()
    result = runner.invoke(cli, ["manifest", "audit", str(v), "--write-report"])

    assert result.exit_code == 0, result.output
    assert "Manifest audit" in result.output
    assert (v / "manifest.audit.md").exists()


def test_manifest_inspect_command_prints_quality_report(tmp_path: Path, monkeypatch):
    v = _make_video(tmp_path)
    settings_path = tmp_path / "obify.settings.yaml"
    settings_path.write_text("manifest:\n  min_fit_score: 0.73\n", encoding="utf-8")
    captured = {}

    from obify.core.manifest.inspect import (
        LowFitShot,
        ManifestInspectReport,
        MusicTimingSummary,
        ReusedVisual,
        SceneTimingSummary,
    )

    def fake_inspect(video_dir, low_fit_threshold=0.8, reuse_threshold=4):
        captured["low_fit_threshold"] = low_fit_threshold
        return ManifestInspectReport(
            video_dir=video_dir,
            manifest_path=video_dir / "manifest.yaml",
            scene_count=1,
            visual_count=2,
            local_visual_assets=3,
            used_local_visual_assets=2,
            omitted_local_visual_assets=["assets/stills/unused.png"],
            reused_visuals=[ReusedVisual("assets/stills/img.png", 4)],
            low_fit_shots=[LowFitShot("s1", "assets/stills/img.png", 0.72, "symbolic")],
            scene_timings=[SceneTimingSummary("s1", 2.0, 2.0, 0.0)],
            music_timings=[
                MusicTimingSummary("assets/music/cue.mp3", 0.0, 2.0, 2.0, True)
            ],
        )

    monkeypatch.setattr("obify.core.manifest.inspect.inspect_manifest", fake_inspect)

    runner = CliRunner()
    result = runner.invoke(cli, ["--settings", str(settings_path), "manifest", "inspect", str(v)])

    assert result.exit_code == 0, result.output
    assert captured["low_fit_threshold"] == 0.73
    assert "Manifest inspect" in result.output
    assert "visual asset coverage: 2/3" in result.output
    assert "assets/stills/unused.png" in result.output
    assert "low fit shots" in result.output
    assert "ends at final shot" in result.output


def test_manifest_inspect_low_fit_option_overrides_setting(tmp_path: Path, monkeypatch):
    v = _make_video(tmp_path)
    settings_path = tmp_path / "obify.settings.yaml"
    settings_path.write_text("manifest:\n  min_fit_score: 0.73\n", encoding="utf-8")
    captured = {}

    from obify.core.manifest.inspect import ManifestInspectReport

    def fake_inspect(video_dir, low_fit_threshold=0.8, reuse_threshold=4):
        captured["low_fit_threshold"] = low_fit_threshold
        return ManifestInspectReport(
            video_dir=video_dir,
            manifest_path=video_dir / "manifest.yaml",
            scene_count=1,
            visual_count=1,
            local_visual_assets=1,
            used_local_visual_assets=1,
            omitted_local_visual_assets=[],
        )

    monkeypatch.setattr("obify.core.manifest.inspect.inspect_manifest", fake_inspect)

    runner = CliRunner()
    result = runner.invoke(
        cli,
        [
            "--settings",
            str(settings_path),
            "manifest",
            "inspect",
            str(v),
            "--low-fit",
            "0.66",
        ],
    )

    assert result.exit_code == 0, result.output
    assert captured["low_fit_threshold"] == 0.66


def test_manifest_generate_command_requires_agent_key(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    v = _make_video(tmp_path)
    settings = tmp_path / "obify.settings.yaml"
    settings.write_text("agent:\n  model: anthropic:claude-sonnet-4-6\n", encoding="utf-8")
    runner = CliRunner()

    result = runner.invoke(cli, ["--settings", str(settings), "manifest", "generate", str(v)])

    assert result.exit_code != 0
    assert "api_key_env" in result.output


def test_manifest_generate_dry_run_prints_readiness_and_skips_api_call(
    tmp_path: Path, monkeypatch
):
    """--dry-run should show context readiness and exit without an API call."""
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    v = _make_video(tmp_path)
    # Dry-run still needs Whisper to assemble the user-message summary,
    # but the test fixture provides a tiny mp3 — stub the transcription.
    from obify.core.transcription import Transcription
    monkeypatch.setattr(
        "obify.core.transcription.transcribe",
        lambda audio, *, cache_dir=None, **kw: Transcription(words=[]),
    )
    # An API key is NOT required for --dry-run.
    settings = tmp_path / "obify.settings.yaml"
    settings.write_text("agent:\n  model: anthropic:claude-sonnet-4-6\n", encoding="utf-8")
    runner = CliRunner()

    result = runner.invoke(
        cli, ["--settings", str(settings), "manifest", "generate", str(v), "--dry-run"]
    )

    assert result.exit_code == 0, result.output
    assert "Manifest generation dry run" in result.output
    assert "Context:" in result.output
    assert "Stages:" in result.output
    assert "voiceover files: 1" in result.output
    assert "Estimated first-stage input" in result.output
    # No generation artifacts are written for dry-run.
    assert not (v / "cache" / "manifest").exists()


def test_manifest_generate_review_declined_deletes_file(tmp_path: Path, monkeypatch):
    """--review prompts the user; declining must remove the generated file
    and exit non-zero so chained automation can detect the rejection."""
    v = _make_video(tmp_path)
    from obify.core.manifest.builder import ManifestBuildResult
    out_path = v / "manifest.yaml"

    def fake_generate(
        video_dir,
        settings,
        *,
        output_name="manifest.yaml",
        prompt_paths=None,
        status_cb=None,
    ):
        path = video_dir / output_name
        path.write_text("version: 1\n", encoding="utf-8")
        return ManifestBuildResult(output_path=path, notes=["wrote: ok"])

    monkeypatch.setattr("obify.core.manifest.builder.generate_manifest", fake_generate)
    settings = tmp_path / "obify.settings.yaml"
    settings.write_text("agent:\n  model: test-model\n", encoding="utf-8")
    runner = CliRunner()

    result = runner.invoke(
        cli,
        ["--settings", str(settings), "manifest", "generate", str(v), "--review"],
        input="n\n",
    )

    assert result.exit_code != 0, result.output
    assert "declined" in result.output.lower()
    assert not out_path.exists()


def test_manifest_generate_review_accepted_keeps_file(tmp_path: Path, monkeypatch):
    """--review with `y` answer keeps the file and exits zero."""
    v = _make_video(tmp_path)
    from obify.core.manifest.builder import ManifestBuildResult
    out_path = v / "manifest.yaml"

    def fake_generate(
        video_dir,
        settings,
        *,
        output_name="manifest.yaml",
        prompt_paths=None,
        status_cb=None,
    ):
        path = video_dir / output_name
        path.write_text("version: 1\n", encoding="utf-8")
        return ManifestBuildResult(output_path=path, notes=["wrote: ok"])

    monkeypatch.setattr("obify.core.manifest.builder.generate_manifest", fake_generate)
    settings = tmp_path / "obify.settings.yaml"
    settings.write_text("agent:\n  model: test-model\n", encoding="utf-8")
    runner = CliRunner()

    result = runner.invoke(
        cli,
        ["--settings", str(settings), "manifest", "generate", str(v), "--review"],
        input="y\n",
    )

    assert result.exit_code == 0, result.output
    assert "accepted" in result.output.lower()
    assert out_path.exists()


def test_manifest_generate_forwards_prompt_overrides(tmp_path: Path, monkeypatch):
    v = _make_video(tmp_path)
    music_prompt = tmp_path / "music.md"
    stills_prompt = tmp_path / "stills.md"
    motion_prompt = tmp_path / "motion.md"
    music_prompt.write_text("music", encoding="utf-8")
    stills_prompt.write_text("stills", encoding="utf-8")
    motion_prompt.write_text("motion", encoding="utf-8")
    captured = {}

    from obify.core.manifest.builder import ManifestBuildResult

    def fake_generate(
        video_dir,
        settings,
        *,
        output_name="manifest.yaml",
        prompt_paths=None,
        status_cb=None,
    ):
        captured["prompt_paths"] = prompt_paths
        path = video_dir / output_name
        path.write_text("version: 1\n", encoding="utf-8")
        return ManifestBuildResult(output_path=path, notes=[])

    monkeypatch.setattr("obify.core.manifest.builder.generate_manifest", fake_generate)
    settings = tmp_path / "obify.settings.yaml"
    settings.write_text("agent:\n  model: test-model\n", encoding="utf-8")
    runner = CliRunner()

    result = runner.invoke(
        cli,
        [
            "--settings",
            str(settings),
            "manifest",
            "generate",
            str(v),
            "--music-prompt",
            str(music_prompt),
            "--stills-prompt",
            str(stills_prompt),
            "--video-prompt",
            str(motion_prompt),
        ],
    )

    assert result.exit_code == 0, result.output
    assert captured["prompt_paths"].music == music_prompt
    assert captured["prompt_paths"].stills == stills_prompt
    assert captured["prompt_paths"].motion == motion_prompt


def test_manifest_repair_compiler_recompiles_from_cache(tmp_path: Path, monkeypatch):
    v = _make_video(tmp_path)
    from obify.core.manifest.builder import ManifestBuildResult

    def fake_recompile(video_dir, *, output_name="manifest.yaml", status_cb=None):
        path = video_dir / output_name
        path.write_text("version: 1\n", encoding="utf-8")
        return ManifestBuildResult(output_path=path, notes=["recompiled from cache"])

    monkeypatch.setattr(
        "obify.core.manifest.builder.recompile_manifest_from_cache",
        fake_recompile,
    )
    runner = CliRunner()

    result = runner.invoke(cli, ["manifest", "repair", str(v)])

    assert result.exit_code == 0, result.output
    assert "repaired:" in result.output
    assert "recompiled from cache" in result.output


def test_manifest_repair_reports_builder_error(tmp_path: Path, monkeypatch):
    v = _make_video(tmp_path)
    from obify.core.manifest.builder import ManifestBuilderError

    def fake_recompile(video_dir, *, output_name="manifest.yaml", status_cb=None):
        raise ManifestBuilderError("cache_missing: episode-analysis.json")

    monkeypatch.setattr(
        "obify.core.manifest.builder.recompile_manifest_from_cache",
        fake_recompile,
    )
    runner = CliRunner()

    result = runner.invoke(cli, ["manifest", "repair", str(v)])

    assert result.exit_code == 1
    assert "manifest repair error" in result.output
    assert "cache_missing" in result.output


def test_manifest_repair_routes_shot_plan_stage(tmp_path: Path, monkeypatch):
    v = _make_video(tmp_path)
    captured = {}
    from obify.core.manifest.builder import ManifestBuildResult

    def fake_repair(
        video_dir,
        settings,
        *,
        output_name="manifest.yaml",
        prompt_paths=None,
        status_cb=None,
    ):
        captured["prompt_paths"] = prompt_paths
        path = video_dir / output_name
        path.write_text("version: 1\n", encoding="utf-8")
        return ManifestBuildResult(output_path=path, notes=[])

    monkeypatch.setattr(
        "obify.core.manifest.builder.repair_shot_plan_from_cache",
        fake_repair,
    )
    settings = tmp_path / "obify.settings.yaml"
    settings.write_text("agent:\n  model: test-model\n", encoding="utf-8")
    stills_prompt = tmp_path / "stills.md"
    stills_prompt.write_text("stills", encoding="utf-8")
    runner = CliRunner()

    result = runner.invoke(
        cli,
        [
            "--settings",
            str(settings),
            "manifest",
            "repair",
            str(v),
            "--stage",
            "shot-plan",
            "--stills-prompt",
            str(stills_prompt),
        ],
    )

    assert result.exit_code == 0, result.output
    assert captured["prompt_paths"].stills == stills_prompt


def test_manifest_repair_routes_music_plan_stage(tmp_path: Path, monkeypatch):
    v = _make_video(tmp_path)
    captured = {}
    from obify.core.manifest.builder import ManifestBuildResult

    def fake_repair(
        video_dir,
        settings,
        *,
        output_name="manifest.yaml",
        prompt_paths=None,
        status_cb=None,
    ):
        captured["prompt_paths"] = prompt_paths
        path = video_dir / output_name
        path.write_text("version: 1\n", encoding="utf-8")
        return ManifestBuildResult(output_path=path, notes=[])

    monkeypatch.setattr(
        "obify.core.manifest.builder.repair_music_plan_from_cache",
        fake_repair,
    )
    settings = tmp_path / "obify.settings.yaml"
    settings.write_text("agent:\n  model: test-model\n", encoding="utf-8")
    music_prompt = tmp_path / "music.md"
    music_prompt.write_text("music", encoding="utf-8")
    runner = CliRunner()

    result = runner.invoke(
        cli,
        [
            "--settings",
            str(settings),
            "manifest",
            "repair",
            str(v),
            "--stage",
            "music-plan",
            "--music-prompt",
            str(music_prompt),
        ],
    )

    assert result.exit_code == 0, result.output
    assert captured["prompt_paths"].music == music_prompt


def test_build_command_with_fake_renderer(tmp_path: Path, stub_duration):
    v = _make_video(tmp_path)
    runner = CliRunner()
    result = runner.invoke(cli, ["build", str(v), "--renderer", "fake"])
    assert result.exit_code == 0, result.output
    assert (v / "output" / "v.mp4").exists()
    assert "rendered" in result.output.lower()


def test_build_command_skips_on_repeat(tmp_path: Path, stub_duration):
    v = _make_video(tmp_path)
    runner = CliRunner()
    runner.invoke(cli, ["build", str(v), "--renderer", "fake"])
    result = runner.invoke(cli, ["build", str(v), "--renderer", "fake"])
    assert "skipped" in result.output.lower()


def test_build_command_force_rerenders(tmp_path: Path, stub_duration):
    v = _make_video(tmp_path)
    runner = CliRunner()
    runner.invoke(cli, ["build", str(v), "--renderer", "fake"])
    result = runner.invoke(cli, ["build", str(v), "--renderer", "fake", "--force"])
    assert "rendered" in result.output.lower()


def _make_channel(base: Path, slugs: list[str]) -> Path:
    channel = base / "horror-stories"
    (channel / "videos").mkdir(parents=True)
    for slug in slugs:
        _make_video(channel / "videos", slug)
    return channel


def test_batch_command_renders_all_videos(tmp_path: Path, stub_duration):
    channel = _make_channel(tmp_path, ["video-a", "video-b"])
    runner = CliRunner()
    result = runner.invoke(cli, ["batch", str(channel), "--renderer", "fake"])
    assert result.exit_code == 0, result.output
    assert (channel / "videos" / "video-a" / "output" / "video-a.mp4").exists()
    assert (channel / "videos" / "video-b" / "output" / "video-b.mp4").exists()


def test_batch_continues_on_error(tmp_path: Path, stub_duration):
    channel = _make_channel(tmp_path, ["video-a", "video-b"])
    (channel / "videos" / "video-a" / "manifest.yaml").write_text("garbage")
    runner = CliRunner()
    result = runner.invoke(cli, ["batch", str(channel), "--renderer", "fake"])
    assert "failed" in result.output.lower()
    assert (channel / "videos" / "video-b" / "output" / "video-b.mp4").exists()


def test_list_shows_status(tmp_path: Path, stub_duration):
    channel = _make_channel(tmp_path, ["video-a", "video-b"])
    runner = CliRunner()
    runner.invoke(cli, ["build", str(channel / "videos" / "video-a"), "--renderer", "fake"])
    result = runner.invoke(cli, ["list", str(channel)])
    assert result.exit_code == 0
    assert "video-a" in result.output
    assert "video-b" in result.output
    assert "done" in result.output.lower()
    assert "never_run" in result.output.lower()


def test_doctor_reports_ffprobe(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/ffprobe" if name == "ffprobe" else None)
    runner = CliRunner()
    result = runner.invoke(cli, ["doctor"])
    assert "ffprobe" in result.output.lower()


def test_doctor_fails_when_ffprobe_missing(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: None)
    runner = CliRunner()
    result = runner.invoke(cli, ["doctor"])
    assert result.exit_code != 0
    assert "ffprobe" in result.output.lower()


def test_build_default_renderer_is_ffmpeg(tmp_path: Path, stub_duration):
    v = _make_video(tmp_path)
    with patch("obify.cli.main._select_renderer") as sel:
        sel.return_value = FakeRenderer()
        runner = CliRunner()
        runner.invoke(cli, ["build", str(v)])
        sel.assert_called_once_with("ffmpeg", ffmpeg_exe=None)


def test_doctor_checks_ffmpeg_on_path():
    runner = CliRunner()
    with patch("obify.cli.main.shutil.which") as which:
        which.side_effect = lambda name: {
            "ffprobe": "/usr/bin/ffprobe", "ffmpeg": None,
        }.get(name)
        result = runner.invoke(cli, ["doctor"])
    assert result.exit_code == 1
    assert "ffmpeg" in result.output.lower()


def test_renderer_default_from_settings(tmp_path: Path, stub_duration):
    s = tmp_path / "obify.yaml"
    s.write_text("renderer:\n  default: fake\n", encoding="utf-8")
    video_dir = _make_video(tmp_path)
    runner = CliRunner()
    with patch("obify.cli.main._select_renderer") as sel:
        sel.return_value = FakeRenderer()
        runner.invoke(cli, ["--settings", str(s), "build", str(video_dir)])
    sel.assert_called_once()
    assert sel.call_args.args[0] == "fake"


def test_ffmpeg_exe_from_settings_passed_to_renderer(tmp_path: Path, stub_duration):
    s = tmp_path / "obify.yaml"
    s.write_text("ffmpeg:\n  exe: C:/custom/ffmpeg.exe\n", encoding="utf-8")
    video_dir = _make_video(tmp_path)
    runner = CliRunner()
    with patch("obify.cli.main._select_renderer") as sel:
        sel.return_value = FakeRenderer()
        runner.invoke(cli, ["--settings", str(s), "build", str(video_dir)])
    sel.assert_called_once()
    assert sel.call_args.kwargs.get("ffmpeg_exe") == "C:/custom/ffmpeg.exe"


def test_cli_loads_settings_from_flag(tmp_path: Path):
    s = tmp_path / "obify.yaml"
    s.write_text("renderer:\n  default: fake\n", encoding="utf-8")
    runner = CliRunner()
    result = runner.invoke(cli, ["--settings", str(s), "doctor"])
    assert result.exit_code == 0


def test_cli_rejects_malformed_settings(tmp_path: Path):
    s = tmp_path / "obify.yaml"
    s.write_text("- not a mapping\n", encoding="utf-8")
    runner = CliRunner()
    result = runner.invoke(cli, ["--settings", str(s), "doctor"])
    assert result.exit_code != 0
    assert "mapping" in result.output.lower()


def _write_minimal_manifest(video_dir: Path) -> None:
    """Write a 1-scene manifest with stub assets."""
    assets = video_dir / "assets"
    (assets / "voiceover").mkdir(parents=True)
    (assets / "stills").mkdir(parents=True)
    (assets / "voiceover" / "scene-01.mp3").write_bytes(b"\x00" * 32)
    (assets / "stills" / "scene-01.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (video_dir / "manifest.yaml").write_text(
        "version: 1\n"
        "title: Test\n"
        "slug: test\n"
        "output:\n"
        "  resolution: 1920x1080\n"
        "  framerate: 30\n"
        "  format: mp4\n"
        "  codec: h264\n"
        "scenes:\n"
        "  - id: scene-01\n"
        "    voiceover: assets/voiceover/scene-01.mp3\n"
        "    visual:\n"
        "      type: still\n"
        "      path: assets/stills/scene-01.png\n",
        encoding="utf-8",
    )


def test_content_root_resolves_video_by_bare_name(tmp_path: Path):
    """obify validate <video-folder-name> finds the video via content_root glob."""
    content = tmp_path / "content"
    video_dir = content / "channels" / "horror" / "videos" / "2026-05-08-test"
    video_dir.mkdir(parents=True)
    _write_minimal_manifest(video_dir)

    s = tmp_path / "obify.yaml"
    s.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")

    runner = CliRunner()
    with patch("obify.core.assembler.probe_duration_sec", return_value=2.0):
        result = runner.invoke(cli, ["--settings", str(s), "validate", "2026-05-08-test"])
    assert result.exit_code == 0, result.output


def test_content_root_glob_errors_on_ambiguous_video(tmp_path: Path):
    """A video name that exists in two channels yields a clear UsageError."""
    content = tmp_path / "content"
    for ch in ("horror", "comedy"):
        d = content / "channels" / ch / "videos" / "2026-05-08-test"
        d.mkdir(parents=True)
        _write_minimal_manifest(d)

    s = tmp_path / "obify.yaml"
    s.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")

    runner = CliRunner()
    result = runner.invoke(cli, ["--settings", str(s), "validate", "2026-05-08-test"])
    assert result.exit_code != 0
    # UsageError exit code from Click is 2; output mentions the channels
    assert "ambiguous" in result.output.lower()
    assert "horror" in result.output and "comedy" in result.output


def test_content_root_glob_falls_through_when_zero_matches(tmp_path: Path):
    """A name that doesn't match anything resolves to the bare path so the
    existence check below produces the standard 'no manifest' error path."""
    content = tmp_path / "content"
    (content / "channels").mkdir(parents=True)

    s = tmp_path / "obify.yaml"
    s.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")

    runner = CliRunner()
    result = runner.invoke(cli, ["--settings", str(s), "validate", "nonexistent"])
    assert result.exit_code != 0
    # NOT an "ambiguous" error — should be the normal "no manifest.yaml" failure
    assert "ambiguous" not in result.output.lower()


def test_resolve_channel_path_finds_channel_under_content_root(tmp_path: Path):
    """obify batch <channel-name> finds the channel via content_root."""
    content = tmp_path / "content"
    channel_dir = content / "channels" / "horror"
    channel_dir.mkdir(parents=True)
    (channel_dir / "videos").mkdir()  # empty videos dir is fine; batch handles "no videos found"

    s = tmp_path / "obify.yaml"
    s.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")

    runner = CliRunner()
    result = runner.invoke(cli, ["--settings", str(s), "batch", "horror"])
    assert result.exit_code == 0  # "no videos found" is a clean exit
    assert "no videos found" in result.output.lower() or "0 rendered" in result.output.lower()


# ---------------------------------------------------------------------------
# Progress wiring tests
# ---------------------------------------------------------------------------


class _RP_stub:
    def update(self, f: float) -> None:
        pass


def _make_channel_with_videos(base: Path, count: int) -> Path:
    channel = base / "test-channel"
    (channel / "videos").mkdir(parents=True)
    for i in range(count):
        _make_video(channel / "videos", slug=f"video-{i:02d}")
    return channel


def test_build_uses_build_progress(tmp_path: Path, stub_duration):
    """build should construct a BuildProgress around the render."""
    video_dir = _make_video(tmp_path)
    runner = CliRunner()
    with patch("obify.cli.main.BuildProgress") as bp:
        bp.return_value.__enter__ = lambda self: _RP_stub()
        bp.return_value.__exit__ = lambda self, *a: None
        result = runner.invoke(cli, ["build", "--renderer", "fake", str(video_dir)])
    assert bp.called
    assert result.exit_code == 0, result.output


def test_batch_uses_batch_progress(tmp_path: Path, stub_duration):
    """batch should construct a BatchProgress around the loop."""
    from contextlib import contextmanager

    channel = _make_channel_with_videos(tmp_path, count=2)
    runner = CliRunner()
    with patch("obify.cli.main.BatchProgress") as bp:
        # bp instance returned by BatchProgress(...)
        bp_instance = bp.return_value
        bp_instance.__enter__ = lambda self: self
        bp_instance.__exit__ = lambda self, *a: None
        bp_instance.video_done = lambda status: None

        @contextmanager
        def _stub_start_video(name):
            yield _RP_stub()

        bp_instance.start_video = _stub_start_video

        result = runner.invoke(cli, ["batch", "--renderer", "fake", str(channel)])
    assert bp.called
    bp.assert_called_once()
    assert bp.call_args.kwargs.get("total_videos") == 2
    assert result.exit_code == 0, result.output


def test_transcribe_command_runs_on_voiceover_files(tmp_path):
    # Set up a video dir with assets/voiceover/ containing two fake MP3s
    video_dir = tmp_path / "ep01"
    vo_dir = video_dir / "assets" / "voiceover"
    vo_dir.mkdir(parents=True)
    (vo_dir / "01.mp3").write_bytes(b"fake1")
    (vo_dir / "02.mp3").write_bytes(b"fake2")

    # Mock transcribe_audio to return a fake Transcription
    from obify.core.transcription import Transcription, Word
    fake = Transcription(words=[Word(start=0.0, end=0.5, text="hi")])
    with patch("obify.core.transcription.transcribe", return_value=fake) as mock_t:
        runner = CliRunner()
        result = runner.invoke(cli, ["transcribe", str(video_dir)])
        assert result.exit_code == 0, result.output
        # Both MP3s should have been processed
        assert mock_t.call_count == 2
        assert "01.mp3" in result.output and "02.mp3" in result.output


def test_transcribe_command_errors_when_no_voiceover_dir(tmp_path):
    video_dir = tmp_path / "ep01"
    video_dir.mkdir()
    runner = CliRunner()
    result = runner.invoke(cli, ["transcribe", str(video_dir)])
    assert result.exit_code != 0
    assert "no assets/voiceover" in result.output


def test_transcribe_command_warns_on_empty_voiceover_dir(tmp_path):
    video_dir = tmp_path / "ep01"
    (video_dir / "assets" / "voiceover").mkdir(parents=True)
    runner = CliRunner()
    result = runner.invoke(cli, ["transcribe", str(video_dir)])
    assert result.exit_code == 0
    assert "no voiceover" in result.output.lower()


def test_init_creates_workspace_skeleton(tmp_path: Path):
    workspace = tmp_path / "workspace"
    runner = CliRunner()
    result = runner.invoke(cli, ["init", str(workspace)])

    assert result.exit_code == 0, result.output
    assert (workspace / "obify.settings.yaml").exists()
    assert (workspace / "content" / "channels").is_dir()
    data = yaml.safe_load((workspace / "obify.settings.yaml").read_text(encoding="utf-8"))
    assert data["content_root"] == "./content"
    assert data["renderer"]["default"] == "ffmpeg"


def test_init_does_not_overwrite_settings(tmp_path: Path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "obify.settings.yaml").write_text("content_root: old\n", encoding="utf-8")
    runner = CliRunner()
    result = runner.invoke(cli, ["init", str(workspace)])

    assert result.exit_code != 0
    assert "already exists" in result.output.lower()
    assert (workspace / "obify.settings.yaml").read_text(encoding="utf-8") == "content_root: old\n"


def test_create_channel_uses_content_root(tmp_path: Path):
    content = tmp_path / "content"
    s = tmp_path / "obify.settings.yaml"
    s.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")

    runner = CliRunner()
    result = runner.invoke(
        cli,
        [
            "--settings", str(s),
            "create", "channel", "the-footnoted",
            "--name", "The Footnoted",
            "--ken-burns-quality", "premium",
        ],
    )

    channel = content / "channels" / "the-footnoted"
    assert result.exit_code == 0, result.output
    assert (channel / "assets" / "brand").is_dir()
    assert (channel / "assets" / "stills").is_dir()
    assert (channel / "assets" / "motion").is_dir()
    assert (channel / "assets" / "music").is_dir()
    assert (channel / "videos").is_dir()
    data = yaml.safe_load((channel / "channel.yaml").read_text(encoding="utf-8"))
    assert data["name"] == "The Footnoted"
    assert data["defaults"]["output"]["ken_burns_quality"] == "premium"


def test_create_channel_rejects_existing_channel(tmp_path: Path):
    content = tmp_path / "content"
    channel = content / "channels" / "the-footnoted"
    channel.mkdir(parents=True)
    s = tmp_path / "obify.settings.yaml"
    s.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")

    runner = CliRunner()
    result = runner.invoke(
        cli,
        ["--settings", str(s), "create", "channel", "the-footnoted"],
    )

    assert result.exit_code != 0
    assert "already exists" in result.output.lower()


def test_create_video_creates_expected_episode_skeleton(tmp_path: Path):
    content = tmp_path / "content"
    channel = content / "channels" / "the-footnoted"
    (channel / "videos").mkdir(parents=True)
    s = tmp_path / "obify.settings.yaml"
    s.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")

    runner = CliRunner()
    result = runner.invoke(
        cli,
        [
            "--settings", str(s),
            "create", "video", "the-footnoted", "episode-03-hidden-footnote",
            "--title", "The Hidden Footnote",
        ],
    )

    video = channel / "videos" / "episode-03-hidden-footnote"
    assert result.exit_code == 0, result.output
    for subdir in (
        "assets/voiceover",
        "assets/stills",
        "assets/motion",
        "assets/music",
        "output",
        "cache",
    ):
        assert (video / subdir).is_dir()
    data = yaml.safe_load((video / "manifest.yaml").read_text(encoding="utf-8"))
    assert data["title"] == "The Hidden Footnote"
    assert data["slug"] == "episode-03-hidden-footnote"
    assert data["scenes"][0]["voiceover"] == "assets/voiceover/01-scene.mp3"


def test_create_video_rejects_missing_channel(tmp_path: Path):
    content = tmp_path / "content"
    s = tmp_path / "obify.settings.yaml"
    s.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")

    runner = CliRunner()
    result = runner.invoke(
        cli,
        ["--settings", str(s), "create", "video", "missing", "episode-01"],
    )

    assert result.exit_code != 0
    assert "channel not found" in result.output.lower()
