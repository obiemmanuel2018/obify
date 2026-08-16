from __future__ import annotations

from typing import Any, Literal

from obify.pipeline.state import PipelineState


ContinuityProofStatus = Literal["ready", "pending", "advisory", "blocked"]


def build_continuity_proof_report(state: PipelineState) -> dict[str, Any]:
    """Summarize whether recurring visual identities are protected before generation."""

    character_requests = _character_requests(state)
    continuity = state.continuity
    bindings = {binding.request_id: binding for binding in continuity.bindings} if continuity is not None else {}
    profiles = {profile.character_id: profile for profile in continuity.characters} if continuity is not None else {}
    assets = {
        asset.asset_id: asset
        for asset in state.assets.assets
    } if state.assets is not None else {}
    reference_quality = state.character_reference_quality
    shot_quality = state.continuity_quality
    sequence_plan = state.sequence_plan
    sequence_quality = state.sequence_quality
    shot_decisions = {
        decision.subject_id: decision
        for decision in shot_quality.decisions
        if decision.subject_kind == "shot"
    } if shot_quality is not None else {}
    issues: list[dict[str, Any]] = []
    request_reports: list[dict[str, Any]] = []

    if character_requests and continuity is None:
        issues.append(
            _issue(
                "error",
                "continuity_missing",
                "Character visual requests exist, but no continuity plan was produced.",
                "Run continuity before asset generation.",
            )
        )

    for request in character_requests:
        request_id = str(getattr(request, "request_id", ""))
        character_ids = _character_ids(getattr(request, "metadata", {}))
        binding = bindings.get(request_id)
        if binding is None:
            issues.append(
                _issue(
                    "error",
                    "missing_binding",
                    f"{request_id} has character_ids but no continuity binding.",
                    "Run continuity before asset generation.",
                    request_id=request_id,
                    character_ids=character_ids,
                )
            )
            request_reports.append(
                {
                    "request_id": request_id,
                    "character_ids": character_ids,
                    "bound": False,
                    "lock": None,
                    "reference_count": 0,
                    "ready": False,
                }
            )
            continue
        bound_profiles = tuple(profiles.get(character_id) for character_id in binding.character_ids)
        managed_profiles = tuple(
            profile
            for profile in bound_profiles
            if profile is not None
            and profile.entity_type not in {"anonymous_ensemble", "generic_extra"}
            and profile.reference_images
        )
        reference_ready = all(profile.status == "ready" for profile in managed_profiles)
        reference_count = len(binding.reference_images)
        asset = assets.get(request_id)
        delivered = tuple(
            asset.metadata.get("required_reference_images_delivered") or ()
        ) if asset is not None else ()
        required = tuple(binding.required_reference_images or binding.reference_images)
        missing_delivery = tuple(path for path in required if path not in delivered)
        shot_decision = shot_decisions.get(request_id)
        shot_ready = shot_decision is not None and shot_decision.status == "approved"
        ready = reference_ready and not missing_delivery and shot_ready
        request_reports.append(
            {
                "request_id": request_id,
                "scene_id": getattr(request, "scene_id", None),
                "clip_id": getattr(request, "metadata", {}).get("clip_id"),
                "character_ids": binding.character_ids,
                "bound": True,
                "lock": binding.lock,
                "reference_count": reference_count,
                "reference_set_ids": binding.reference_set_ids,
                "ready": ready,
                "reference_ready": reference_ready,
                "shot_ready": shot_ready,
                "required_reference_count": len(required),
                "delivered_reference_count": len(delivered),
                "missing_delivered_references": missing_delivery,
            }
        )
        if asset is not None and missing_delivery:
            issues.append(
                _issue(
                    "error",
                    "required_reference_not_delivered",
                    f"{request_id} did not receive every required character reference.",
                    "Reframe the shot or use a provider with enough reference capacity.",
                    request_id=request_id,
                    character_ids=binding.character_ids,
                )
            )
        if binding.lock == "high" and (reference_count == 0 or not ready):
            issues.append(
                _issue(
                    "error",
                    "high_lock_without_ready_reference",
                    f"{request_id} uses high-lock character(s) without ready references.",
                    "Generate reference images before generating this visual.",
                    request_id=request_id,
                    character_ids=binding.character_ids,
                )
            )
        elif binding.lock == "soft" and reference_count == 0:
            issues.append(
                _issue(
                    "warning",
                    "soft_lock_without_reference",
                    f"{request_id} uses soft-lock character(s) without reference images.",
                    "Generate reference images when visual continuity matters.",
                    request_id=request_id,
                    character_ids=binding.character_ids,
                )
            )

    inferred_ids = tuple(
        profile.character_id for profile in profiles.values() if profile.source == "inferred"
    )
    if inferred_ids:
        issues.append(
            _issue(
                "warning",
                "inferred_characters",
                f"Character profile(s) were inferred from the production plan: {', '.join(inferred_ids)}.",
                "Add explicit character definitions for stronger continuity.",
                character_ids=inferred_ids,
            )
        )

    if character_requests and reference_quality is None:
        issues.append(
            _issue(
                "warning",
                "reference_quality_pending",
                "Character reference visual verification has not completed.",
                "Run character_reference_quality before continuity binding.",
            )
        )
    if character_requests and shot_quality is None:
        issues.append(
            _issue(
                "warning",
                "shot_continuity_quality_pending",
                "Generated shot continuity verification has not completed.",
                "Run continuity_quality after asset generation.",
            )
        )
    if reference_quality is not None and reference_quality.status == "blocked":
        issues.append(
            _issue(
                "error",
                "reference_quality_blocked",
                "One or more canonical character references failed visual verification.",
                "Repair or replace the failed references.",
            )
        )
    if shot_quality is not None and shot_quality.status == "blocked":
        issues.append(
            _issue(
                "error",
                "shot_continuity_quality_blocked",
                "One or more generated shots failed character continuity verification.",
                "Repair or replace the failed shots.",
            )
        )
    if sequence_plan is not None and sequence_plan.sequences and sequence_quality is None:
        issues.append(
            _issue(
                "warning",
                "sequence_quality_pending",
                "Linked visual sequences have not completed transition verification.",
                "Run sequence_quality after asset generation.",
            )
        )
    if sequence_quality is not None and sequence_quality.status == "degraded":
        issues.append(
            _issue(
                "warning",
                "sequence_quality_degraded",
                "One or more sequential transitions exhausted automatic recovery.",
                "Review the recorded boundary frames, repair attempts, and bridge fallbacks.",
            )
        )

    status: ContinuityProofStatus = "ready"
    if any(issue["severity"] == "error" for issue in issues):
        status = "blocked"
    elif character_requests and (
        reference_quality is None
        or shot_quality is None
        or reference_quality.status != "ready"
        or shot_quality.status != "ready"
    ):
        status = "pending"
    elif issues:
        status = "advisory"
    return {
        "kind": "obify.v3.continuity_proof",
        "status": status,
        "ready": status == "ready",
        "required": bool(character_requests),
        "character_request_count": len(character_requests),
        "bound_request_count": sum(1 for item in request_reports if item["bound"]),
        "character_count": len(profiles),
        "inferred_character_ids": inferred_ids,
        "high_lock_character_ids": tuple(
            profile.character_id for profile in profiles.values() if profile.lock == "high"
        ),
        "ready_reference_character_ids": tuple(
            profile.character_id
            for profile in profiles.values()
            if profile.reference_images and profile.status != "rejected"
        ),
        "issue_count": len(issues),
        "issues": tuple(issues),
        "requests": tuple(request_reports),
        "reference_quality_status": (
            reference_quality.status if reference_quality is not None else "pending"
        ),
        "shot_quality_status": shot_quality.status if shot_quality is not None else "pending",
        "sequence_continuity": {
            "enabled": (
                bool(sequence_plan.metadata.get("enabled", True))
                if sequence_plan is not None
                else True
            ),
            "status": (
                sequence_quality.status if sequence_quality is not None else "pending"
            ),
            "sequence_count": len(sequence_plan.sequences) if sequence_plan is not None else 0,
            "independent_clip_ids": (
                sequence_plan.independent_clip_ids if sequence_plan is not None else ()
            ),
            "sequences": tuple(
                {
                    "sequence_id": sequence.sequence_id,
                    "sequence_type": sequence.sequence_type,
                    "execution_strategy": sequence.execution_strategy,
                    "confidence": sequence.confidence,
                    "clip_ids": tuple(shot.clip_id for shot in sequence.shots),
                    "shot_fingerprints": tuple(shot.fingerprint for shot in sequence.shots),
                    "anchors": sequence.anchors,
                }
                for sequence in (sequence_plan.sequences if sequence_plan is not None else ())
            ),
            "quality_status": (
                sequence_quality.status if sequence_quality is not None else "pending"
            ),
            "handoffs": (
                sequence_quality.handoffs if sequence_quality is not None else ()
            ),
            "decisions": (
                sequence_quality.decisions if sequence_quality is not None else ()
            ),
            "selected_asset_paths": (
                sequence_quality.selected_asset_paths if sequence_quality is not None else {}
            ),
            "metadata": (
                sequence_quality.metadata if sequence_quality is not None else {}
            ),
        },
    }


def _character_requests(state: PipelineState) -> tuple[Any, ...]:
    if state.assets is None:
        return ()
    return tuple(
        request
        for request in state.assets.requests
        if getattr(request, "kind", None) in {"image", "video"} and _character_ids(getattr(request, "metadata", {}))
    )


def _character_ids(metadata: dict[str, Any]) -> tuple[str, ...]:
    raw = metadata.get("character_ids") or metadata.get("visible_characters") or ()
    if isinstance(raw, str):
        raw = (raw,)
    if not isinstance(raw, (list, tuple)):
        return ()
    return tuple(dict.fromkeys(str(value).strip() for value in raw if str(value).strip()))


def _issue(
    severity: Literal["warning", "error"],
    code: str,
    message: str,
    fix_hint: str,
    *,
    request_id: str | None = None,
    character_ids: tuple[str, ...] = (),
) -> dict[str, Any]:
    return {
        "severity": severity,
        "code": code,
        "message": message,
        "fix_hint": fix_hint,
        **({"request_id": request_id} if request_id else {}),
        **({"character_ids": character_ids} if character_ids else {}),
    }
