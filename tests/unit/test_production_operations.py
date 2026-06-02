import json
from pathlib import Path

import yaml
from click.testing import CliRunner

from obify.cli.main import cli
from obify.core.cache_maintenance import clean_video_cache
from obify.core.operations_report import inspect_operations, write_operations_report
from obify.core.publishability import inspect_publishability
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


def test_cache_clean_command_removes_research_area(tmp_path: Path):
    video = tmp_path / "video"
    (video / "cache" / "research").mkdir(parents=True)
    (video / "cache" / "research" / "dossier.json").write_text("{}", encoding="utf-8")
    (video / "cache" / "generation").mkdir(parents=True)
    (video / "cache" / "generation" / "summary.json").write_text("{}", encoding="utf-8")

    result = CliRunner().invoke(cli, ["cache", "clean", str(video), "--research"])

    assert result.exit_code == 0, result.output
    assert not (video / "cache" / "research").exists()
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


def test_operations_report_surfaces_budget_research_and_cache_retention(tmp_path: Path):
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
                "estimated_total_usd": 1.25,
                "jobs": [],
            }
        ),
        encoding="utf-8",
    )
    (video / "cache" / "research").mkdir(parents=True)
    (video / "cache" / "research" / "raw.json").write_text(
        json.dumps({"error": "source fetch timed out"}),
        encoding="utf-8",
    )
    (video / "cache" / "research" / "costs.json").write_text(
        json.dumps({"estimated_total_usd": 0.15}),
        encoding="utf-8",
    )

    report = inspect_operations(video, generation_budget_usd=0.5)
    path = write_operations_report(report)
    data = json.loads(path.read_text(encoding="utf-8"))

    assert report.ok is False
    assert report.budgets[0].within_limit is False
    assert report.research.failures == ("source fetch timed out",)
    assert data["research"]["estimated_total_usd"] == 0.15
    assert any(item["name"] == "research" for item in data["cache"])
    assert any("exceeds" in issue for issue in data["issues"])


def test_ops_report_command_writes_operational_json(tmp_path: Path):
    video = tmp_path / "video"
    video.mkdir(parents=True)

    result = CliRunner().invoke(
        cli,
        ["ops", "report", str(video), "--generation-budget", "1"],
    )

    assert result.exit_code == 1
    assert "Ops report: needs attention" in result.output
    assert "stage DAG: not current" in result.output
    report_path = video / "cache" / "ops" / "report.json"
    assert report_path.exists()
    data = json.loads(report_path.read_text(encoding="utf-8"))
    assert data["version"] == 1
    assert data["budgets"][0]["name"] == "generation"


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
    video.mkdir(parents=True)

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
    assert "OK      publishability" in result.output
    assert "OK      final_output" in result.output
    assert (video / "cache" / "qa" / "publishability.json").exists()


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
    assert data["artifacts"]["publishability"]["ok"] is True
    assert data["artifacts"]["render"]["cue_alignment"]["anchored_total"] == 1
    assert data["artifacts"]["qa"]["cue_alignment"]["timing_locked"] is True


def test_news_publishability_blocks_missing_evidence_artifacts(tmp_path: Path):
    video = _write_ready_production_video(tmp_path)
    _write_news_script_frontmatter(video)
    _write_news_presentation_plan(video)

    report = inspect_publishability(video)

    assert report.ok is False
    checks = {issue.check for issue in report.errors}
    assert "editorial_verification" in checks
    assert "media_rights" in checks


def test_news_publishability_passes_with_verification_media_and_source_overlay(tmp_path: Path):
    video = _write_ready_production_video(tmp_path)
    _write_news_script_frontmatter(video)
    _write_news_presentation_plan(video)
    (video / "cache" / "editorial").mkdir(parents=True)
    (video / "cache" / "editorial" / "verification.json").write_text(
        json.dumps(
            {
                "version": 1,
                "policy": "cited_claims",
                "ok": True,
                "issues": [],
                "checked_scene_ids": ["scene-01"],
                "checked_claim_ids": ["claim-1"],
                "metadata": {"content_mode": "news", "strict": True},
            }
        ),
        encoding="utf-8",
    )
    (video / "cache" / "media").mkdir(parents=True)
    (video / "cache" / "media" / "resolution.json").write_text(
        json.dumps(
            {
                "version": 1,
                "ok": True,
                "candidates": [],
                "production_assets": [],
                "warnings": [],
                "errors": [],
            }
        ),
        encoding="utf-8",
    )

    report = inspect_publishability(video)

    assert report.ok is True
    assert report.content_mode == "news"


