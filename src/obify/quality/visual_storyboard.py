"""Policy and deterministic checks for scene-first documentary storyboards."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from obify.domain import SceneVisualPlan, ShotCard


DEFAULT_STORYBOARD_REPAIR_ATTEMPTS = 3
MAX_STORYBOARD_REPAIR_ATTEMPTS = 10
DOCUMENTARY_ROLES = frozenset(
    {
        "human_action",
        "proof_object",
        "environment",
        "explanatory_graphic",
        "archival_record",
        "consequence",
        "bridge",
    }
)
@dataclass(frozen=True)
class VisualStoryboardPolicy:
    enabled: bool = True
    repair_attempts: int = DEFAULT_STORYBOARD_REPAIR_ATTEMPTS
    block_on_unresolved: bool = False
    permitted_roles: tuple[str, ...] = tuple(DOCUMENTARY_ROLES)
    max_consecutive_role: int = 2
    minimum_distinct_roles: int = 3


def visual_storyboard_policy(settings: dict[str, Any]) -> VisualStoryboardPolicy:
    quality = settings.get("quality") if isinstance(settings.get("quality"), dict) else {}
    raw = quality.get("visual_storyboard") if isinstance(quality.get("visual_storyboard"), dict) else {}
    roles = raw.get("permitted_roles")
    permitted = tuple(str(role) for role in roles if str(role) in DOCUMENTARY_ROLES) if isinstance(roles, (list, tuple)) else tuple(DOCUMENTARY_ROLES)
    attempts = raw.get("repair_attempts", DEFAULT_STORYBOARD_REPAIR_ATTEMPTS)
    attempts = attempts if isinstance(attempts, int) and not isinstance(attempts, bool) else DEFAULT_STORYBOARD_REPAIR_ATTEMPTS
    run = max(0, min(MAX_STORYBOARD_REPAIR_ATTEMPTS, attempts))
    consecutive = raw.get("max_consecutive_role", 2)
    consecutive = consecutive if isinstance(consecutive, int) and consecutive > 0 else 2
    return VisualStoryboardPolicy(
        enabled=raw.get("enabled", True) is not False,
        repair_attempts=run,
        block_on_unresolved=raw.get("block_on_unresolved") is True,
        permitted_roles=permitted or tuple(DOCUMENTARY_ROLES),
        max_consecutive_role=consecutive,
    )

def scene_storyboard_findings(
    scene: SceneVisualPlan, cards: tuple[ShotCard, ...], policy: VisualStoryboardPolicy
) -> tuple[dict[str, str], ...]:
    """Return repairable scene-flow findings; structural validity remains pipeline-owned."""
    findings: list[dict[str, str]] = []
    roles = tuple(card.visual_role for card in cards)
    minimum = policy.minimum_distinct_roles if len(cards) >= 5 else 2
    if len(cards) >= 3 and len(set(roles)) < minimum:
        findings.append({"code": "insufficient_visual_roles", "message": "Scene needs more distinct visual roles."})
    for index in range(policy.max_consecutive_role, len(roles)):
        run = roles[index - policy.max_consecutive_role : index + 1]
        if len(set(run)) == 1 and run[0] != "bridge":
            findings.append({"code": "repeated_visual_role", "message": f"Too many consecutive {run[0]} shots."})
            break
    motifs = [motif for card in cards for motif in card.continuity_anchor_ids if motif.startswith("motif:")]
    if len(cards) >= 5 and motifs and max(motifs.count(motif) for motif in set(motifs)) > len(cards) // 2:
        findings.append({"code": "motif_overuse", "message": "One recurring motif dominates this scene."})
    if not scene.opening_state or not scene.evidence_turn or not scene.ending_state:
        findings.append({"code": "incomplete_scene_arc", "message": "Scene needs opening, evidence turn, and ending states."})
    return tuple(findings)
