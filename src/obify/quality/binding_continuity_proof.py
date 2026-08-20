from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from obify.pipeline.state import PipelineState


ContinuityProofStatus = Literal["ready", "pending", "advisory", "blocked"]


def build_binding_continuity_proof(
    state: PipelineState,
    *,
    project_root: Path | None = None,
) -> dict[str, Any]:
    """Verify deterministic identity binding and provider delivery only."""

    requests = _continuity_requests(state)
    continuity = state.continuity
    bindings = (
        {binding.request_id: binding for binding in continuity.bindings}
        if continuity is not None
        else {}
    )
    profiles = (
        {profile.character_id: profile for profile in continuity.characters}
        if continuity is not None
        else {}
    )
    assets = (
        {asset.asset_id: asset for asset in state.assets.assets} if state.assets is not None else {}
    )
    asset_generation_complete = bool(
        state.assets is not None and state.assets.metadata.get("asset_generation_stage") == "assets"
    )
    issues: list[dict[str, Any]] = []
    reports: list[dict[str, Any]] = []
    anchor_reports: list[dict[str, Any]] = []
    visual_plan = state.visual_plan
    anchors = visual_plan.anchors.anchors if visual_plan is not None else ()
    for anchor in anchors:
        valid = (
            anchor.status == "ready"
            and bool(anchor.path)
            and _valid_file(str(anchor.path), project_root=project_root)
        )
        if not valid:
            issues.append(
                _issue(
                    "production_anchor_not_ready",
                    f"{anchor.anchor_id} is missing or not technically ready.",
                )
            )
        anchor_reports.append(
            {
                "anchor_id": anchor.anchor_id,
                "kind": anchor.kind,
                "subject_id": anchor.subject_id,
                "revision": anchor.revision,
                "path": anchor.path,
                "ready": valid,
            }
        )

    if requests and continuity is None:
        issues.append(_issue("continuity_missing", "No continuity plan was produced."))

    for request in requests:
        request_id = str(request.request_id)
        declared_ids = _character_ids(request.metadata)
        binding = bindings.get(request_id)
        if binding is None:
            issues.append(_issue("missing_binding", f"{request_id} has no continuity binding."))
            reports.append({"request_id": request_id, "bound": False, "ready": False})
            continue

        managed_ids = tuple(
            character_id
            for character_id in binding.character_ids
            if _is_managed(profiles.get(character_id))
        )
        missing_profiles = tuple(
            character_id for character_id in managed_ids if character_id not in profiles
        )
        ready_profiles = tuple(
            character_id
            for character_id in managed_ids
            if _profile_ready(profiles.get(character_id), project_root=project_root)
        )
        required = tuple(binding.required_reference_images or binding.reference_images)
        references_valid = (not managed_ids and not required) or (
            bool(required)
            and all(_valid_file(path, project_root=project_root) for path in required)
        )
        asset = assets.get(request_id)
        asset_exists = asset is not None and _valid_file(asset.path, project_root=project_root)
        delivered = (
            tuple(asset.metadata.get("required_reference_images_delivered") or ())
            if asset is not None
            else ()
        )
        generation_action = str(
            request.metadata.get("asset_decision_kind")
            or request.metadata.get("visual_director_asset_action")
            or "generate"
        )
        provider_delivery_required = generation_action not in {
            "reuse",
            "reuse_existing",
            "import",
        }
        missing_delivery = (
            tuple(path for path in required if path not in delivered)
            if provider_delivery_required
            else ()
        )
        ready = (
            set(declared_ids).issubset(set(binding.character_ids))
            and not missing_profiles
            and len(ready_profiles) == len(managed_ids)
            and references_valid
            and asset_exists
            and not missing_delivery
        )

        if not set(declared_ids).issubset(set(binding.character_ids)):
            issues.append(_issue("incomplete_binding", f"{request_id} omits declared characters."))
        if missing_profiles or len(ready_profiles) != len(managed_ids) or not references_valid:
            issues.append(
                _issue("reference_not_ready", f"{request_id} lacks a valid canonical reference.")
            )
        if asset_generation_complete and not asset_exists:
            issues.append(
                _issue("generated_asset_missing", f"{request_id} has no readable generated asset.")
            )
        if asset_generation_complete and missing_delivery:
            issues.append(
                _issue(
                    "required_reference_not_delivered",
                    f"{request_id} was generated without every required reference.",
                )
            )

        reports.append(
            {
                "request_id": request_id,
                "scene_id": request.scene_id,
                "character_ids": binding.character_ids,
                "bound": True,
                "lock": binding.lock,
                "reference_count": len(required),
                "required_reference_count": len(required),
                "delivered_reference_count": len(delivered),
                "provider_delivery_required": provider_delivery_required,
                "missing_delivered_references": missing_delivery,
                "asset_exists": asset_exists,
                "ready": ready,
            }
        )

    inferred_ids = tuple(
        profile.character_id for profile in profiles.values() if profile.source == "inferred"
    )
    status: ContinuityProofStatus = "ready"
    if issues:
        status = "blocked"
    elif any(not item["ready"] for item in reports):
        status = "pending"
    elif inferred_ids:
        status = "advisory"
    return {
        "kind": "obify.v3.continuity_proof",
        "verification_mode": "binding_only",
        "status": status,
        "ready": status in {"ready", "advisory"},
        "required": bool(requests),
        "character_request_count": sum(
            bool(_character_ids(request.metadata)) for request in requests
        ),
        "shot_request_count": len(requests),
        "production_anchor_count": len(anchor_reports),
        "ready_production_anchor_count": sum(
            bool(item["ready"]) for item in anchor_reports
        ),
        "bound_request_count": sum(bool(item["bound"]) for item in reports),
        "character_count": len(profiles),
        "inferred_character_ids": inferred_ids,
        "high_lock_character_ids": tuple(
            profile.character_id for profile in profiles.values() if profile.lock == "high"
        ),
        "ready_reference_character_ids": tuple(
            profile.character_id
            for profile in profiles.values()
            if _profile_ready(profile, project_root=project_root)
        ),
        "issue_count": len(issues),
        "issues": tuple(issues),
        "requests": tuple(reports),
        "production_anchors": tuple(anchor_reports),
        "reference_quality_status": "not_used",
        "shot_quality_status": "not_used",
    }


