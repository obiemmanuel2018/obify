from __future__ import annotations

from pathlib import Path
from dataclasses import replace

from obify.domain import AssetDecision, AssetDecisionPlan, AssetPlan, AssetRef, AssetRequest
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages.prepare.assets.continuity import (
    asset_matches_continuity,
    continuity_stale_request_ids,
    resolve_visual_continuity,
)
from obify.pipeline.stages.prepare.assets.stage import AssetStage


def _context(tmp_path: Path) -> PipelineContext:
    return PipelineContext(
        project_root=tmp_path,
        episode_id="episode-001",
        settings={"generation": {"image": {"quality_gate": {"enabled": False}}}},
    )


def _visual(request_id: str, scene_id: str = "scene-001") -> AssetRequest:
    return AssetRequest(
        request_id=request_id,
        kind="image",
        purpose="shot",
        scene_id=scene_id,
        prompt=f"Current visual for {request_id}.",
        reference_images=("character-reference.png",),
        metadata={"stage": "visual", "clip_id": request_id},
    )


def _asset(tmp_path: Path, request: AssetRequest) -> AssetRef:
    path = tmp_path / "cache" / "assets" / "image" / f"{request.request_id}.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"image")
    return AssetRef(
        asset_id=request.request_id,
        kind="image",
        path=path.as_posix(),
        scene_id=request.scene_id,
        metadata={"provider": "fake"},
    )


def test_same_scene_frame_is_secondary_to_current_prompt(tmp_path: Path) -> None:
    context = _context(tmp_path)
    first = _visual("visual-001")
    second = _visual("visual-002")
    previous = _asset(tmp_path, first)

    resolved = resolve_visual_continuity(
        context, second, previous_frame=previous, max_reference_images=None
    )

    assert resolved.mode == "character_plus_previous_frame"
    assert resolved.request.reference_images == (
        "character-reference.png",
        previous.path,
    )
    assert "ANATOMY:" not in resolved.request.prompt
    assert "CURRENT CLIP IS AUTHORITATIVE" not in resolved.request.prompt
    assert "REFERENCE ROLES:" not in resolved.request.prompt
    assert resolved.request.metadata["previous_frame_request_id"] == "visual-001"
    assert resolved.request.metadata["resolved_reference_count"] == 2


def test_anatomy_guidance_is_added_only_for_people_visuals(tmp_path: Path) -> None:
    context = _context(tmp_path)
    people = AssetRequest(
        request_id="visual-people",
        kind="image",
        purpose="shot",
        scene_id="scene-001",
        prompt="A woman holds a football in both hands.",
        metadata={"stage": "visual"},
    )

    resolved = resolve_visual_continuity(
        context, people, previous_frame=None, max_reference_images=None
    )

    assert "ANATOMY: natural, coherent human anatomy and believable hand poses" in resolved.request.prompt


def test_scene_boundary_and_reference_capacity_do_not_displace_character_reference(
    tmp_path: Path,
) -> None:
    context = _context(tmp_path)
    prior = _asset(tmp_path, _visual("visual-001", "scene-001"))

    boundary = resolve_visual_continuity(
        context, _visual("visual-002", "scene-002"), previous_frame=prior, max_reference_images=None
    )
    capacity = resolve_visual_continuity(
        context, _visual("visual-003"), previous_frame=prior, max_reference_images=1
    )

    assert boundary.mode == "character_only"
    assert capacity.mode == "character_only"
    assert capacity.request.reference_images == ("character-reference.png",)

    imported = AssetRef(
        asset_id=prior.asset_id,
        kind=prior.kind,
        path=prior.path,
        scene_id=prior.scene_id,
        metadata={"imported": True},
    )
    unavailable = resolve_visual_continuity(
        context, _visual("visual-004"), previous_frame=imported, max_reference_images=None
    )
    assert unavailable.mode == "character_only"


