from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class PresentationApprovalError(ValueError):
    pass


@dataclass(frozen=True)
class PresentationReviewStatus:
    video_dir: Path
    plan_path: Path
    approval_path: Path
    plan_exists: bool
    approval_exists: bool
    plan_hash: str | None
    approved_plan_hash: str | None
    approved_at: str | None
    reviewer: str | None
    approved: bool
    issues: tuple[str, ...]


def presentation_plan_path(video_dir: Path) -> Path:
    return Path(video_dir) / "cache" / "presentation" / "plan.json"


def presentation_approval_path(video_dir: Path) -> Path:
    return Path(video_dir) / "cache" / "presentation" / "approved.json"


def inspect_presentation_review(video_dir: Path) -> PresentationReviewStatus:
    video_dir = Path(video_dir)
    plan_path = presentation_plan_path(video_dir)
    approval_path = presentation_approval_path(video_dir)
    issues: list[str] = []
    plan_hash = hash_presentation_plan(plan_path) if plan_path.exists() else None
    approval = _read_json(approval_path) if approval_path.exists() else {}
    approved_plan_hash = _optional_text(approval.get("plan_hash"))
    approved_at = _optional_text(approval.get("approved_at"))
    reviewer = _optional_text(approval.get("reviewer"))

    if plan_hash is None:
        issues.append("cache/presentation/plan.json is missing")
    if not approval_path.exists():
        issues.append("cache/presentation/approved.json is missing")
    elif approved_plan_hash != plan_hash:
        issues.append("presentation approval is stale")

    return PresentationReviewStatus(
        video_dir=video_dir,
        plan_path=plan_path,
        approval_path=approval_path,
        plan_exists=plan_path.exists(),
        approval_exists=approval_path.exists(),
        plan_hash=plan_hash,
        approved_plan_hash=approved_plan_hash,
        approved_at=approved_at,
        reviewer=reviewer,
        approved=not issues,
        issues=tuple(issues),
    )


def approve_presentation_plan(
    video_dir: Path,
    *,
    reviewer: str | None = None,
) -> PresentationReviewStatus:
    video_dir = Path(video_dir)
    plan_path = presentation_plan_path(video_dir)
    if not plan_path.exists():
        raise PresentationApprovalError(
            "presentation plan is missing; run `obify presentation prepare` first"
        )
    payload: dict[str, Any] = {
        "version": 1,
        "plan_hash": hash_presentation_plan(plan_path),
        "approved_at": datetime.now(timezone.utc).isoformat(),
    }
    if reviewer is not None and reviewer.strip():
        payload["reviewer"] = reviewer.strip()
    _write_json(presentation_approval_path(video_dir), payload)
    return inspect_presentation_review(video_dir)


def assert_presentation_approved(video_dir: Path) -> None:
    status = inspect_presentation_review(video_dir)
    if status.approved:
        return
    raise PresentationApprovalError(
        "presentation is not approved for hybrid rendering: "
        f"{'; '.join(status.issues)}. "
        "Run `obify presentation preview`, review the still, then run "
        "`obify presentation approve`."
    )


def hash_presentation_plan(plan_path: Path) -> str:
    return "sha256:" + hashlib.sha256(Path(plan_path).read_bytes()).hexdigest()


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PresentationApprovalError(f"invalid presentation approval: {path}") from exc
    if not isinstance(payload, dict):
        raise PresentationApprovalError(f"invalid presentation approval: {path}")
    return payload


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _optional_text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None