def test_publishability_fixture_matrix_reaches_each_content_profile(tmp_path: Path):
    modes = ("documentary", "storytelling", "fictional", "news")

    for mode in modes:
        video = _write_ready_production_video(tmp_path / mode)
        if mode == "news":
            _write_news_script_frontmatter(video)
            _write_news_presentation_plan(video)
            _write_news_evidence_artifacts(video)
        elif mode != "documentary":
            _write_profile_script_frontmatter(video, content_mode=mode)

        report = inspect_publishability(video)

        assert report.ok is True, (mode, report.summary())
        assert report.content_mode == mode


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
    video = tmp_path / "video" if tmp_path.name != "video" else tmp_path
    video.mkdir(parents=True)
    (video / "script.md").write_text(
        "## Scene 01\n\nVoiceover:\nHello.\n\nVisual:\nA quiet room.\n",
        encoding="utf-8",
    )
    runner = CliRunner()
    assert runner.invoke(cli, ["plan", str(video)]).exit_code == 0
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
                "compiled_at": provenance["compiled_at"],
                "planner_mode": provenance.get("planner_mode"),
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
    (video / "cache" / "presentation").mkdir(parents=True)
    (video / "cache" / "presentation" / "plan.json").write_text(
        json.dumps(
            {
                "version": 1,
                "template_family": "documentary",
                "style_pack": "classic_documentary",
                "seed": "video",
                "scenes": [
                    {
                        "scene_id": "scene-01",
                        "pattern": "full_frame_visual",
                        "variant": "default",
                    }
                ],
                "metadata": {},
            }
        ),
        encoding="utf-8",
    )
    (video / "cache" / "presentation" / "qa.json").write_text(
        json.dumps({"ok": True, "summary": "OK: presentation plan is ready"}),
        encoding="utf-8",
    )
    (video / "cache" / "timeline").mkdir(parents=True)
    (video / "cache" / "timeline" / "timeline.json").write_text(
        json.dumps({"title": "Ops Video", "slug": "video", "duration_sec": 1.0}),
        encoding="utf-8",
    )
    return video


def _write_news_script_frontmatter(video: Path) -> None:
    (video / "script.md").write_text(
        (
            "---\n"
            "content_mode: news\n"
            "format_profile: reported_update\n"
            "reporting_cutoff: 2026-06-02T10:00:00Z\n"
            "---\n\n"
            "## Scene 01\n\nVoiceover:\nAccording to the report, growth rose.\n\n"
            "Visual:\nA verified data card.\n"
        ),
        encoding="utf-8",
    )


def _write_profile_script_frontmatter(video: Path, *, content_mode: str) -> None:
    (video / "script.md").write_text(
        (
            "---\n"
            f"content_mode: {content_mode}\n"
            "format_profile: long_form_narrative\n"
            "---\n\n"
            "## Scene 01\n\n"
            "Voiceover:\nHello.\n\n"
            "Visual:\nA quiet room.\n"
        ),
        encoding="utf-8",
    )


def _write_news_evidence_artifacts(video: Path) -> None:
    (video / "cache" / "editorial").mkdir(parents=True, exist_ok=True)
    (video / "cache" / "editorial" / "verification.json").write_text(
        json.dumps(
            {
                "version": 1,
                "policy": "cited_claims",
                "ok": True,
                "issues": [],
                "checked_scene_ids": ["scene-01"],
                "checked_claim_ids": ["claim-1"],
                "metadata": {"content_mode": "news", "strict": True},
            }
        ),
        encoding="utf-8",
    )
    (video / "cache" / "media").mkdir(parents=True, exist_ok=True)
    (video / "cache" / "media" / "resolution.json").write_text(
        json.dumps(
            {
                "version": 1,
                "ok": True,
                "candidates": [],
                "production_assets": [],
                "warnings": [],
                "errors": [],
            }
        ),
        encoding="utf-8",
    )


def _write_news_presentation_plan(video: Path) -> None:
    (video / "cache" / "presentation").mkdir(parents=True, exist_ok=True)
    (video / "cache" / "presentation" / "plan.json").write_text(
        json.dumps(
            {
                "version": 1,
                "template_family": "news",
                "style_pack": "news_brief",
                "seed": "video",
                "scenes": [
                    {
                        "scene_id": "scene-01",
                        "pattern": "headline_card",
                        "variant": "default",
                    }
                ],
                "events": [
                    {
                        "id": "source-1",
                        "scene_id": "scene-01",
                        "component": "source_lower_third",
                        "from_frame": 0,
                        "duration_in_frames": 90,
                        "props": {"source": "Central Bank report"},
                    }
                ],
                "metadata": {},
            }
        ),
        encoding="utf-8",
    )


def _sha256(path: Path) -> str:
    import hashlib

    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
