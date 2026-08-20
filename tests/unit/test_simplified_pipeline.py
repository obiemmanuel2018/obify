from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from PIL import Image

from obify.domain import (
    AssetPlan,
    AssetRef,
    AssetRequest,
    CharacterProfile,
    ContinuityBinding,
    ContinuityPlan,
)
from obify.pipeline.context import PipelineContext
from obify.pipeline.graph import PIPELINE_STAGE_GRAPH_VERSION, PRODUCTION_STAGE_ORDER
from obify.pipeline.persistence import PipelineStatePersistence
from obify.pipeline.presets import build_production_stages
from obify.pipeline.state import PipelineState
from obify.quality.continuity_proof import build_continuity_proof_report
from obify.quality.reference_validation import (
    CharacterReferenceValidationError,
    validate_character_reference_image,
)


EXPECTED_STAGES = (
    "plan_foundation",
    "story",
    "plan_validation",
    "voiceover",
    "timing",
    "visual",
    "character_continuity",
    "assets",
    "render",
    "finalize",
    "review",
)


def test_default_graph_is_the_canonical_thirteen_milestones() -> None:
    assert PIPELINE_STAGE_GRAPH_VERSION == 2
    assert PRODUCTION_STAGE_ORDER == EXPECTED_STAGES
    assert tuple(stage.name for stage in build_production_stages()) == EXPECTED_STAGES


def test_character_reference_validation_rejects_bad_or_small_images(tmp_path: Path) -> None:
    malformed = tmp_path / "malformed.png"
    malformed.write_bytes(b"not-an-image")
    with pytest.raises(CharacterReferenceValidationError):
        validate_character_reference_image(malformed)

    undersized = tmp_path / "small.png"
    Image.new("RGB", (64, 64), "white").save(undersized)
    with pytest.raises(CharacterReferenceValidationError):
        validate_character_reference_image(undersized)


def test_binding_only_continuity_proof_needs_no_quality_plan(tmp_path: Path) -> None:
    reference = tmp_path / "elijah.png"
    asset = tmp_path / "shot.png"
    Image.new("RGB", (512, 512), "white").save(reference)
    Image.new("RGB", (1280, 720), "white").save(asset)
    request = AssetRequest(
        request_id="visual-001",
        kind="image",
        metadata={"character_ids": ("elijah",)},
    )
    state = PipelineState(
        assets=AssetPlan(
            requests=(request,),
            assets=(
                AssetRef(
                    asset_id="visual-001",
                    kind="image",
                    path=asset.name,
                    metadata={
                        "required_reference_images_delivered": (reference.name,),
                    },
                ),
            ),
        ),
        continuity=ContinuityPlan(
            characters=(
                CharacterProfile(
                    character_id="elijah",
                    scope="generated",
                    lock="high",
                    status="ready",
                    reference_images=(reference.name,),
                    approved=True,
                    source="generated_reference",
                ),
            ),
            bindings=(
                ContinuityBinding(
                    request_id="visual-001",
                    character_ids=("elijah",),
                    lock="high",
                    reference_images=(reference.name,),
                    required_reference_images=(reference.name,),
                ),
            ),
        ),
    )

    proof = build_continuity_proof_report(state, project_root=tmp_path)

    assert proof["verification_mode"] == "binding_only"
    assert proof["ready"] is True
    assert proof["reference_quality_status"] == "not_used"
    assert proof["shot_quality_status"] == "not_used"

    asset.unlink()
    completed_assets = replace(
        state.assets,
        metadata={"asset_generation_stage": "assets"},
    )
    blocked = build_continuity_proof_report(
        replace(state, assets=completed_assets), project_root=tmp_path
    )
    assert blocked["status"] == "blocked"
    assert blocked["ready"] is False


def test_new_snapshot_persists_graph_version_two(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode", episode_id="episode")

    PipelineStatePersistence().persist(context, PipelineState(), stage_name="plan_foundation")

    payload = context.manifests.read_json(context.cache.pipeline_artifact("latest"))
    assert payload["stage_graph_version"] == 2


