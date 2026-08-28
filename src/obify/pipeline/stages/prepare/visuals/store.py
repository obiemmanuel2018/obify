"""Inspectable, per-clip persistence for visual-direction requests."""

from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
import json
from pathlib import Path
from typing import Any

from obify.domain import AssetReference, AssetRequest, Clip
from obify.pipeline.contracts.context import PipelineContext
from .prompts import build_style_lock, compile_visual_language
from .requests import VISUAL_PROVIDER_PROMPT_CONTRACT_VERSION


VISUAL_REQUEST_STORE_SCHEMA = 5


@dataclass(frozen=True)
class VisualRequestStore:
    """Make one visual request file the source of truth for one timed clip."""

    context: PipelineContext

    @property
    def root(self) -> Path:
        return self.context.project.plans_dir / "visuals"

    @property
    def requests_dir(self) -> Path:
        return self.root / "requests"

    @property
    def manifest_path(self) -> Path:
        return self.root / "manifest.json"

    def load(
        self, clips: tuple[Clip, ...], *, input_fingerprint: str | None
    ) -> dict[str, AssetRequest]:
        if input_fingerprint is None:
            return {}
        requests: dict[str, AssetRequest] = {}
        for clip in clips:
            path = self.request_path(clip.clip_id)
            if not path.exists():
                continue
            try:
                payload = self.context.manifests.read_json(path)
            except (OSError, ValueError):
                continue
            request = _request_from_payload(payload, clip=clip)
            if request is not None:
                if (
                    request.metadata.get("visual_provider_prompt_contract_version")
                    != VISUAL_PROVIDER_PROMPT_CONTRACT_VERSION
                ):
                    # The director's old wording can contain a retired channel
                    # policy (for example, forced unreadable text), so it must
                    # be directed again rather than merely restyled at Fal.
                    continue
                current_style_lock = build_style_lock(
                    compile_visual_language(self.context.settings)
                )
                metadata = {
                    **request.metadata,
                    # Recompile on load so channel style edits invalidate old provider
                    # prompts instead of preserving a stale lock from the request file.
                    "visual_style_lock": current_style_lock,
                    "visual_style_lock_version": 5,
                }
                request = replace(request, metadata=metadata)
                requests[clip.clip_id] = request
        return requests

    def save(
        self, request: AssetRequest, *, clip_id: str, input_fingerprint: str | None
    ) -> None:
        if input_fingerprint is None:
            return
        self.context.manifests.write_json(
            self.request_path(clip_id),
            {
                "schema": VISUAL_REQUEST_STORE_SCHEMA,
                "clip_id": clip_id,
                "input_fingerprint": input_fingerprint,
                "clip_fingerprint": _request_clip_fingerprint(clip_id, request),
                "recent_shot_history_fingerprint": request.metadata.get(
                    "recent_shot_history_fingerprint"
                ),
                "request": request,
            },
        )

    def write_manifest(
        self,
        clips: tuple[Clip, ...],
        requests_by_clip: dict[str, AssetRequest],
        *,
        input_fingerprint: str | None,
        promise_alignment: dict[str, str] | None = None,
    ) -> None:
        self.context.manifests.write_json(
            self.manifest_path,
            {
                "schema": VISUAL_REQUEST_STORE_SCHEMA,
                "input_fingerprint": input_fingerprint,
                "shared": {
                    "stage": "visual",
                    "visual_source": "clip_plan",
                    "asset_action_default": "generate",
                    **({"promise_alignment": promise_alignment} if promise_alignment else {}),
                },
                "clip_count": len(clips),
                "completed_clip_count": len(requests_by_clip),
                "clips": [
                    {
                        "clip_id": clip.clip_id,
                        "scene_id": clip.scene_id,
                        "request_file": f"requests/{_clip_filename(clip.clip_id)}.json",
                        "status": "ready" if clip.clip_id in requests_by_clip else "missing",
                        "request_id": (
                            requests_by_clip[clip.clip_id].request_id
                            if clip.clip_id in requests_by_clip
                            else None
                        ),
                    }
                    for clip in clips
                ],
            },
        )

    def compact_existing(self) -> int:
        """Remove inherited timing metadata from already-saved visual requests."""
        if not self.requests_dir.exists():
            return 0
        updated = 0
        for path in self.requests_dir.glob("*.json"):
            try:
                payload = self.context.manifests.read_json(path)
            except (OSError, ValueError):
                continue
            request = payload.get("request") if isinstance(payload, dict) else None
            metadata = request.get("metadata") if isinstance(request, dict) else None
            if not isinstance(metadata, dict):
                continue
            compact = _compact_metadata(metadata)
            if compact == metadata:
                continue
            request["metadata"] = compact
            self.context.manifests.write_json(path, payload)
            updated += 1
        if updated:
            manifest = (
                self.context.manifests.read_json(self.manifest_path)
                if self.manifest_path.exists()
                else {}
            )
            if not isinstance(manifest, dict):
                manifest = {}
            manifest["shared"] = {
                "stage": "visual",
                "visual_source": "clip_plan",
                "asset_action_default": "generate",
            }
            self.context.manifests.write_json(self.manifest_path, manifest)
        return updated

    def request_path(self, clip_id: str) -> Path:
        return self.requests_dir / f"{_clip_filename(clip_id)}.json"


