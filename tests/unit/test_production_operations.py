import json
from pathlib import Path

import yaml
from click.testing import CliRunner

from obify.cli.main import cli
from obify.core.cache_maintenance import clean_video_cache
from obify.generation import load_generation_usage_report


def _write_video(video_dir: Path) -> None:
    (video_dir / "assets" / "stills").mkdir(parents=True)
    (video_dir / "assets" / "motion").mkdir(parents=True)
    (video_dir / "assets" / "voiceover").mkdir(parents=True)
    (video_dir / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "Ops Video",
                "slug": "ops-video",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "scenes": [
                    {
                        "id": "scene-01",
                        "voiceover": "assets/voiceover/scene-01.mp3",
                        "visual": {
                            "type": "generated_motion",
                            "source": "assets/stills/scene-01.png",
                            "output": "assets/motion/scene-01.mp4",
                            "generation": {
                                "provider": "fake",
                                "prompt": "slow push",
                            },
                        },
                    }
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    (video_dir / "assets" / "stills" / "scene-01.png").write_bytes(b"source")
    (video_dir / "assets" / "voiceover" / "scene-01.mp3").write_bytes(
        b'obify fake generation\n{"asset_type": "voiceover", "prompt": "Production voiceover."}'
    )


def test_generation_report_reads_summary(tmp_path: Path):
    video = tmp_path / "video"
    (video / "cache" / "generation").mkdir(parents=True)
    (video / "cache" / "generation" / "summary.json").write_text(
        json.dumps(
            {
                "version": 2,
                "run_id": "generation-test",
                "generated_at": "2026-05-18T00:00:00Z",
                "ok": True,
                "total_jobs": 2,
                "counts": {"succeeded": 1, "failed": 1},
                "estimated_total_usd": 0.5,
                "jobs": [
                    {
                        "asset_type": "motion",
                        "status": "succeeded",
                        "provider": "fal",
                        "model": "kling",
                        "timing_source": "measured_voiceover",
                        "cost": {"estimated_total_usd": 0.5},
                    },
                    {
                        "asset_type": "motion",
                        "status": "failed",
                        "provider": "fal",
                        "model": "kling",
                        "timing_source": "measured_voiceover",
                        "cost": {"estimated_total_usd": 0.0},
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    report = load_generation_usage_report(video)

    assert report.run_id == "generation-test"
    assert report.providers[0].jobs == 2
    assert report.providers[0].succeeded == 1
    assert report.providers[0].failed == 1
    assert report.providers[0].estimated_total_usd == 0.5
    assert report.timing_mode == "measured_voiceover"


def test_generation_report_surfaces_character_locks(tmp_path: Path):
    video = tmp_path / "video"
    (video / "cache" / "generation").mkdir(parents=True)
    (video / "cache" / "generation" / "summary.json").write_text(
        json.dumps(
            {
                "version": 2,
                "run_id": "generation-test",
                "ok": True,
                "total_jobs": 1,
                "counts": {"succeeded": 1},
                "estimated_total_usd": 0.01,
                "jobs": [
                    {
                        "asset_type": "still",
                        "scene_id": "scene-01",
                        "status": "succeeded",
                        "provider": "fal",
                        "model": "flux",
                        "cost": {"estimated_total_usd": 0.01},
                        "character_lock": {
                            "characters": ["shiphrah"],
                            "lock_strength": "high",
                            "reference_image_count": 1,
                            "approved": True,
                        },
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    report = load_generation_usage_report(video)
    result = CliRunner().invoke(cli, ["generate", "report", str(video)])

    assert report.character_locks[0].characters == ("shiphrah",)
    assert report.character_locks[0].reference_image_count == 1
    assert result.exit_code == 0, result.output
    assert "Character locks:" in result.output
    assert "shiphrah" in result.output


def test_cache_clean_dry_run_does_not_delete(tmp_path: Path):
    video = tmp_path / "video"
    target = video / "cache" / "generation" / "summary.json"
    target.parent.mkdir(parents=True)
    target.write_text("{}", encoding="utf-8")

    result = clean_video_cache(video, areas={"generation"}, dry_run=True)

    assert result.removed_files == 1
    assert result.removed_dirs == 1
    assert target.exists()


def test_cache_clean_command_removes_selected_area(tmp_path: Path):
    video = tmp_path / "video"
    (video / "cache" / "planning").mkdir(parents=True)
    (video / "cache" / "planning" / "plan.json").write_text("{}", encoding="utf-8")
    (video / "cache" / "generation").mkdir(parents=True)
    (video / "cache" / "generation" / "summary.json").write_text("{}", encoding="utf-8")

    result = CliRunner().invoke(cli, ["cache", "clean", str(video), "--planning"])

    assert result.exit_code == 0, result.output
    assert "Cache clean" in result.output
    assert not (video / "cache" / "planning").exists()
    assert (video / "cache" / "generation" / "summary.json").exists()


def test_generate_all_summary_has_run_id_and_ops_log(tmp_path: Path):
    video = tmp_path / "video"
    _write_video(video)

    result = CliRunner().invoke(
        cli,
        ["generate", "all", str(video), "--provider", "fake", "--allow-unapproved-plan"],
    )

    assert result.exit_code == 0, result.output
    summary = json.loads((video / "cache" / "generation" / "summary.json").read_text())
    assert summary["run_id"].startswith("generation-")
    events = (video / "cache" / "ops" / "events.jsonl").read_text(encoding="utf-8")
    assert "generation.completed" in events


def test_generate_report_command_prints_usage(tmp_path: Path):
    video = tmp_path / "video"
    (video / "cache" / "generation").mkdir(parents=True)
    (video / "cache" / "generation" / "summary.json").write_text(
        json.dumps(
            {
                "version": 2,
                "run_id": "generation-test",
                "ok": True,
                "total_jobs": 1,
                "counts": {"succeeded": 1},
                "estimated_total_usd": 0.28,
                "jobs": [
                    {
                        "asset_type": "motion",
                        "status": "succeeded",
                        "provider": "fal",
                        "model": "kling",
                        "timing_source": "measured_voiceover",
                        "cost": {"estimated_total_usd": 0.28},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    result = CliRunner().invoke(cli, ["generate", "report", str(video)])

    assert result.exit_code == 0, result.output
    assert "Generation usage report" in result.output
    assert "generation-test" in result.output
    assert "fal/kling" in result.output
    assert "locked to measured voiceover" in result.output


def test_production_status_blocks_missing_artifacts(tmp_path: Path):
    video = tmp_path / "video"
    video.mkdir()

    result = CliRunner().invoke(cli, ["production", "status", str(video)])

    assert result.exit_code == 1
    assert "Production status: video" in result.output
    assert "BLOCKED script" in result.output
    assert "next:" in result.output


def test_production_status_passes_when_artifacts_are_current(tmp_path: Path):
    video = _write_ready_production_video(tmp_path)

    result = CliRunner().invoke(cli, ["production", "status", str(video)])

    assert result.exit_code == 0, result.output
    assert "Production status: video" in result.output
    assert "OK      manifest_provenance" in result.output
    assert "OK      generation_timing" in result.output
    assert "OK      final_output" in result.output


def test_production_status_blocks_hint_timed_generation(tmp_path: Path):
    video = _write_ready_production_video(tmp_path, timing_source="hint")

    result = CliRunner().invoke(cli, ["production", "status", str(video)])

    assert result.exit_code == 1
    assert "BLOCKED generation_timing" in result.output
    assert "hint-based durations" in result.output


def test_production_status_blocks_unready_character_references(tmp_path: Path):
    video = _write_ready_production_video(tmp_path)
    manifest_path = video / "manifest.yaml"
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    manifest["scenes"][0]["characters"] = ["shiphrah"]
    manifest["scenes"][0]["still"]["characters"] = ["shiphrah"]
    manifest_path.write_text(yaml.safe_dump(manifest), encoding="utf-8")
    (video / "inputs" / "references").mkdir(parents=True)
    (video / "inputs" / "references" / "characters.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "characters": [
                    {"id": "shiphrah", "lock_strength": "high", "approved": False}
                ],
            }
        ),
        encoding="utf-8",
    )

    result = CliRunner().invoke(cli, ["production", "status", str(video)])

    assert result.exit_code == 1
    assert "BLOCKED character_references" in result.output
    assert "shiphrah" in result.output


def test_production_report_writes_consolidated_json(tmp_path: Path):
    video = _write_ready_production_video(tmp_path)

    result = CliRunner().invoke(cli, ["production", "report", str(video)])

    assert result.exit_code == 0, result.output
    report_path = video / "cache" / "production" / "report.json"
    data = json.loads(report_path.read_text(encoding="utf-8"))
    assert data["ok"] is True
    assert data["artifacts"]["generation"]["run_id"] == "generation-test"
    assert data["artifacts"]["render"]["run_id"] == "render-test"
    assert data["artifacts"]["qa"]["ok"] is True
    assert data["artifacts"]["render"]["cue_alignment"]["anchored_total"] == 1
    assert data["artifacts"]["qa"]["cue_alignment"]["timing_locked"] is True


def test_production_status_blocks_stale_render_summary(tmp_path: Path):
    video = _write_ready_production_video(tmp_path)
    manifest = yaml.safe_load((video / "manifest.yaml").read_text(encoding="utf-8"))
    manifest["title"] = "Changed"
    (video / "manifest.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")

    result = CliRunner().invoke(cli, ["production", "status", str(video)])

    assert result.exit_code == 1
    assert "BLOCKED render_current" in result.output
    assert "render summary is stale" in result.output


def _write_ready_production_video(tmp_path: Path, *, timing_source: str = "measured_voiceover") -> Path:
    video = tmp_path / "video"
    video.mkdir()
    (video / "script.md").write_text(
        "## Scene 01\n\nVoiceover:\nHello.\n\nVisual:\nA quiet room.\n",
        encoding="utf-8",
    )
    runner = CliRunner()
    assert runner.invoke(cli, ["plan", str(video), "--planner", "deterministic"]).exit_code == 0
    assert runner.invoke(cli, ["plan", "approve", str(video)]).exit_code == 0
    assert runner.invoke(cli, ["manifest", "compile", str(video), "--force"]).exit_code == 0

    manifest_path = video / "manifest.yaml"
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    provenance = manifest["provenance"]
    manifest_hash = _sha256(manifest_path)
    output_path = video / "output" / "video.mp4"
    output_path.parent.mkdir(parents=True)
    output_path.write_bytes(b"not-a-real-video-but-present")

    generated_output = video / "assets" / "voiceover" / "scene-01.mp3"
    generated_output.parent.mkdir(parents=True)
    generated_output.write_bytes(b"voiceover")
    (video / "assets" / "motion").mkdir(parents=True, exist_ok=True)
    (video / "assets" / "motion" / "scene-01.mp4").write_bytes(b"motion")
    (video / "cache" / "generation").mkdir(parents=True)
    (video / "cache" / "generation" / "summary.json").write_text(
        json.dumps(
            {
                "version": 2,
                "run_id": "generation-test",
                "generated_at": "2026-05-20T00:00:00Z",
                "ok": True,
                "total_jobs": 1,
                "counts": {"succeeded": 1, "failed": 0},
                "estimated_total_usd": 0.01,
                "jobs": [
                    {
                        "asset_type": "voiceover",
                        "status": "succeeded",
                        "provider": "fake",
                        "model": "fake",
                        "output_path": "assets/voiceover/scene-01.mp3",
                    },
                    {
                        "asset_type": "motion",
                        "status": "succeeded",
                        "provider": "fake",
                        "model": "fake",
                        "output_path": "assets/motion/scene-01.mp4",
                        "timing_source": timing_source,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    (video / "cache" / "render").mkdir(parents=True)
    (video / "cache" / "render" / "summary.json").write_text(
        json.dumps(
            {
                "version": 1,
                "run_id": "render-test",
                "rendered_at": "2026-05-20T00:01:00Z",
                "renderer": "fake",
                "manifest_path": "manifest.yaml",
                "manifest_hash": manifest_hash,
                "source_plan": provenance["source_plan"],
                "plan_hash": provenance["plan_hash"],
                "approved_at": provenance["approved_at"],
                "compiled_at": provenance["compiled_at"],
                "planner_mode": provenance["planner_mode"],
                "output_path": "output/video.mp4",
                "output_size_bytes": output_path.stat().st_size,
                "output_duration_sec": 1.0,
                "render_time_sec": 0.1,
                "cue_alignment": {
                    "anchored_music_cues": 1,
                    "anchored_sfx_cues": 0,
                    "anchored_total": 1,
                    "timing_locked": True,
                },
            }
        ),
        encoding="utf-8",
    )

    (video / "cache" / "qa").mkdir(parents=True)
    (video / "cache" / "qa" / "report.json").write_text(
        json.dumps(
            {
                "output_path": str(output_path),
                "ok": True,
                "summary": "3/3 checks passed, 0 error(s), 0 warning(s)",
                "expected_duration_sec": 1.0,
                "actual_duration_sec": 1.0,
                "created_at": "2026-05-20T00:02:00Z",
                "production": {
                    "render_run_id": "render-test",
                    "renderer": "fake",
                    "manifest_hash": manifest_hash,
                    "plan_hash": provenance["plan_hash"],
                    "rendered_output_path": "output/video.mp4",
                    "cue_alignment": {
                        "anchored_music_cues": 1,
                        "anchored_sfx_cues": 0,
                        "anchored_total": 1,
                        "timing_locked": True,
                    },
                },
                "checks": [],
            }
        ),
        encoding="utf-8",
    )
    return video


def _sha256(path: Path) -> str:
    import hashlib

    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