def _continuity_requests(state: PipelineState) -> tuple[Any, ...]:
    if state.assets is None:
        return ()
    return tuple(
        request
        for request in state.assets.requests
        if request.kind in {"image", "video"}
        and (
            _character_ids(request.metadata)
            or (
                request.metadata.get("stage") == "visual"
                and tuple(request.metadata.get("planned_anchor_ids") or ())
            )
        )
    )


def _character_ids(metadata: dict[str, Any]) -> tuple[str, ...]:
    raw = metadata.get("character_ids") or metadata.get("visible_characters") or ()
    if isinstance(raw, str):
        raw = (raw,)
    if not isinstance(raw, (list, tuple)):
        return ()
    return tuple(dict.fromkeys(str(value).strip() for value in raw if str(value).strip()))


def _is_managed(profile: Any | None) -> bool:
    return profile is None or profile.entity_type not in {"anonymous_ensemble", "generic_extra"}


def _profile_ready(profile: Any | None, *, project_root: Path | None = None) -> bool:
    return bool(
        profile is not None
        and profile.status == "ready"
        and profile.reference_images
        and all(_valid_file(path, project_root=project_root) for path in profile.reference_images)
    )


def _valid_file(path: str, *, project_root: Path | None = None) -> bool:
    candidate = Path(path)
    if not candidate.is_absolute() and project_root is not None:
        candidate = project_root / candidate
    return candidate.is_file() and candidate.stat().st_size > 0


def _issue(code: str, message: str) -> dict[str, str]:
    return {
        "severity": "error",
        "code": code,
        "message": message,
        "fix_hint": "Regenerate or rebind the affected visual request.",
    }
