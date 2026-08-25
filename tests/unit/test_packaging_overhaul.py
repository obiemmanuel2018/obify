from __future__ import annotations

from dataclasses import asdict
from pathlib import Path

from click.testing import CliRunner
import pytest

import obify.app.cli.commands as _cli_commands  # noqa: F401
from obify.agents import AgentInput, AgentRegistry, AgentResult, MODEL_BACKED_AGENT_ROLES
from obify.app.cli.root import cli
from obify.domain import PackagingCandidate, PublishPackage, ThumbnailConcept
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.runtime.persistence import PipelineStatePersistence, load_state_from_plans
from obify.pipeline.contracts.state import PipelineState
from obify.quality.packaging import build_packaging_candidates
from obify.quality.packaging_cache import packaging_fingerprint, thumbnail_cache_is_valid
from obify.quality.thumbnails import generate_thumbnail_candidates, resolve_thumbnail_settings, thumbnail_asset_requests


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


def test_package_cli_exposes_cache_and_iteration_modes() -> None:
    result = CliRunner().invoke(cli, ["package", "--help"])

    assert result.exit_code == 0
    assert "--force" in result.output
    assert "--copy-only" in result.output
    assert "--thumbnails-only" in result.output
    assert "--skip-visual-review" not in result.output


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


def test_thumbnail_prompt_requires_model_rendered_text_and_arrow(tmp_path: Path) -> None:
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

    assert "Render the exact thumbnail words in the artwork" in prompt
    assert "ONE BITE" in prompt
    assert "Render a bold arrow from the text" in prompt
    assert "currency-green" not in prompt
    assert "money prop" not in prompt
    assert "Obify adds exact overlay text afterward" not in prompt


def test_yaml_thumbnail_prompt_and_reference_are_passed_without_competing_direction(
    tmp_path: Path,
) -> None:
    reference = tmp_path / "messi.jpg"
    reference.write_bytes(b"reference")
    package = PublishPackage(
        episode_id="episode",
        title="The Napkin That Saved Messi's Barcelona Trial",
        thumbnail_concepts=(
            ThumbnailConcept(
                concept_id="yaml-thumbnail-01",
                overlay_text="SAVED HIS TRIAL",
                visual_direction="ignored fallback direction",
            ),
        ),
        metadata={
            "yaml_locked_packaging": True,
            "yaml_thumbnail_prompt": "Real adult Messi beside the restaurant napkin.",
            "yaml_thumbnail_reference_images": (reference.as_posix(),),
        },
    )

    request = thumbnail_asset_requests(
        package,
        settings={"publish": {"thumbnail": {"candidate_count": 1}}},
        project_root=tmp_path,
    )[0]

    assert request.prompt.startswith("Real adult Messi beside the restaurant napkin.")
    assert "ignored fallback direction" not in (request.prompt or "")
    assert request.reference_images == (reference.as_posix(),)
    assert request.metadata["reference_images"] == (reference.as_posix(),)


def test_thumbnail_prompt_includes_episode_guide_for_each_variation(tmp_path: Path) -> None:
    package = PublishPackage(
        episode_id="episode",
        title="The Napkin That Changed Lionel Messi's Life",
        thumbnail_concepts=(
            ThumbnailConcept(
                concept_id="napkin-test",
                overlay_text="SIGNED?",
                visual_direction="A fictional young footballer beside one ordinary restaurant napkin.",
            ),
        ),
        metadata={
            "publish_template": {
                "thumbnail_guide": (
                    "Use a fictional 13-year-old footballer and one ordinary napkin as the proof subjects; "
                    "keep the composition simple and mobile-readable."
                )
            }
        },
    )

    request = thumbnail_asset_requests(
        package,
        settings={"publish": {"thumbnail": {"candidate_count": 1}}},
        project_root=tmp_path,
    )[0]

    assert "HIGHEST-PRIORITY EPISODE THUMBNAIL DIRECTION:" in (request.prompt or "")
    assert "one ordinary napkin as the proof subjects" in (request.prompt or "")


def test_thumbnail_settings_are_locked_to_one_creator_thumbnail() -> None:
    settings = resolve_thumbnail_settings(
        {"publish": {"thumbnail": {"candidate_count": 3, "selected_candidate": "auto"}}}
    )

    assert settings.candidate_count == 1
    assert settings.selected_candidate == 1


def test_thumbnail_settings_disable_provider_concurrency() -> None:
    settings = resolve_thumbnail_settings(
        {"publish": {"thumbnail": {"candidate_count": 3, "max_concurrent_requests": 99}}}
    )

    assert settings.max_concurrent_requests == 1


