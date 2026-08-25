from __future__ import annotations

from pathlib import Path

from PIL import Image

from obify.domain import AssetRef, AssetRequest
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages.prepare.assets.quality import review_visual_candidate


def _context(tmp_path: Path, **gate: object) -> PipelineContext:
    return PipelineContext(
        project_root=tmp_path,
        episode_id="episode-001",
        settings={
            "output_spec": {"width": 1920, "height": 1072},
            "generation": {"image": {"quality_gate": {"require_vision_review": False, **gate}}},
        },
    )


def _request(**metadata: object) -> AssetRequest:
    return AssetRequest(
        request_id="visual-001",
        kind="image",
        purpose="shot",
        scene_id="scene-001",
        prompt="A coach holds a football.",
        metadata={"stage": "visual", **metadata},
    )


def _image(tmp_path: Path, name: str, size: tuple[int, int], color: str = "navy") -> AssetRef:
    path = tmp_path / "cache" / "assets" / "image" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return AssetRef(asset_id=path.stem, kind="image", path=path.as_posix(), scene_id="scene-001")


def test_quality_gate_requires_exact_target_size(tmp_path: Path) -> None:
    context = _context(tmp_path)
    candidate = _image(tmp_path, "candidate.png", (1280, 715))

    report = review_visual_candidate(
        context=context,
        state=PipelineState(),
        request=_request(),
        candidate=candidate,
        attempt=1,
        accepted_frames=(),
        agents=None,
    )

    assert report.status == "retry"
    assert report.findings[0].check == "dimensions"


def test_duplicate_candidate_retries_unless_intentional_hold(tmp_path: Path) -> None:
    context = _context(tmp_path)
    prior = _image(tmp_path, "prior.png", (1920, 1072))
    candidate = _image(tmp_path, "candidate.png", (1920, 1072))

    rejected = review_visual_candidate(
        context=context,
        state=PipelineState(),
        request=_request(),
        candidate=candidate,
        attempt=1,
        accepted_frames=(prior,),
        agents=None,
    )
    held = review_visual_candidate(
        context=context,
        state=PipelineState(),
        request=_request(intentional_hold=True),
        candidate=candidate,
        attempt=1,
        accepted_frames=(prior,),
        agents=None,
    )

    assert rejected.status == "retry"
    assert held.status == "approved"


def test_reviewer_outage_queues_human_review(tmp_path: Path) -> None:
    context = _context(tmp_path, require_vision_review=True)
    candidate = _image(tmp_path, "candidate.png", (1920, 1072))

    report = review_visual_candidate(
        context=context,
        state=PipelineState(),
        request=_request(),
        candidate=candidate,
        attempt=1,
        accepted_frames=(),
        agents=None,
    )

    assert report.status == "needs_human_review"
    assert report.findings[-1].check == "vision_review"
