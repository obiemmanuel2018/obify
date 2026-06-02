import asyncio
import hashlib
import json
from pathlib import Path

import yaml
from click.testing import CliRunner

from obify.cli.main import cli
from obify.core.publishability import inspect_publishability, write_publishability_report
from obify.core.stages import inspect_stage_dag, write_stage_dag_report
from obify.research import RawResearchResult, ResearchRequest, ResearchService
from obify.research.providers import ManualResearchProvider


def test_phase12_profile_smoke_fixtures_reach_publishability(tmp_path: Path):
    cases = (
        ("documentary-story", "documentary", "long_form_narrative"),
        ("fictional-short", "fictional", "long_form_narrative"),
        ("news-reported-update", "news", "reported_update"),
        ("news-explainer", "news", "explainer"),
        ("hybrid-reported-documentary", "news", "timeline"),
    )

    for slug, content_mode, format_profile in cases:
        video = _write_phase12_fixture(
            tmp_path / slug,
            content_mode=content_mode,
            format_profile=format_profile,
            include_news_evidence=content_mode == "news",
        )

        report = inspect_publishability(video)
        write_publishability_report(report)

        assert report.ok is True, (slug, report.summary(), [item.to_dict() for item in report.errors])
        assert report.content_mode == content_mode
        assert report.format_profile == format_profile


def test_phase12_news_fixture_blocks_clearly_without_evidence(tmp_path: Path):
    video = _write_phase12_fixture(
        tmp_path / "news-missing-evidence",
        content_mode="news",
        format_profile="reported_update",
        include_news_evidence=False,
    )

    report = inspect_publishability(video)

    assert report.ok is False
    errors = {item.check: item.message for item in report.errors}
    assert errors["editorial_verification"] == "cache/editorial/verification.json is missing for news"
    assert errors["media_rights"] == "cache/media/resolution.json is missing for news"
    assert report.next_command and "script.md" in report.next_command


def test_phase12_full_news_fixture_reaches_current_stage_dag(tmp_path: Path):
    video = _write_phase12_fixture(
        tmp_path / "news-full-chain",
        content_mode="news",
        format_profile="reported_update",
        include_news_evidence=True,
    )
    publishability = inspect_publishability(video)
    write_publishability_report(publishability)

    report = inspect_stage_dag(video)
    write_stage_dag_report(report)

    assert publishability.ok is True
    assert report.ok is True
    assert report.next_command is None
    assert {stage.id for stage in report.stages} >= {
        "research.raw",
        "research.dossier",
        "editorial.verification",
        "media.plan",
        "presentation.plan",
        "publishability.report",
    }


def test_phase12_documentary_and_fiction_do_not_require_research_for_publishability(tmp_path: Path):
    for slug, content_mode in (("documentary-no-research", "documentary"), ("fiction-no-research", "fictional")):
        video = _write_phase12_fixture(
            tmp_path / slug,
            content_mode=content_mode,
            format_profile="long_form_narrative",
            include_news_evidence=False,
            include_research=False,
        )

        report = inspect_publishability(video)

        assert report.ok is True, (slug, report.summary())
        assert not (video / "cache" / "research" / "dossier.json").exists()


def _write_phase12_fixture(
    video: Path,
    *,
    content_mode: str,
    format_profile: str,
    include_news_evidence: bool,
    include_research: bool = True,
) -> Path:
    video.mkdir(parents=True)
    _write_story(video, content_mode=content_mode, format_profile=format_profile)
    if include_research:
        _write_manual_research(video, content_mode=content_mode, format_profile=format_profile)
    _write_development_artifacts(video, content_mode=content_mode)
    if include_news_evidence:
        _write_editorial_verification(video)
        _write_presentation_director_artifact(video, content_mode=content_mode)
    _write_script(video, content_mode=content_mode, format_profile=format_profile)
    _compile_plan_and_manifest(video, content_mode=content_mode)
    _write_generation_outputs(video)
    _write_presentation_plan(video, content_mode=content_mode)
    if include_news_evidence:
        _write_media_resolution(video)
    _write_timeline(video)
    _write_render_and_qa(video)
    return video


def _write_story(video: Path, *, content_mode: str, format_profile: str) -> None:
    reporting_cutoff = (
        "reporting_cutoff: 2026-06-02T10:00:00Z\n"
        if content_mode == "news"
        else ""
    )
    (video / "story.md").write_text(
        (
            "---\n"
            f"title: {video.name}\n"
            f"content_mode: {content_mode}\n"
            f"format_profile: {format_profile}\n"
            f"{reporting_cutoff}"
            "---\n\n"
            "A concise source brief for a deterministic Phase 12 smoke fixture.\n"
        ),
        encoding="utf-8",
    )