def _request_from_payload(payload: object, *, clip: Clip) -> AssetRequest | None:
    if not isinstance(payload, dict):
        return None
    if payload.get("schema") != VISUAL_REQUEST_STORE_SCHEMA:
        return None
    if payload.get("clip_id") != clip.clip_id:
        return None
    request = payload.get("request")
    if not isinstance(request, dict):
        return None
    request_metadata = request.get("metadata")
    if not isinstance(request_metadata, dict) or request_metadata.get("clip_id") != clip.clip_id:
        return None
    request_id = request.get("request_id")
    kind = request.get("kind")
    if not isinstance(request_id, str) or not request_id or kind not in {"image", "video"}:
        return None
    result = AssetRequest(
        request_id=request_id,
        kind=kind,
        scene_id=_string_or_none(request.get("scene_id")),
        prompt=_string_or_none(request.get("prompt")),
        duration_sec=_float_or_none(request.get("duration_sec")),
        beat_id=_string_or_none(request.get("beat_id")),
        script_segment_id=_string_or_none(request.get("script_segment_id")),
        style_tags=_strings(request.get("style_tags")),
        required=request.get("required") is not False,
        purpose="character_reference" if request.get("purpose") == "character_reference" else "shot",
        character_ids=_strings(request.get("character_ids")),
        reference_images=_strings(request.get("reference_images")),
        references=_references(request.get("references")),
        depends_on_request_ids=_strings(request.get("depends_on_request_ids")),
        output_path=_string_or_none(request.get("output_path")),
        metadata=request_metadata,
    )
    stored_clip_fingerprint = payload.get("clip_fingerprint")
    if isinstance(stored_clip_fingerprint, str):
        return result if stored_clip_fingerprint == _planned_clip_fingerprint(clip) else None
    return _refresh_legacy_request(result, clip) if _legacy_request_matches_clip(result, clip) else None


def _request_clip_fingerprint(clip_id: str, request: AssetRequest) -> str:
    """Keep a visual decision until its timed-clip input changes, not until unrelated state changes."""
    metadata = request.metadata
    return _fingerprint(
        {
            "clip_id": clip_id,
            "scene_id": request.scene_id,
            "duration_sec": request.duration_sec,
            "narration": metadata.get("narration"),
            "viewer_takeaway": metadata.get("viewer_takeaway"),
            "visual_purpose": metadata.get("visual_purpose"),
            "visual_moment": metadata.get("visual_moment"),
            "source_ids": metadata.get("source_ids"),
            "claim_ids": metadata.get("claim_ids"),
            "motion_style": metadata.get("motion_style"),
            "storyboard": metadata.get("storyboard"),
        }
    )


