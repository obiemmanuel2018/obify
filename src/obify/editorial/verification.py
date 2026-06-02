from __future__ import annotations

import re
from typing import Any

from obify.editorial.models import (
    EditorialVerificationIssue,
    EditorialVerificationReport,
)
from obify.editorial.profiles import resolve_request_profiles


class EditorialVerificationError(ValueError):
    def __init__(self, report: EditorialVerificationReport):
        self.report = report
        super().__init__("; ".join(item.message for item in report.errors))


def verify_scene_writer_artifact(request, scene_writer_data: dict[str, Any]) -> EditorialVerificationReport:
    content_profile, _ = resolve_request_profiles(request)
    scenes = _mapping_list(scene_writer_data.get("scenes"))
    if content_profile.verification_policy != "cited_claims":
        return EditorialVerificationReport(
            version=1,
            policy=content_profile.verification_policy,
            ok=True,
            checked_scene_ids=tuple(_scene_id(item, index) for index, item in enumerate(scenes, start=1)),
            metadata={"content_mode": request.content_mode, "strict": False},
        )

    issues: list[EditorialVerificationIssue] = []
    dossier = request.research_dossier
    if not isinstance(dossier, dict):
        issues.append(_issue("missing_dossier", "news verification requires a research dossier"))
        return _validated(_report(request, content_profile.verification_policy, scenes, (), issues))

    sources = _indexed_items(dossier.get("sources"), "source", issues)
    claims = _indexed_items(dossier.get("claims"), "claim", issues)
    quotes = _indexed_items(dossier.get("quotes"), "quote", issues)
    if not request.reporting_cutoff:
        issues.append(_issue("missing_reporting_cutoff", "news verification requires reporting_cutoff"))

    checked_claim_ids: list[str] = []
    for index, scene in enumerate(scenes, start=1):
        scene_id = _scene_id(scene, index)
        voiceover = _text(scene.get("voiceover"))
        claim_ids = _string_list(scene.get("claim_ids"))
        source_ids = _string_list(scene.get("source_ids"))
        quote_ids = _string_list(scene.get("quote_ids"))

        if voiceover and not claim_ids:
            issues.append(
                _issue(
                    "missing_scene_claims",
                    f"{scene_id} has reported narration but no claim_ids",
                    scene_id=scene_id,
                )
            )
        if voiceover and not source_ids:
            issues.append(
                _issue(
                    "missing_scene_sources",
                    f"{scene_id} has reported narration but no source_ids",
                    scene_id=scene_id,
                )
            )
        _check_references(source_ids, sources, "source", scene_id, issues)
        _check_references(quote_ids, quotes, "quote", scene_id, issues)

        for claim_id in claim_ids:
            checked_claim_ids.append(claim_id)
            claim = claims.get(claim_id)
            if claim is None:
                issues.append(
                    _issue(
                        "unknown_claim",
                        f"{scene_id} references unknown claim_id {claim_id!r}",
                        scene_id=scene_id,
                        claim_id=claim_id,
                    )
                )
                continue
            claim_source_ids = _string_list(claim.get("source_ids"))
            if not claim_source_ids:
                issues.append(
                    _issue(
                        "claim_without_sources",
                        f"claim {claim_id!r} has no source_ids",
                        scene_id=scene_id,
                        claim_id=claim_id,
                    )
                )
            _check_references(claim_source_ids, sources, "source", scene_id, issues, claim_id=claim_id)
            if source_ids and not set(claim_source_ids).issubset(set(source_ids)):
                issues.append(
                    _issue(
                        "scene_missing_claim_sources",
                        f"{scene_id} source_ids do not cover claim {claim_id!r}",
                        scene_id=scene_id,
                        claim_id=claim_id,
                    )
                )
            status = _text(claim.get("status")) or "unverified"
            if status in {"disputed", "unverified"} and not _uses_qualified_language(voiceover):
                issues.append(
                    _issue(
                        "unqualified_uncertain_claim",
                        f"{scene_id} presents {status} claim {claim_id!r} without qualified language",
                        scene_id=scene_id,
                        claim_id=claim_id,
                    )
                )
            if _is_volatile(claim) and not (_text(claim.get("as_of")) or request.reporting_cutoff):
                issues.append(
                    _issue(
                        "volatile_claim_without_as_of",
                        f"claim {claim_id!r} requires as_of timing context",
                        scene_id=scene_id,
                        claim_id=claim_id,
                    )
                )

        if _contains_quote_marks(voiceover) and not quote_ids:
            issues.append(
                _issue(
                    "quoted_narration_without_quote_ids",
                    f"{scene_id} contains quoted narration but no quote_ids",
                    scene_id=scene_id,
                )
            )
        for quote_id in quote_ids:
            quote = quotes.get(quote_id)
            if quote is None:
                continue
            quote_source_id = _text(quote.get("source_id"))
            if not quote_source_id:
                issues.append(
                    _issue(
                        "quote_without_source",
                        f"quote {quote_id!r} has no source_id",
                        scene_id=scene_id,
                    )
                )
            elif quote_source_id not in sources:
                issues.append(
                    _issue(
                        "unknown_source",
                        f"quote {quote_id!r} references unknown source_id {quote_source_id!r}",
                        scene_id=scene_id,
                    )
                )
            if not _text(quote.get("speaker")):
                issues.append(
                    _issue(
                        "quote_without_attribution",
                        f"quote {quote_id!r} has no speaker attribution",
                        scene_id=scene_id,
                    )
                )

    report = _report(request, content_profile.verification_policy, scenes, checked_claim_ids, issues)
    return _validated(report)


