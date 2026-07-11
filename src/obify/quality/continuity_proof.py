from __future__ import annotations

from typing import Any, Literal

from obify.pipeline.state import PipelineState


ContinuityProofStatus = Literal["ready", "advisory", "blocked"]


def build_continuity_proof_report(state: PipelineState) -> dict[str, Any]:
    """Summarize whether recurring visual identities are protected before generation."""

    character_requests = _character_requests(state)
    continuity = state.continuity
    bindings = {binding.request_id: binding for binding in continuity.bindings} if continuity is not None else {}
    profiles = {profile.character_id: profile for profile in continuity.characters} if continuity is not None else {}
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
        ready = all(
            profile is not None and profile.reference_images and profile.status != "rejected"
            for profile in bound_profiles
        )
        reference_count = len(binding.reference_images)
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
            }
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

    status: ContinuityProofStatus = "ready"
    if any(issue["severity"] == "error" for issue in issues):
        status = "blocked"
    elif issues:
        status = "advisory"
    return {
        "kind": "obify.v2.continuity_proof",
        "status": status,
        "ready": status != "blocked",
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
