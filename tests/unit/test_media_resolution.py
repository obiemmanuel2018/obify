from pathlib import Path

import pytest

from obify.core.settings import PlanningSettings
from obify.media import (
    MediaResolutionError,
    media_context_for_role,
    resolve_media,
    validate_visual_media_usage,
)
from obify.planning import manifest_dict_from_plan, parse_script
from obify.planning.development.agents.base import build_role_agent_input
from obify.planning.development.agents.visual_director.run import SPEC as VISUAL_DIRECTOR_SPEC
from obify.planning.development.models import (
    ContentDevelopmentRequest,
    DevelopedScene,
    DevelopedScript,
    VisualClip,
)
from obify.planning.development.pipeline.context import DevelopmentChainContext, StageResult
from obify.planning.development.renderer import render_developed_script
from obify.planning.models import PlannedAsset, PlannedVisualClip, ProductionPlan, ScenePlan


def _request(tmp_path: Path, *, approvals=None) -> ContentDevelopmentRequest:
    return ContentDevelopmentRequest(
        path=tmp_path / "news.md",
        frontmatter={},
        title="News",
        body="Reported update.",
        content_mode="news",
        format_profile="reported_update",
        reporting_cutoff="2026-06-02T00:00:00Z",
        research_dossier={
            "version": 1,
            "media_candidates": [
                {
                    "id": "media-1",
                    "kind": "image",
                    "url": "https://example.com/photo.jpg",
                    "source_id": "source-1",
                    "caption": "Official photo",
                    "rights_status": "unknown",
                }
            ],
        },
        media_approvals=approvals,
    )


def test_discovered_media_is_not_production_ready_without_approval(tmp_path: Path):
    report = resolve_media(_request(tmp_path))

    assert report.ok
    assert report.production_assets == ()
    assert report.candidates[0].decision == "review_required"


def test_publishable_media_requires_approved_rights_and_local_file(tmp_path: Path):
    with pytest.raises(MediaResolutionError):
        resolve_media(
            _request(
                tmp_path,
                approvals={
                    "media-1": {
                        "decision": "publishable",
                        "rights_status": "unknown",
                        "local_path": "assets/news/photo.jpg",
                    }
                },
            )
        )


@pytest.mark.parametrize("decision", ["reference_only", "generate_alternative", "blocked"])
def test_reviewed_non_publishable_media_is_not_a_production_asset(tmp_path: Path, decision: str):
    report = resolve_media(
        _request(
            tmp_path,
            approvals={
                "media-1": {
                    "decision": decision,
                    "rights_status": "unknown",
                    "notes": "Reviewed for production use.",
                }
            },
        )
    )

    assert report.ok
    assert report.production_assets == ()
    assert report.candidates[0].decision == decision


def test_visual_media_context_exposes_decisions_without_raw_candidate_urls(tmp_path: Path):
    report = resolve_media(
        _request(
            tmp_path,
            approvals={
                "media-1": {
                    "decision": "reference_only",
                    "rights_status": "unknown",
                    "attribution": "Example News",
                }
            },
        )
    )
    context = (
        StageResult(stage="media_resolution", summary="resolved", data=report.to_dict()),
    )

    media_context = media_context_for_role("visual_director", context)

    assert media_context is not None
    assert media_context["production_assets"] == []
    assert media_context["candidate_decisions"] == [
        {
            "id": "media-1",
            "kind": "image",
            "source_id": "source-1",
            "caption": "Official photo",
            "decision": "reference_only",
            "rights_status": "unknown",
        }
    ]
    assert "url" not in media_context["candidate_decisions"][0]