def test_legacy_later_same_scene_assets_are_stale_but_first_frame_is_reused(tmp_path: Path) -> None:
    context = _context(tmp_path)
    first = _visual("visual-001")
    second = _visual("visual-002")
    assets = {first.request_id: _asset(tmp_path, first), second.request_id: _asset(tmp_path, second)}

    assert continuity_stale_request_ids(context, (first, second), assets) == {"visual-002"}


class _ImageProvider:
    name = "fake"
    max_reference_images = None

    def __init__(self) -> None:
        self.requests: list[AssetRequest] = []

    def output_suffix(self, request: AssetRequest) -> str:
        return ".png"

    def generate(self, request: AssetRequest, output_path: Path) -> AssetRef:
        self.requests.append(request)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"image")
        return AssetRef(
            asset_id=request.request_id,
            kind="image",
            path=output_path.as_posix(),
            scene_id=request.scene_id,
            metadata={"provider": self.name, "reference_model_used": bool(request.reference_images)},
        )


class _FingerprintImageProvider(_ImageProvider):
    def generation_fingerprint(self, request: AssetRequest) -> str:
        return "fingerprint-v1"


def test_asset_stage_honors_cached_decision_with_fingerprinted_provider(tmp_path: Path) -> None:
    provider = _FingerprintImageProvider()
    request = replace(_visual("visual-001"), reference_images=())
    output = tmp_path / "cache" / "assets" / "image" / "visual-001.png"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(b"cached image")
    request = replace(
        request,
        metadata={**request.metadata, "asset_decision_kind": "cache"},
    )
    decision = AssetDecision(
        decision_id="asset-decision-001",
        request_id=request.request_id,
        kind="cache",
        asset_kind=request.kind,
        reason="A cached generated output exists for this request.",
        estimated_cost=0.0,
    )
    state = PipelineState(
        assets=AssetPlan(requests=(request,)),
        asset_decisions=AssetDecisionPlan(decisions=(decision,)),
    )

    result = AssetStage(provider=provider).run(_context(tmp_path), state)

    assert provider.requests == []
    asset = result.assets.assets[0]  # type: ignore[union-attr]
    assert asset.metadata["cached"] is True
    assert asset.metadata["image_generation_fingerprint"] == "fingerprint-v1"


def test_thumbnail_generation_does_not_use_shot_quality_candidates(tmp_path: Path) -> None:
    provider = _ImageProvider()
    request = replace(
        _visual("thumbnail-01"),
        purpose="shot",
        reference_images=(),
        metadata={"stage": "thumbnail", "publish_thumbnail": True},
    )
    context = replace(
        _context(tmp_path),
        settings={"generation": {"image": {"quality_gate": {"enabled": True}}}},
    )

    result = AssetStage(provider=provider).run(
        context, PipelineState(assets=AssetPlan(requests=(request,)))
    )

    assert len(provider.requests) == 1
    assert (tmp_path / "cache" / "assets" / "image" / "thumbnail-01.png").exists()
    assert not (tmp_path / "cache" / "assets" / "image" / "candidates").exists()
    assert result.assets is not None


def test_asset_stage_passes_previous_generated_frame_only_to_provider(tmp_path: Path) -> None:
    provider = _ImageProvider()
    first = _visual("visual-001")
    second = _visual("visual-002")
    state = PipelineState(assets=AssetPlan(requests=(first, second)))

    result = AssetStage(provider=provider).run(_context(tmp_path), state)

    assert len(provider.requests) == 2
    assert len(provider.requests[0].reference_images) == 1
    assert provider.requests[1].reference_images[-1].endswith("visual-001.png")
    second_asset = next(asset for asset in result.assets.assets if asset.asset_id == "visual-002")  # type: ignore[union-attr]
    assert second_asset.metadata["continuity_mode"] == "character_plus_previous_frame"
    assert asset_matches_continuity(
        second_asset,
        resolve_visual_continuity(
            _context(tmp_path),
            second,
            previous_frame=next(asset for asset in result.assets.assets if asset.asset_id == "visual-001"),  # type: ignore[union-attr]
            max_reference_images=None,
        ),
    )
