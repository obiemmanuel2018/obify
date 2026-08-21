from __future__ import annotations

import json
from pathlib import Path

from types import SimpleNamespace
from obify.domain import (
    AssetRef,
    PackagingCandidate,
    PublishPackage,
    ThumbnailArtDirection,
    ThumbnailConcept,
)
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.runtime.persistence import PipelineStatePersistence, load_state_from_plans
from obify.pipeline.contracts.state import PipelineState
from obify.quality.packaging import build_packaging_candidates, review_rendered_packaging
from obify.quality.publisher import write_publish_handoff
from obify.quality.thumbnails import (
    ThumbnailSettings,
    _composite_thumbnail,
    _write_thumbnail_png,
    generate_thumbnail_candidates,
    thumbnail_asset_requests,
)


def _art(strategy: str = "reaction_evidence") -> ThumbnailArtDirection:
    return ThumbnailArtDirection(
        visual_strategy=strategy,  # type: ignore[arg-type]
        primary_subject="A worried food tester",
        emotional_read="Visible hesitation before the first bite",
        supporting_proof="A prepared cassava root",
        composition="Reaction on the right, evidence object on the left.",
        text_safe_zone="left",
        graphic_device="circle",
        evidence_anchor="The script documents preparation and cautious tasting.",
    )


def _raw_candidate(index: int, *, title: str | None = None) -> dict[str, object]:
    strategies = (
        "reaction_evidence",
        "contradiction",
        "mechanism",
        "object",
        "transformation",
        "unanswered_evidence",
    )
    return {
        "candidate_id": f"idea-{index:02d}",
        "title": title or f"The First Bite Changed This Food Forever {index}",
        "title_message": "The first safe bite changed how people used this food.",
        "thumbnail_message": "A worried tester faces one prepared root.",
        "overlay_text": f"FIRST BITE {index}",
        "visual_direction": "A worried tester and one prepared root beside a fire.",
        "source_hint": "opening-proof",
        "viewer_promise": "Learn how dangerous food became shared knowledge.",
        "personal_stakes": "One mistake could harm the whole group.",
        "click_trigger": "Nobody knows whether the preparation worked.",
        "click_question": "Will the first bite prove the food is safe?",
        "claim_support": "The script documents preparation, tasting, and observation.",
        "title_thumbnail_relationship": "The title gives the outcome; the image holds the test.",
        "angle": "human_pressure",
        "art_direction": {
            "visual_strategy": strategies[(index - 1) % len(strategies)],
            "primary_subject": "A worried food tester",
            "emotional_read": "Visible hesitation",
            "supporting_proof": "One prepared root",
            "composition": "Subject and evidence have separate readable zones.",
            "text_safe_zone": "left",
            "graphic_device": "circle",
            "evidence_anchor": "The preparation and tasting are documented in the script.",
        },
    }


def _package() -> PublishPackage:
    return PublishPackage(
        episode_id="episode",
        title="Working title",
        metadata={
            "publisher_packaging_candidates": tuple(
                _raw_candidate(index) for index in range(1, 13)
            )
        },
    )


def test_enhanced_packaging_contract_survives_persistence(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode",
        episode_id="episode",
        settings={},
    )
    concept = ThumbnailConcept(
        concept_id="proof",
        overlay_text="FIRST BITE",
        visual_direction="A worried tester and one prepared root.",
        art_direction=_art(),
    )
    package = PublishPackage(
        episode_id="episode",
        title="The First Bite Changed Everything",
        thumbnail_concepts=(concept,),
        packaging_candidates=(
            PackagingCandidate(
                candidate_id="package-01",
                title="The First Bite Changed Everything",
                thumbnail=concept,
                title_message="The first bite changed the outcome.",
                thumbnail_message="The image holds the danger.",
                click_question="Was it safe?",
                personal_stakes="A whole group depended on the result.",
                selected=True,
            ),
        ),
    )
    PipelineStatePersistence().persist(
        context,
        PipelineState().with_publish_package(package),
        stage_name="upload_package",
    )

    loaded = load_state_from_plans(context).publish_package

    assert loaded is not None
    candidate = loaded.packaging_candidates[0]
    assert candidate.click_question == "Was it safe?"
    assert candidate.thumbnail.art_direction is not None
    assert candidate.thumbnail.art_direction.graphic_device == "circle"


