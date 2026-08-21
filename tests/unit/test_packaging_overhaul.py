from __future__ import annotations

from dataclasses import asdict
from pathlib import Path

from obify.agents import AgentInput, AgentRegistry, AgentResult, MODEL_BACKED_AGENT_ROLES
from obify.domain import PackagingCandidate, PublishPackage, ThumbnailConcept
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.runtime.persistence import PipelineStatePersistence, load_state_from_plans
from obify.pipeline.contracts.state import PipelineState
from obify.quality.packaging import build_packaging_candidates
from obify.quality.thumbnails import resolve_thumbnail_settings, thumbnail_asset_requests


def _raw_candidate(index: int) -> dict[str, object]:
    return {
        "candidate_id": f"idea-{index:02d}",
        "title": f"One Bite, Then They Waited {index}",
        "overlay_text": f"WAIT {index}",
        "visual_direction": (
            "One hungry person tasting a root while a tense group watches beside the fire."
        ),
        "source_hint": "Opening scene evidence.",
        "viewer_promise": "How communities turned dangerous meals into shared food knowledge.",
        "click_trigger": "The group cannot know whether the first bite is safe.",
        "claim_support": "The script documents trial, preparation, observation, and communal memory.",
        "title_thumbnail_relationship": (
            "The title withholds the result while the image supplies the human test."
        ),
        "angle": "human_pressure",
    }


def test_packaging_reviewer_is_a_model_backed_override_role() -> None:
    assert "packaging_reviewer" in MODEL_BACKED_AGENT_ROLES


def test_packaging_builds_twelve_pairs_and_projects_three_ranked_finalists(
    tmp_path: Path,
) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode",
        episode_id="episode",
        settings={"publish": {"thumbnail": {"candidate_count": 3, "selected_candidate": "auto"}}},
    )
    package = PublishPackage(
        episode_id="episode",
        title="Working Title",
        thumbnail_concepts=(
            ThumbnailConcept(
                concept_id="working",
                overlay_text="WHAT CHANGED?",
                visual_direction="A generic working concept.",
            ),
        ),
        metadata={
            "publisher_packaging_candidates": tuple(
                _raw_candidate(index) for index in range(1, 13)
            )
        },
    )

    class _Reviewer:
        name = "independent_packaging_reviewer"
        role = "packaging_reviewer"

        def run(self, inputs: AgentInput) -> AgentResult:
            assert inputs.role == "packaging_reviewer"
            assert len(inputs.context["candidates"]) == 12
            rankings = []
            for index in range(1, 13):
                rankings.append(
                    {
                        "candidate_id": f"idea-{index:02d}",
                        "eligible": True,
                        "clarity_curiosity": index / 12,
                        "title_thumbnail_complement": index / 12,
                        "specificity_stakes": index / 12,
                        "novelty": 0.9,
                        "channel_fit": 0.9,
                        "findings": [],
                    }
                )
            return AgentResult().with_intent(
                rankings=rankings,
                finalist_ids=["idea-12", "idea-11", "idea-10"],
                selected_candidate_id="idea-12",
                selection_reason="The twelfth pair is clearest.",
                overall_risk="low",
            )

    result = build_packaging_candidates(
        context,
        PipelineState(),
        package,
        agents=AgentRegistry(agents={}).with_agent(_Reviewer()),
    )

    assert result.metadata["packaging_idea_count"] == 12
    assert len(result.packaging_candidates) == 3
    assert result.title == "One Bite, Then They Waited 12"
    assert result.packaging_candidates[0].selected is True
    assert result.thumbnail_concepts[0].concept_id == "idea-12-thumbnail"


def test_thumbnail_prompt_is_cross_niche_and_leaves_text_to_compositor(tmp_path: Path) -> None:
    package = PublishPackage(
        episode_id="episode",
        title="Someone Had to Eat It First",
        thumbnail_concepts=(
            ThumbnailConcept(
                concept_id="food-test",
                overlay_text="ONE BITE",
                visual_direction="One ancient person tastes cassava while the group waits.",
            ),
        ),
    )
    request = thumbnail_asset_requests(
        package,
        settings={"publish": {"thumbnail": {"candidate_count": 1}}},
        project_root=tmp_path,
    )[0]
    prompt = request.prompt or ""

    assert "Generate image artwork only" in prompt
    assert "Obify adds exact overlay text afterward" in prompt
    assert "currency-green" not in prompt
    assert "money prop" not in prompt
    assert "ONE BITE" not in prompt


def test_thumbnail_selection_accepts_auto_and_legacy_integer() -> None:
    automatic = resolve_thumbnail_settings(
        {"publish": {"thumbnail": {"candidate_count": 3, "selected_candidate": "auto"}}}
    )
    legacy = resolve_thumbnail_settings(
        {"publish": {"thumbnail": {"candidate_count": 3, "selected_candidate": 2}}}
    )

    assert automatic.selected_candidate == "auto"
    assert legacy.selected_candidate == 2


def test_generic_fallback_overlay_is_removed() -> None:
    context = PipelineContext(
        project_root=Path("episode"),
        episode_id="episode",
        settings={"publish": {"thumbnail": {"candidate_count": 1}}},
    )
    package = PublishPackage(
        episode_id="episode",
        title="The Poison Taste-Testers Who Saved Humanity",
        thumbnail_concepts=(
            ThumbnailConcept(
                concept_id="bad",
                overlay_text="WHY NOW?",
                visual_direction="One person tastes a root while the group waits.",
            ),
        ),
    )

    result = build_packaging_candidates(context, PipelineState(), package)

    assert result.thumbnail_concepts[0].overlay_text == ""
    assert "???" not in str(asdict(result.packaging_candidates[0]))

def test_packaging_candidates_survive_persistence_round_trip(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode",
        episode_id="episode",
        settings={},
    )
    package = PublishPackage(
        episode_id="episode",
        title="One Bite While Everyone Waited",
        packaging_candidates=(
            PackagingCandidate(
                candidate_id="package-01",
                title="One Bite While Everyone Waited",
                thumbnail=ThumbnailConcept(
                    concept_id="package-01-thumbnail",
                    overlay_text="ONE BITE",
                    visual_direction="One taster and one bowl while a group waits.",
                ),
                viewer_promise="How risky food became shared knowledge.",
                selected=True,
            ),
        ),
    )
    state = PipelineState().with_publish_package(package)

    PipelineStatePersistence().persist(
        context,
        state,
        stage_name="upload_package",
    )
    loaded = load_state_from_plans(context)

    assert loaded.publish_package is not None
    candidate = loaded.publish_package.packaging_candidates[0]
    assert isinstance(candidate, PackagingCandidate)
    assert isinstance(candidate.thumbnail, ThumbnailConcept)
    assert candidate.thumbnail.overlay_text == "ONE BITE"
