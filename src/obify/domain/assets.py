from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


AssetKind = Literal["voiceover", "image", "video", "music", "sfx", "subtitle", "data"]
AssetStatus = Literal["requested", "generated", "selected", "failed"]
AssetPurpose = Literal["shot", "character_reference"]


@dataclass(frozen=True)
class AssetRequest:
    """Intent for an asset that should be generated or selected."""

    request_id: str
    kind: AssetKind
    scene_id: str | None = None
    prompt: str | None = None
    duration_sec: float | None = None
    beat_id: str | None = None
    script_segment_id: str | None = None
    style_tags: tuple[str, ...] = ()
    required: bool = True
    purpose: AssetPurpose = "shot"
    character_ids: tuple[str, ...] = ()
    reference_images: tuple[str, ...] = ()
    depends_on_request_ids: tuple[str, ...] = ()
    output_path: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AssetRef:
    """Resolved media or data artifact that can be consumed by renderers."""

    asset_id: str
    kind: AssetKind
    path: str
    scene_id: str | None = None
    beat_id: str | None = None
    status: AssetStatus = "generated"
    duration_sec: float | None = None
    width: int | None = None
    height: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AssetPlan:
    """Resolved asset paths and metadata for the production timeline."""

    requests: tuple[AssetRequest, ...] = ()
    assets: tuple[AssetRef, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)