def test_packaging_fingerprint_ignores_thumbnail_guide_but_thumbnail_cache_does_not(tmp_path: Path) -> None:
    base_settings = {
        "title": "Episode",
        "publish": {
            "thumbnail": {
                "candidate_count": 1,
                "guide": "First guide",
            }
        },
    }
    changed_settings = {
        **base_settings,
        "publish": {"thumbnail": {"candidate_count": 1, "guide": "Second guide"}},
    }
    first_context = PipelineContext(project_root=tmp_path / "first", episode_id="episode", settings=base_settings)
    changed_context = PipelineContext(project_root=tmp_path / "changed", episode_id="episode", settings=changed_settings)
    package = PublishPackage(
        episode_id="episode",
        title="Episode",
        thumbnail_concepts=(
            ThumbnailConcept(concept_id="thumb", overlay_text="ONE", visual_direction="One clear subject."),
        ),
    )

    assert packaging_fingerprint(first_context, PipelineState()) == packaging_fingerprint(
        changed_context, PipelineState()
    )
    assert package.metadata.get("thumbnail_fingerprint") is None
    assert not thumbnail_cache_is_valid(first_context, package, provider_name="test")


def test_thumbnail_generation_produces_one_creator_locked_candidate(tmp_path: Path) -> None:
    class _Provider:
        name = "test-provider"

        def output_suffix(self, request):
            return ".png"

        def generate(self, request, output_path):
            from PIL import Image

            output_path.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (1280, 720), (20, 20, 20)).save(output_path)
            from obify.domain import AssetRef

            return AssetRef(asset_id=request.request_id, kind="image", path=str(output_path))

    context = PipelineContext(
        project_root=tmp_path / "episode",
        episode_id="episode",
        settings={"publish": {"thumbnail": {"candidate_count": 1}}},
    )
    package = PublishPackage(
        episode_id="episode",
        title="Episode",
        thumbnail_concepts=tuple(
            ThumbnailConcept(
                concept_id=f"concept-{index}",
                overlay_text=f"ONE {index}",
                visual_direction=f"A specific subject variation {index}.",
            )
            for index in range(1, 4)
        ),
    )

    result = generate_thumbnail_candidates(context, package, provider=_Provider())

    assert [item.candidate_id for item in result.thumbnail_candidates] == ["thumbnail-01"]
    assert [item["candidate_id"] for item in result.metadata["thumbnail_prompts"]] == ["thumbnail-01"]


def test_thumbnail_provider_error_is_recorded_under_warn_policy(tmp_path: Path) -> None:
    class _FailingProvider:
        name = "failing-provider"

        def output_suffix(self, request):
            return ".png"

        def generate(self, request, output_path):
            raise RuntimeError("provider unavailable")

    context = PipelineContext(
        project_root=tmp_path / "episode",
        episode_id="episode",
        settings={
            "publish": {
                "packaging": {"quality_policy": "warn"},
                "thumbnail": {"candidate_count": 1},
            }
        },
    )
    package = PublishPackage(
        episode_id="episode",
        title="Episode",
        thumbnail_concepts=(
            ThumbnailConcept(concept_id="concept", overlay_text="ONE", visual_direction="One clear subject."),
        ),
    )

    result = generate_thumbnail_candidates(context, package, provider=_FailingProvider())

    assert result.metadata["thumbnail_generation_errors"][0]["candidate_id"] == "thumbnail-01"
    assert result.metadata["thumbnail_placeholder"] is True


def test_thumbnail_provider_error_blocks_under_block_policy(tmp_path: Path) -> None:
    class _FailingProvider:
        name = "failing-provider"

        def output_suffix(self, request):
            return ".png"

        def generate(self, request, output_path):
            raise RuntimeError("provider unavailable")

    context = PipelineContext(
        project_root=tmp_path / "episode",
        episode_id="episode",
        settings={
            "publish": {
                "packaging": {"quality_policy": "block"},
                "thumbnail": {"candidate_count": 1},
            }
        },
    )
    package = PublishPackage(
        episode_id="episode",
        title="Episode",
        thumbnail_concepts=(
            ThumbnailConcept(concept_id="concept", overlay_text="ONE", visual_direction="One clear subject."),
        ),
    )

    with pytest.raises(RuntimeError, match="block policy"):
        generate_thumbnail_candidates(context, package, provider=_FailingProvider())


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