def _write_manual_research(video: Path, *, content_mode: str, format_profile: str) -> None:
    result = RawResearchResult(
        report="Manual research fixture with one supported claim.",
        sources=(
            {
                "id": "source_01",
                "url": "https://example.com/official-report",
                "title": "Official Fixture Report",
                "publisher": "Example Data Office",
                "source_type": "primary",
                "published_at": "2026-06-02T09:00:00Z",
            },
        ),
        claims=(
            {
                "id": "claim_01",
                "text": "The reported value increased.",
                "source_ids": ["source_01"],
                "status": "supported",
                "confidence": "high",
                "as_of": "2026-06-02T10:00:00Z",
            },
        ),
        media_candidates=(
            {
                "id": "media_01",
                "kind": "chart_source",
                "url": "https://example.com/official-report#chart",
                "source_id": "source_01",
                "rights_status": "unknown",
            },
        ),
        costs={"estimated_total_usd": 0.0},
    )
    request = ResearchRequest(
        query=f"{video.name} fixture",
        content_path=video / "story.md",
        reporting_cutoff="2026-06-02T10:00:00Z",
        content_mode=content_mode,
        format_profile=format_profile,
    )
    asyncio.run(ResearchService(ManualResearchProvider(result)).research(request, cache_dir=video / "cache" / "research"))


def _write_development_artifacts(video: Path, *, content_mode: str) -> None:
    cache = video / "cache" / "development"
    _write_json(
        cache / "01-producer.json",
        {
            "stage": "producer",
            "summary": "Producer fixture.",
            "data": {"target_duration": "30s", "content_mode": content_mode},
        },
    )
    _write_json(
        cache / "02-story-editor.json",
        {
            "stage": "story_editor",
            "summary": "Editorial map fixture.",
            "data": {"narrative_beats": [{"id": "beat_01", "summary": "Fixture beat."}]},
        },
    )
    _write_json(
        cache / "03-scene-writer.json",
        {
            "stage": "scene_writer",
            "summary": "Scene fixture.",
            "data": {
                "scenes": [
                    {
                        "id": "scene-01",
                        "title": "Fixture Scene",
                        "voiceover": "According to the report, the value increased.",
                        "claim_ids": ["claim_01"] if content_mode == "news" else [],
                        "source_ids": ["source_01"] if content_mode == "news" else [],
                    }
                ]
            },
        },
    )
    _write_presentation_director_artifact(video, content_mode=content_mode)
    _write_json(
        cache / "05-visual-director.json",
        {
            "stage": "visual_director",
            "summary": "Visual fixture.",
            "data": {"visuals": [], "characters": []},
        },
    )
    _write_json(
        cache / "06-sound-music-designer.json",
        {
            "stage": "sound_music_designer",
            "summary": "Audio fixture.",
            "data": {"ambience": [], "sfx": [], "music_arcs": []},
        },
    )
    _write_json(
        cache / "07-script-assembly.json",
        {
            "stage": "script_assembly",
            "summary": "Script assembled.",
            "data": {"scene_count": 1},
        },
    )


def _write_presentation_director_artifact(video: Path, *, content_mode: str) -> None:
    _write_json(
        video / "cache" / "development" / "04-presentation-director.json",
        {
            "stage": "presentation_director",
            "summary": "Presentation fixture.",
            "data": {
                "version": 1,
                "treatment": {
                    "template_family": "news" if content_mode == "news" else "documentary",
                    "style_pack": "news_brief" if content_mode == "news" else "documentary_editorial",
                },
                "scenes": [
                    {
                        "scene_id": "scene-01",
                        "pattern": "headline_card" if content_mode == "news" else "full_frame_visual",
                        "intensity": "medium",
                    }
                ],
            },
        },
    )


def _write_script(video: Path, *, content_mode: str, format_profile: str) -> None:
    reporting_cutoff = (
        "reporting_cutoff: 2026-06-02T10:00:00Z\n"
        if content_mode == "news"
        else ""
    )
    (video / "script.md").write_text(
        (
            "---\n"
            f"content_mode: {content_mode}\n"
            f"format_profile: {format_profile}\n"
            f"{reporting_cutoff}"
            "---\n\n"
            "## Scene 01\n\n"
            "Voiceover:\nAccording to the report, the value increased.\n\n"
            "Visual:\nA verified fixture visual.\n"
        ),
        encoding="utf-8",
    )


def _compile_plan_and_manifest(video: Path, *, content_mode: str) -> None:
    runner = CliRunner()
    plan_result = runner.invoke(cli, ["plan", str(video)])
    assert plan_result.exit_code == 0, plan_result.output
    if content_mode == "news":
        plan_path = video / "cache" / "planning" / "plan.json"
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        for scene in plan.get("scenes", []):
            if not isinstance(scene, dict):
                continue
            for clip in scene.get("visual_clips", []):
                if isinstance(clip, dict) and not clip.get("source_path"):
                    clip["media_usage"] = "illustrative_generation"
        _write_json(plan_path, plan)
    manifest_result = runner.invoke(cli, ["manifest", "compile", str(video), "--force"])
    assert manifest_result.exit_code == 0, manifest_result.output