def _planned_clip_fingerprint(clip: Clip) -> str:
    return _fingerprint(
        {
            "clip_id": clip.clip_id,
            "scene_id": clip.scene_id,
            "duration_sec": round(clip.duration_sec, 2),
            "narration": clip.narration,
            "viewer_takeaway": clip.viewer_takeaway or clip.metadata.get("viewer_takeaway"),
            "visual_purpose": (
                clip.visual_purpose
                or clip.metadata.get("visual_purpose")
                or clip.metadata.get("clip_purpose")
            ),
            "visual_moment": clip.metadata.get("visual_moment"),
            "source_ids": tuple(str(item) for item in clip.metadata.get("source_ids") or ()),
            "claim_ids": tuple(str(item) for item in clip.metadata.get("claim_ids") or ()),
            "motion_style": clip.motion_style,
            "storyboard": clip.metadata.get("storyboard"),
        }
    )


def _fingerprint(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _legacy_request_matches_clip(request: AssetRequest, clip: Clip) -> bool:
    """One-time compatibility for request files saved before clip fingerprints existed."""
    return (
        request.beat_id == clip.clip_id
        and request.scene_id == clip.scene_id
        and bool(request.prompt)
    )


def _refresh_legacy_request(request: AssetRequest, clip: Clip) -> AssetRequest:
    """Preserve the approved prompt while updating metadata now owned by timed clips."""
    metadata = {
        **request.metadata,
        "narration": clip.narration,
        "viewer_takeaway": clip.viewer_takeaway or clip.metadata.get("viewer_takeaway"),
        "visual_purpose": (
            clip.visual_purpose
            or clip.metadata.get("visual_purpose")
            or clip.metadata.get("clip_purpose")
        ),
        "visual_moment": clip.metadata.get("visual_moment"),
        "source_ids": tuple(str(item) for item in clip.metadata.get("source_ids") or ()),
        "claim_ids": tuple(str(item) for item in clip.metadata.get("claim_ids") or ()),
        "motion_style": clip.motion_style,
        "storyboard": clip.metadata.get("storyboard"),
    }
    return replace(request, duration_sec=round(clip.duration_sec, 2), metadata=metadata)


def _compact_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    """Keep the visual decision, not the timing plan copied into old requests."""
    compact: dict[str, Any] = {}
    for key in (
        "stage",
        "clip_id",
        "narration",
        "viewer_takeaway",
        "visual_purpose",
        "visual_moment",
        "source_ids",
        "claim_ids",
        "motion_style",
        "recent_shot_history_fingerprint",
        "shot_summary",
        "cast",
        "visual_style_lock",
        "visual_style_lock_version",
        "visual_provider_prompt_contract_version",
        "storyboard",
        "scene_storyboard",
        "source_path",
        "visual_director_trace",
        "agent_diagnostics",
    ):
        if key in metadata:
            compact[key] = metadata[key]
    action = metadata.get("asset_action", metadata.get("visual_director_asset_action", "generate"))
    if action != "generate":
        compact["asset_action"] = action
    compact["previous_clip"] = _compact_neighbor(
        metadata.get("previous_clip") or metadata.get("previous_clip_summary")
    )
    compact["next_clip"] = _compact_neighbor(
        metadata.get("next_clip") or metadata.get("next_clip_summary")
    )
    return {key: value for key, value in compact.items() if value is not None}


def _compact_neighbor(value: object) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    return {
        key: value[key]
        for key in ("clip_id", "scene_id", "scene_changed", "visual_purpose")
        if value.get(key) is not None
    }


def _clip_filename(clip_id: str) -> str:
    allowed = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-"
    if not clip_id or any(character not in allowed for character in clip_id):
        raise ValueError(f"visual clip ID cannot be used as a request filename: {clip_id!r}")
    return clip_id


def _strings(value: object) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(item for item in value if isinstance(item, str))


def _references(value: object) -> tuple[AssetReference, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    parsed: list[AssetReference] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        path = item.get("path")
        role = item.get("role")
        character_id = item.get("character_id")
        if not isinstance(path, str) or role not in {"character_identity", "previous_frame", "style"}:
            continue
        parsed.append(
            AssetReference(
                path=path,
                role=role,
                character_id=character_id if isinstance(character_id, str) else None,
            )
        )
    return tuple(parsed)


def _string_or_none(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _float_or_none(value: object) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None