def test_mobile_title_policy_and_visual_scores_are_persisted(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode",
        episode_id="episode",
        settings={
            "publish": {
                "title_style": {
                    "preferred_length": 60,
                    "max_length": 100,
                    "max_emphasized_words": 1,
                }
            }
        },
    )
    long_title = "THIS TITLE " + "keeps adding unsupported generic words " * 4
    package = PublishPackage(
        episode_id="episode",
        title="Working title",
        metadata={
            "publisher_packaging_candidates": (
                _raw_candidate(1, title=long_title),
                _raw_candidate(2, title="You Won't Believe What Happened Next"),
                *tuple(_raw_candidate(index) for index in range(3, 13)),
            )
        },
    )

    result = build_packaging_candidates(context, PipelineState(), package)
    pool = {
        candidate["candidate_id"]: candidate
        for candidate in result.metadata["packaging_candidate_pool"]
    }

    assert pool["idea-01"]["status"] == "ineligible"
    assert any("100-character" in finding for finding in pool["idea-01"]["findings"])
    assert pool["idea-02"]["status"] == "ineligible"
    assert any("generic curiosity" in finding for finding in pool["idea-02"]["findings"])
    assert "visual_strength" in pool["idea-03"]["score_breakdown"]
    assert "mobile_readability" in pool["idea-03"]["score_breakdown"]
    assert {
        candidate["thumbnail"]["art_direction"]["visual_strategy"]
        for candidate in result.metadata["packaging_candidate_pool"]
    } == {
        "reaction_evidence", "contradiction", "mechanism", "object",
        "transformation", "unanswered_evidence",
    }
    assert result.metadata["packaging_title_policy"]["preferred_length"] == 60


def test_prompt_contains_click_contract_and_does_not_use_unrelated_source(
    tmp_path: Path,
) -> None:
    concept = ThumbnailConcept(
        concept_id="proof",
        overlay_text="FIRST BITE",
        visual_direction="A worried tester and one prepared root.",
        source_hint="missing-evidence",
        art_direction=_art(),
    )
    package = PublishPackage(
        episode_id="episode",
        title="The First Bite Changed Everything",
        thumbnail_concepts=(concept,),
        packaging_candidates=(
            PackagingCandidate(
                candidate_id="package-01",
                title="The First Bite Changed Everything",
                thumbnail=concept,
                viewer_promise="Learn how dangerous food became safe.",
                click_trigger="Nobody knows whether the preparation worked.",
                claim_support="The script documents preparation and tasting.",
                title_message="The title communicates a turning point.",
                thumbnail_message="The image adds human danger.",
                click_question="Will the first bite prove it is safe?",
                personal_stakes="One mistake could harm the group.",
            ),
        ),
    )
    unrelated = AssetRef(
        asset_id="unrelated-frame",
        kind="image",
        path="cache/assets/image/unrelated.png",
        metadata={"stage": "visual"},
    )

    request = thumbnail_asset_requests(
        package,
        settings={"publish": {"thumbnail": {"candidate_count": 1}}},
        project_root=tmp_path,
        source_assets=(unrelated,),
    )[0]
    prompt = request.prompt or ""

    assert "Unresolved click question: Will the first bite prove it is safe?" in prompt
    assert "Truthful evidence anchor:" in prompt
    assert "Controlled layout family: reaction_evidence" in prompt
    assert "Do not render words" in prompt
    assert request.metadata["source_asset_id"] is None
    assert request.metadata["reference_images"] == ()
    assert request.metadata["source_resolution_status"] == "missing_explicit_evidence"