def _write_generation_outputs(video: Path) -> None:
    voiceover = video / "assets" / "voiceover" / "scene-01.mp3"
    motion = video / "assets" / "motion" / "scene-01.mp4"
    voiceover.parent.mkdir(parents=True, exist_ok=True)
    motion.parent.mkdir(parents=True, exist_ok=True)
    voiceover.write_bytes(b"voiceover")
    motion.write_bytes(b"motion")
    _write_json(
        video / "cache" / "generation" / "summary.json",
        {
            "version": 2,
            "run_id": "phase12-generation",
            "generated_at": "2026-06-02T10:01:00Z",
            "ok": True,
            "total_jobs": 2,
            "counts": {"succeeded": 2, "failed": 0},
            "estimated_total_usd": 0.0,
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
                    "timing_source": "measured_voiceover",
                },
            ],
        },
    )


def _write_editorial_verification(video: Path) -> None:
    _write_json(
        video / "cache" / "editorial" / "verification.json",
        {
            "version": 1,
            "policy": "cited_claims",
            "ok": True,
            "issues": [],
            "checked_scene_ids": ["scene-01"],
            "checked_claim_ids": ["claim_01"],
            "metadata": {"content_mode": "news", "strict": True},
        },
    )


def _write_media_resolution(video: Path) -> None:
    _write_json(
        video / "cache" / "media" / "resolution.json",
        {
            "version": 1,
            "ok": True,
            "candidates": [
                {
                    "id": "media_01",
                    "decision": "generate_alternative",
                    "rights_status": "unknown",
                }
            ],
            "production_assets": [],
            "warnings": [],
            "errors": [],
        },
    )


def _write_presentation_plan(video: Path, *, content_mode: str) -> None:
    is_news = content_mode == "news"
    _write_json(
        video / "cache" / "presentation" / "plan.json",
        {
            "version": 1,
            "template_family": "news" if is_news else "documentary",
            "style_pack": "news_brief" if is_news else "documentary_editorial",
            "seed": video.name,
            "scenes": [
                {
                    "scene_id": "scene-01",
                    "pattern": "headline_card" if is_news else "full_frame_visual",
                    "variant": "default",
                }
            ],
            "events": (
                [
                    {
                        "id": "source-01",
                        "scene_id": "scene-01",
                        "component": "source_lower_third",
                        "from_frame": 0,
                        "duration_in_frames": 90,
                        "props": {"source": "Official Fixture Report"},
                    }
                ]
                if is_news
                else []
            ),
            "metadata": {},
        },
    )
    _write_json(
        video / "cache" / "presentation" / "qa.json",
        {"ok": True, "summary": "OK: presentation plan is ready"},
    )


def _write_timeline(video: Path) -> None:
    _write_json(
        video / "cache" / "timeline" / "timeline.json",
        {"title": video.name, "slug": video.name, "duration_sec": 1.0},
    )


def _write_render_and_qa(video: Path) -> None:
    manifest_path = video / "manifest.yaml"
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    provenance = manifest["provenance"]
    manifest_hash = _sha256(manifest_path)
    output_path = video / "output" / f"{video.name}.mp4"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(b"phase-12-render-output")
    _write_json(
        video / "cache" / "render" / "summary.json",
        {
            "version": 1,
            "run_id": "phase12-render",
            "rendered_at": "2026-06-02T10:02:00Z",
            "renderer": "fake",
            "manifest_path": "manifest.yaml",
            "manifest_hash": manifest_hash,
            "source_plan": provenance["source_plan"],
            "plan_hash": provenance["plan_hash"],
            "compiled_at": provenance["compiled_at"],
            "planner_mode": provenance.get("planner_mode"),
            "output_path": f"output/{video.name}.mp4",
            "output_size_bytes": output_path.stat().st_size,
            "output_duration_sec": 1.0,
            "render_time_sec": 0.1,
            "cue_alignment": {
                "anchored_music_cues": 1,
                "anchored_sfx_cues": 0,
                "anchored_total": 1,
                "timing_locked": True,
            },
        },
    )
    _write_json(
        video / "cache" / "qa" / "report.json",
        {
            "output_path": str(output_path),
            "ok": True,
            "summary": "3/3 checks passed, 0 error(s), 0 warning(s)",
            "expected_duration_sec": 1.0,
            "actual_duration_sec": 1.0,
            "created_at": "2026-06-02T10:03:00Z",
            "production": {
                "render_run_id": "phase12-render",
                "renderer": "fake",
                "manifest_hash": manifest_hash,
                "plan_hash": provenance["plan_hash"],
                "rendered_output_path": f"output/{video.name}.mp4",
                "cue_alignment": {
                    "anchored_music_cues": 1,
                    "anchored_sfx_cues": 0,
                    "anchored_total": 1,
                    "timing_locked": True,
                },
            },
            "checks": [],
        },
    )


def _write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _sha256(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
