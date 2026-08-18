from __future__ import annotations

from pathlib import Path

from obify.domain import (
    AssetPlan,
    AssetRef,
    AssetRequest,
    ContinuityQualityDecision,
)
from obify.pipeline import PipelineContext, PipelineState
from obify.pipeline.stages import ContinuityQualityStage


class _CapturingShotReviewer:
    name = "capturing-shot-reviewer"

    def __init__(self) -> None:
        self.asset_path: str | None = None
        self.reference_paths: tuple[str, ...] = ()

    def review_shot(
        self,
        request: AssetRequest,
        asset: AssetRef,
        *,
        reference_paths: tuple[str, ...],
        attempt: int = 1,
    ) -> ContinuityQualityDecision:
        self.asset_path = asset.path
        self.reference_paths = reference_paths
        return ContinuityQualityDecision(
            subject_id=asset.asset_id,
            subject_kind="shot",
            status="approved",
            reason="The supplied project-relative media was available for review.",
            attempt=attempt,
        )


def test_continuity_quality_resolves_media_against_supplied_project_root(
    tmp_path: Path,
) -> None:
    project_root = tmp_path / "episode"
    context = PipelineContext(project_root=project_root, episode_id="episode")
    asset_path = project_root / "cache" / "assets" / "image" / "visual-001.png"
    reference_path = project_root / "cache" / "assets" / "characters" / "taster.png"
    asset_path.parent.mkdir(parents=True, exist_ok=True)
    reference_path.parent.mkdir(parents=True, exist_ok=True)
    asset_path.write_bytes(b"image")
    reference_path.write_bytes(b"reference")
    request = AssetRequest(
        request_id="visual-001",
        kind="image",
        prompt="A poison-tasting scene.",
        metadata={
            "character_ids": ("taster",),
            "required_reference_images": ("cache/assets/characters/taster.png",),
        },
    )
    state = PipelineState(
        assets=AssetPlan(
            requests=(request,),
            assets=(
                AssetRef(
                    asset_id=request.request_id,
                    kind="image",
                    path="cache/assets/image/visual-001.png",
                ),
            ),
        )
    )
    reviewer = _CapturingShotReviewer()

    reviewed = ContinuityQualityStage(reviewer=reviewer).run(context, state)

    assert reviewer.asset_path == asset_path.as_posix()
    assert reviewer.reference_paths == (reference_path.as_posix(),)
    assert reviewed.assets.assets[0].path == "cache/assets/image/visual-001.png"