def test_missing_visual_reviewer_warns_and_placeholder_is_high_risk(
    tmp_path: Path,
) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode",
        episode_id="episode",
        settings={"publish": {"thumbnail": {"candidate_count": 3}}},
    )
    package = build_packaging_candidates(context, PipelineState(), _package())
    package = generate_thumbnail_candidates(context, package)

    reviewed = review_rendered_packaging(context, package, agents=None)

    assert reviewed.metadata["thumbnail_placeholder"] is True
    assert reviewed.metadata["packaging_visual_review_status"] == "unavailable"
    assert reviewed.metadata["packaging_ctr_risk"] == "high"
    assert reviewed.metadata["thumbnail_quality_report"]["selected_score"] < 0.8



def test_compositor_applies_configured_type_and_transparent_graphic_layer(
    tmp_path: Path, monkeypatch: object
) -> None:
    source = tmp_path / "source.png"
    output = tmp_path / "final.png"
    concept = ThumbnailConcept(
        concept_id="proof",
        overlay_text="FIRST BITE CHANGED EVERYTHING",
        visual_direction="A worried tester and one prepared root.",
        art_direction=_art(),
    )
    package = PublishPackage(
        episode_id="episode",
        title="The First Bite Changed Everything",
        metadata={
            "publish_template": {
                "thumbnail_style": {
                    "font": "Impact",
                    "font_size": 84,
                    "text_position": "right bottom",
                    "text_color": "#FFFFFF",
                    "stroke_color": "#101010",
                    "backplate_color": "#000000",
                    "accent_color": "#FFCC00",
                    "safe_margin": 64,
                    "max_chars_per_line": 12,
                }
            }
        },
    )
    _write_thumbnail_png(
        source,
        concept=concept,
        title=package.title,
        index=1,
        width=1280,
        height=720,
    )
    captured: list[str] = []

    def fake_run(command: list[str], **_: object) -> SimpleNamespace:
        captured.extend(command)
        Path(command[-1]).write_bytes(source.read_bytes())
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr("obify.quality.thumbnails.subprocess.run", fake_run)  # type: ignore[attr-defined]

    assert _composite_thumbnail(
        source,
        output,
        package=package,
        concept=concept,
        settings=ThumbnailSettings(),
    )
    command = " ".join(captured)
    graphic = tmp_path / "final-graphics.png"
    assert "font='Impact'" in command
    assert "fontsize=84" in command
    assert "x=w-text_w-64" in command
    assert "filter_complex" in command
    assert graphic.read_bytes().startswith(bytes.fromhex("89504e470d0a1a0a"))
def test_handoff_exports_variants_previews_report_and_offline_experiment(
    tmp_path: Path,
) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode",
        episode_id="episode",
        settings={"publish": {"thumbnail": {"candidate_count": 3}}},
    )
    package = build_packaging_candidates(context, PipelineState(), _package())
    package = generate_thumbnail_candidates(context, package)
    package = review_rendered_packaging(context, package, agents=None)

    write_publish_handoff(context, package)

    upload = context.project.dist_dir / "upload"
    report = json.loads((upload / "packaging-report.json").read_text(encoding="utf-8"))
    experiment = json.loads(
        (upload / "experiment-manifest.json").read_text(encoding="utf-8")
    )
    variant_manifests = tuple((upload / "variants").glob("*/package.json"))
    previews = tuple((upload / "variants").glob("*/mobile-preview.png"))

    assert len(variant_manifests) == 3
    assert len(previews) == 3
    assert report["high_ctr_risk"] is True
    assert report["visual_review_available"] is False
    assert experiment["primary_metric"] == "impressions_ctr"
    assert experiment["deployment_status"] == "creator_controlled"
    assert experiment["category"] == "packaging"
    assert experiment["status"] == "planned"
    assert {variant["kind"] for variant in experiment["variants"]} == {
        "title", "thumbnail"
    }
    assert all(variant["deployed"] is False for variant in experiment["variants"])
    assert {variant["changed_variable"] for variant in experiment["variants"]} == {
        "title",
        "thumbnail",
    }