def _validated(report: EditorialVerificationReport) -> EditorialVerificationReport:
    if not report.ok:
        raise EditorialVerificationError(report)
    return report


def _report(request, policy: str, scenes, claim_ids, issues) -> EditorialVerificationReport:
    errors = tuple(item for item in issues if item.level == "error")
    return EditorialVerificationReport(
        version=1,
        policy=policy,
        ok=not errors,
        issues=tuple(issues),
        checked_scene_ids=tuple(_scene_id(item, index) for index, item in enumerate(scenes, start=1)),
        checked_claim_ids=tuple(dict.fromkeys(claim_ids)),
        metadata={"content_mode": request.content_mode, "strict": policy == "cited_claims"},
    )


def _indexed_items(value: object, label: str, issues: list[EditorialVerificationIssue]) -> dict[str, dict[str, Any]]:
    rows = _mapping_list(value)
    indexed: dict[str, dict[str, Any]] = {}
    for index, item in enumerate(rows, start=1):
        item_id = _text(item.get("id"))
        if not item_id:
            issues.append(_issue(f"{label}_missing_id", f"{label} item {index} has no id"))
            continue
        if item_id in indexed:
            issues.append(_issue(f"duplicate_{label}", f"duplicate {label} id {item_id!r}"))
            continue
        indexed[item_id] = item
    return indexed


def _check_references(values, valid, label, scene_id, issues, *, claim_id=None) -> None:
    for value in values:
        if value not in valid:
            issues.append(
                _issue(
                    f"unknown_{label}",
                    f"{scene_id} references unknown {label}_id {value!r}",
                    scene_id=scene_id,
                    claim_id=claim_id,
                )
            )


def _issue(code: str, message: str, *, scene_id: str | None = None, claim_id: str | None = None):
    return EditorialVerificationIssue(code=code, message=message, scene_id=scene_id, claim_id=claim_id)


def _mapping_list(value: object) -> list[dict[str, Any]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _scene_id(scene: dict[str, Any], index: int) -> str:
    return _text(scene.get("id")) or f"scene_{index:02d}"


def _string_list(value: object) -> list[str]:
    return [item.strip() for item in value if isinstance(item, str) and item.strip()] if isinstance(value, list) else []


def _text(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _uses_qualified_language(value: str | None) -> bool:
    lowered = (value or "").lower()
    return any(
        phrase in lowered
        for phrase in (
            "according to",
            "alleged",
            "reportedly",
            "report suggests",
            "reports suggest",
            "has not been confirmed",
            "unconfirmed",
            "disputed",
            "may ",
            "might ",
            "could ",
        )
    )


def _is_volatile(claim: dict[str, Any]) -> bool:
    metadata = claim.get("metadata")
    return isinstance(metadata, dict) and metadata.get("volatile") is True


def _contains_quote_marks(value: str | None) -> bool:
    return bool(value and re.search(r"[\"“”]", value))
