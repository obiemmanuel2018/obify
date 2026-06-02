from __future__ import annotations

from pathlib import Path
from typing import Any

from obify.media.models import MediaApproval, MediaResolutionReport, ResolvedMediaCandidate


APPROVED_RIGHTS = {"licensed", "owned", "permission_granted", "public_domain"}
DECISIONS = {"publishable", "reference_only", "generate_alternative", "blocked"}


class MediaResolutionError(ValueError):
    def __init__(self, report: MediaResolutionReport):
        self.report = report
        super().__init__("; ".join(report.errors))


def resolve_media(request) -> MediaResolutionReport:
    dossier = request.research_dossier
    if not isinstance(dossier, dict):
        return MediaResolutionReport()
    approvals = request.media_approvals or {}
    raw_candidates = dossier.get("media_candidates")
    if not isinstance(raw_candidates, list):
        return MediaResolutionReport()
    candidates: list[ResolvedMediaCandidate] = []
    warnings: list[str] = []
    errors: list[str] = []
    for raw in raw_candidates:
        if not isinstance(raw, dict):
            errors.append("media candidate must be an object")
            continue
        candidate_id = _text(raw.get("id"))
        if not candidate_id:
            errors.append("media candidate is missing id")
            continue
        approval = _approval(candidate_id, approvals.get(candidate_id))
        decision = approval.decision if approval else "review_required"
        rights_status = approval.rights_status if approval else _text(raw.get("rights_status")) or "unknown"
        local_path = approval.local_path if approval else None
        available = approval.available if approval else None
        production_ready = False
        if decision == "publishable":
            if rights_status not in APPROVED_RIGHTS:
                errors.append(
                    f"media candidate {candidate_id!r} cannot be publishable with rights_status {rights_status!r}"
                )
            elif not local_path:
                errors.append(
                    f"media candidate {candidate_id!r} cannot be publishable without an acquired local_path"
                )
            elif available is False or not _local_file_exists(request.path, local_path):
                errors.append(
                    f"media candidate {candidate_id!r} local_path is not an available file: {local_path!r}"
                )
            else:
                production_ready = True
                available = True
        elif decision == "review_required":
            warnings.append(f"media candidate {candidate_id!r} requires an explicit usage decision")
        candidates.append(
            ResolvedMediaCandidate(
                id=candidate_id,
                kind=_text(raw.get("kind")) or "image",
                url=_text(raw.get("url")) or "",
                source_id=_text(raw.get("source_id")),
                caption=_text(raw.get("caption")),
                decision=decision,
                rights_status=rights_status,
                local_path=local_path,
                available=available,
                production_ready=production_ready,
                reviewed_by=approval.reviewed_by if approval else None,
                reviewed_at=approval.reviewed_at if approval else None,
                attribution=approval.attribution if approval else None,
                notes=approval.notes if approval else None,
                metadata=raw.get("metadata") if isinstance(raw.get("metadata"), dict) else {},
            )
        )
    report = MediaResolutionReport(
        candidates=tuple(candidates),
        warnings=tuple(warnings),
        errors=tuple(errors),
    )
    if not report.ok:
        raise MediaResolutionError(report)
    return report


def media_context_for_role(role: str, artifacts) -> dict[str, Any] | None:
    if role != "visual_director":
        return None
    report = next(
        (artifact.data for artifact in reversed(artifacts) if artifact.stage == "media_resolution"),
        None,
    )
    if not isinstance(report, dict):
        return None
    return {
        "production_assets": report.get("production_assets", []),
        "candidate_decisions": [
            {
                "id": item.get("id"),
                "kind": item.get("kind"),
                "source_id": item.get("source_id"),
                "caption": item.get("caption"),
                "decision": item.get("decision"),
                "rights_status": item.get("rights_status"),
            }
            for item in report.get("candidates", [])
            if isinstance(item, dict)
        ],
        "fallback_order": [
            "approved real media",
            "renderer-controlled explanatory graphics",
            "approved source screenshot or document excerpt",
            "clearly labeled illustrative generated visual",
        ],
    }


def validate_visual_media_usage(request, visual_data: dict[str, Any], artifacts) -> None:
    if request.content_mode != "news":
        return
    context = media_context_for_role("visual_director", artifacts) or {}
    approved = {
        item.get("id"): item
        for item in context.get("production_assets", [])
        if isinstance(item, dict) and item.get("id")
    }
    for visual in visual_data.get("visuals", []):
        if not isinstance(visual, dict):
            continue
        for clip in visual.get("clips", []):
            if not isinstance(clip, dict):
                continue
            source_path = _text(clip.get("source_path"))
            candidate_id = _text(clip.get("media_candidate_id"))
            if source_path:
                approved_asset = approved.get(candidate_id)
                if approved_asset is None or approved_asset.get("local_path") != source_path:
                    raise ValueError(
                        f"visual clip source_path {source_path!r} is not an approved production asset"
                    )
                if clip.get("media_usage") != "publishable":
                    raise ValueError(
                        f"approved visual clip {candidate_id!r} must use media_usage 'publishable'"
                    )
            elif candidate_id:
                raise ValueError(
                    f"visual clip references media candidate {candidate_id!r} without an approved source_path"
                )
            elif clip.get("media_usage") != "illustrative_generation":
                raise ValueError(
                    "generated news visual clips must use media_usage 'illustrative_generation'"
                )


def _approval(candidate_id: str, value: Any) -> MediaApproval | None:
    if not isinstance(value, dict):
        return None
    decision = _text(value.get("decision"))
    if decision not in DECISIONS:
        raise MediaResolutionError(
            MediaResolutionReport(errors=(f"media candidate {candidate_id!r} has invalid decision {decision!r}",))
        )
    return MediaApproval(
        candidate_id=candidate_id,
        decision=decision,
        rights_status=_text(value.get("rights_status")) or "unknown",
        local_path=_text(value.get("local_path")),
        available=value.get("available") if isinstance(value.get("available"), bool) else None,
        reviewed_by=_text(value.get("reviewed_by")),
        reviewed_at=_text(value.get("reviewed_at")),
        attribution=_text(value.get("attribution")),
        notes=_text(value.get("notes")),
    )


def _local_file_exists(content_path: Path, local_path: str) -> bool:
    path = Path(local_path)
    if not path.is_absolute():
        path = Path(content_path).parent / path
    return path.is_file()


def _text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None
