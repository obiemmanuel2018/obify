from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal


class PresentationReviewError(ValueError):
    pass


PresentationReadiness = Literal["ready", "needs_review", "risky", "not_prepared"]


@dataclass(frozen=True)
class PresentationReviewStatus:
    video_dir: Path
    plan_path: Path
    plan_exists: bool
    plan_hash: str | None
    ready: bool
    issues: tuple[str, ...]
    readiness: PresentationReadiness = "not_prepared"
    warnings: tuple[str, ...] = ()
    qa_errors: int = 0
    qa_warnings: int = 0
    contract_exists: bool = False
    review_sheet_exists: bool = False
    contact_sheet_exists: bool = False
    review_sheet_path: Path | None = None
    contact_sheet_path: Path | None = None


def presentation_plan_path(video_dir: Path) -> Path:
    return Path(video_dir) / "cache" / "presentation" / "plan.json"


def inspect_presentation_review(video_dir: Path) -> PresentationReviewStatus:
    video_dir = Path(video_dir)
    plan_path = presentation_plan_path(video_dir)
    presentation_dir = video_dir / "cache" / "presentation"
    qa_path = presentation_dir / "qa.json"
    contract_path = presentation_dir / "contract.json"
    review_sheet_path = presentation_dir / "review.html"
    contact_sheet_path = presentation_dir / "contact-sheet.html"
    issues: list[str] = []
    warnings: list[str] = []
    plan_hash = hash_presentation_plan(plan_path) if plan_path.exists() else None
    qa_errors = 0
    qa_warnings = 0

    if plan_hash is None:
        issues.append("cache/presentation/plan.json is missing")
    if qa_path.exists():
        qa_errors, qa_warnings = _qa_counts(qa_path)
        if qa_errors:
            issues.append(f"presentation QA has {qa_errors} error(s)")
        if qa_warnings:
            warnings.append(f"presentation QA has {qa_warnings} warning(s)")
    elif plan_hash is not None:
        warnings.append("cache/presentation/qa.json is missing")
    if plan_hash is not None and not contract_path.exists():
        warnings.append("cache/presentation/contract.json is missing")
    if plan_hash is not None and not review_sheet_path.exists():
        warnings.append("cache/presentation/review.html is missing")
    if plan_hash is not None and not contact_sheet_path.exists():
        warnings.append("cache/presentation/contact-sheet.html is missing")

    readiness = _readiness(
        has_blocking_issues=bool(issues),
        qa_warnings=qa_warnings,
        warnings=warnings,
    )

    return PresentationReviewStatus(
        video_dir=video_dir,
        plan_path=plan_path,
        plan_exists=plan_path.exists(),
        plan_hash=plan_hash,
        ready=not issues,
        issues=tuple(issues),
        readiness=readiness,
        warnings=tuple(warnings),
        qa_errors=qa_errors,
        qa_warnings=qa_warnings,
        contract_exists=contract_path.exists(),
        review_sheet_exists=review_sheet_path.exists(),
        contact_sheet_exists=contact_sheet_path.exists(),
        review_sheet_path=review_sheet_path,
        contact_sheet_path=contact_sheet_path,
    )


def assert_presentation_prepared(video_dir: Path) -> None:
    status = inspect_presentation_review(video_dir)
    if status.ready:
        return
    raise PresentationReviewError(
        "presentation is not prepared for hybrid rendering: "
        f"{'; '.join(status.issues)}. "
        "Run `obify presentation prepare`."
    )


def hash_presentation_plan(plan_path: Path) -> str:
    return "sha256:" + hashlib.sha256(Path(plan_path).read_bytes()).hexdigest()


def _qa_counts(path: Path) -> tuple[int, int]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return (1, 0)
    errors = data.get("errors", 0)
    warnings = data.get("warnings", 0)
    return (
        errors if isinstance(errors, int) and not isinstance(errors, bool) else 1,
        warnings if isinstance(warnings, int) and not isinstance(warnings, bool) else 0,
    )


def _readiness(
    *,
    has_blocking_issues: bool,
    qa_warnings: int,
    warnings: list[str],
) -> PresentationReadiness:
    if has_blocking_issues:
        return "not_prepared"
    if qa_warnings >= 10:
        return "risky"
    if qa_warnings > 0 or warnings:
        return "needs_review"
    return "ready"