def test_visual_director_receives_only_approved_production_media(tmp_path: Path):
    asset = tmp_path / "assets" / "news" / "photo.jpg"
    asset.parent.mkdir(parents=True)
    asset.write_bytes(b"image")
    report = resolve_media(
        _request(
            tmp_path,
            approvals={
                "media-1": {
                    "decision": "publishable",
                    "rights_status": "licensed",
                    "local_path": "assets/news/photo.jpg",
                    "attribution": "Example News",
                }
            },
        )
    )
    context = DevelopmentChainContext(
        request=_request(tmp_path),
        artifacts=(
            StageResult(stage="media_resolution", summary="resolved", data=report.to_dict()),
        ),
    )

    payload = build_role_agent_input(VISUAL_DIRECTOR_SPEC, context, PlanningSettings())
    user_payload = __import__("json").loads(payload["input"])

    assert "media_candidates" not in user_payload["research_dossier"]
    assert user_payload["media_context"]["production_assets"][0]["local_path"] == "assets/news/photo.jpg"


def test_existing_media_clip_survives_script_and_manifest_compilation():
    script = DevelopedScript(
        title="News",
        scenes=(
            DevelopedScene(
                id="scene_01",
                title="Headline",
                voiceover="A verified update.",
                visual_clips=(
                    VisualClip(
                        type="still",
                        prompt="Approved official image.",
                        source_path="assets/news/photo.jpg",
                        media_candidate_id="media-1",
                        media_source_id="source-1",
                        media_usage="publishable",
                        media_attribution="Example News",
                    ),
                ),
            ),
        ),
    )
    parsed = parse_script(render_developed_script(script))
    parsed_clip = parsed.scenes[0].visual_clips[0]
    assert parsed_clip.source_path == "assets/news/photo.jpg"
    assert parsed_clip.media_candidate_id == "media-1"

    plan = ProductionPlan(
        version=1,
        title="News",
        slug="news",
        source_script="script.md",
        defaults={},
        scenes=(
            ScenePlan(
                id="scene_01",
                title="Headline",
                duration="3s",
                voiceover=None,
                visual_clips=(
                    PlannedVisualClip(
                        id="scene_01_clip_01",
                        type="still",
                        asset=PlannedAsset(kind="still", output="assets/stills/unused.png"),
                        source_path=parsed_clip.source_path,
                        media_candidate_id=parsed_clip.media_candidate_id,
                    ),
                ),
            ),
        ),
    )

    clip = manifest_dict_from_plan(plan)["scenes"][0]["visuals"][0]
    assert clip == {
        "id": "scene_01_clip_01",
        "type": "still",
        "path": "assets/news/photo.jpg",
    }


def test_news_visual_cannot_invent_a_source_path(tmp_path: Path):
    context = (
        StageResult(
            stage="media_resolution",
            summary="resolved",
            data={"production_assets": []},
        ),
    )

    with pytest.raises(ValueError, match="not an approved production asset"):
        validate_visual_media_usage(
            _request(tmp_path),
            {
                "visuals": [
                    {
                        "scene_id": "scene-01",
                        "clips": [
                            {
                                "prompt": "Unreviewed image.",
                                "source_path": "assets/news/invented.jpg",
                                "media_candidate_id": "media-1",
                                "media_usage": "publishable",
                            }
                        ],
                    }
                ]
            },
            context,
        )


def test_news_generated_visual_usage_is_derived_from_missing_source_path(tmp_path: Path):
    request = _request(tmp_path)
    context = DevelopmentChainContext(
        request=request,
        artifacts=(
            StageResult(
                stage="scene_writer",
                summary="scene",
                data={
                    "scenes": [
                        {
                            "id": "scene-01",
                            "title": "Headline",
                            "voiceover": "A verified update.",
                        }
                    ]
                },
            ),
            StageResult(
                stage="visual_director",
                summary="visuals",
                data={
                    "visuals": [
                        {
                            "scene_id": "scene-01",
                            "clips": [
                                {
                                    "type": "still",
                                    "prompt": "Realistic editorial b-roll of the reported setting.",
                                }
                            ],
                        }
                    ],
                    "characters": [],
                },
            ),
        ),
    )

    script = __import__(
        "obify.planning.development.assembly.assembler",
        fromlist=["assemble_developed_script"],
    ).assemble_developed_script(context)

    assert script.scenes[0].visual_clips[0].media_usage == "illustrative_generation"
