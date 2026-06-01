from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path


class PresentationReviewError(ValueError):
    pass


@dataclass(frozen=True)
class PresentationReviewStatus:
    video_dir: Path
    plan_path: Path
    plan_exists: bool
    plan_hash: str | None
    ready: bool
    issues: tuple[str, ...]


def presentation_plan_path(video_dir: Path) -> Path:
    return Path(video_dir) / "cache" / "presentation" / "plan.json"


def inspect_presentation_review(video_dir: Path) -> PresentationReviewStatus:
    video_dir = Path(video_dir)
    plan_path = presentation_plan_path(video_dir)
    issues: list[str] = []
    plan_hash = hash_presentation_plan(plan_path) if plan_path.exists() else None

    if plan_hash is None:
        issues.append("cache/presentation/plan.json is missing")

    return PresentationReviewStatus(
        video_dir=video_dir,
        plan_path=plan_path,
        plan_exists=plan_path.exists(),
        plan_hash=plan_hash,
        ready=not issues,
        issues=tuple(issues),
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
