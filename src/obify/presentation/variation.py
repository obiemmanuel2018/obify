from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass
from typing import Any

from obify.presentation.history import PresentationHistory, PresentationHistoryEntry
from obify.presentation.models import PresentationPlan


@dataclass(frozen=True)
class PresentationVariationIssue:
    level: str
    check: str
    message: str
    episode_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {key: value for key, value in asdict(self).items() if value is not None}


@dataclass(frozen=True)
class PresentationVariationReport:
    episode_id: str
    recent_episode_count: int
    dominant_pattern: str | None
    dominant_pattern_ratio: float
    closest_episode_id: str | None
    closest_episode_similarity: float
    style_pack_recent_uses: int
    issues: tuple[PresentationVariationIssue, ...]

    @property
    def warnings(self) -> list[PresentationVariationIssue]:
        return [issue for issue in self.issues if issue.level == "warning"]

    @property
    def ok(self) -> bool:
        return not any(issue.level == "error" for issue in self.issues)

    def summary(self) -> str:
        if not self.issues:
            return "OK: presentation variation is healthy"
        return f"OK: presentation variation has {len(self.warnings)} warning(s)"

    def to_dict(self) -> dict[str, Any]:
        return {
            "episode_id": self.episode_id,
            "ok": self.ok,
            "summary": self.summary(),
            "recent_episode_count": self.recent_episode_count,
            "dominant_pattern": self.dominant_pattern,
            "dominant_pattern_ratio": self.dominant_pattern_ratio,
            "closest_episode_id": self.closest_episode_id,
            "closest_episode_similarity": self.closest_episode_similarity,
            "style_pack_recent_uses": self.style_pack_recent_uses,
            "issues": [issue.to_dict() for issue in self.issues],
        }


def evaluate_presentation_variation(
    plan: PresentationPlan,
    history: PresentationHistory,
    *,
    episode_id: str,
    recent_episodes: int = 5,
) -> PresentationVariationReport:
    recent = history.entries[-recent_episodes:]
    patterns = [scene.pattern for scene in plan.scenes]
    dominant_pattern, dominant_ratio = _dominant_pattern(patterns)
    closest = _closest_episode(patterns, recent)
    style_uses = sum(1 for entry in recent if entry.style_pack == plan.style_pack)
    issues: list[PresentationVariationIssue] = []

    if dominant_pattern is not None and dominant_ratio >= 0.75 and len(patterns) >= 4:
        issues.append(
            PresentationVariationIssue(
                level="warning",
                check="dominant_pattern",
                message=(
                    f"pattern {dominant_pattern} covers {dominant_ratio:.0%} of scenes"
                ),
            )
        )
    if closest is not None and closest[1] >= 0.8 and len(patterns) >= 3:
        issues.append(
            PresentationVariationIssue(
                level="warning",
                check="episode_similarity",
                message=(
                    f"presentation is {closest[1]:.0%} similar to recent episode "
                    f"{closest[0].episode_id}"
                ),
                episode_id=closest[0].episode_id,
            )
        )
    if style_uses >= recent_episodes and recent:
        issues.append(
            PresentationVariationIssue(
                level="warning",
                check="style_pack_repeat",
                message=f"style pack {plan.style_pack} was used in the last {style_uses} episode(s)",
            )
        )

    return PresentationVariationReport(
        episode_id=episode_id,
        recent_episode_count=len(recent),
        dominant_pattern=dominant_pattern,
        dominant_pattern_ratio=dominant_ratio,
        closest_episode_id=closest[0].episode_id if closest is not None else None,
        closest_episode_similarity=closest[1] if closest is not None else 0.0,
        style_pack_recent_uses=style_uses,
        issues=tuple(issues),
    )


def _dominant_pattern(patterns: list[str]) -> tuple[str | None, float]:
    if not patterns:
        return None, 0.0
    pattern, count = Counter(patterns).most_common(1)[0]
    return pattern, round(count / len(patterns), 4)


def _closest_episode(
    patterns: list[str],
    entries: tuple[PresentationHistoryEntry, ...],
) -> tuple[PresentationHistoryEntry, float] | None:
    if not patterns or not entries:
        return None
    scored = [
        (entry, _sequence_similarity(patterns, list(entry.patterns)))
        for entry in entries
        if entry.patterns
    ]
    if not scored:
        return None
    scored.sort(key=lambda item: item[1], reverse=True)
    return scored[0]


def _sequence_similarity(left: list[str], right: list[str]) -> float:
    width = max(len(left), len(right))
    if width == 0:
        return 0.0
    matches = sum(1 for a, b in zip(left, right) if a == b)
    return round(matches / width, 4)
