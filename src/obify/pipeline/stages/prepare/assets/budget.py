from __future__ import annotations

from dataclasses import replace
from typing import Any
from obify.domain import AssetDecision, AssetRequest

def _apply_cost_budget(settings: dict[str, Any], decisions: list[AssetDecision]) -> list[AssetDecision]:
    budget = _asset_budget(settings)
    if not budget["enabled"] or not budget["enforce"]:
        return decisions
    max_paid_cost = budget["max_paid_cost"]
    max_paid_generations = budget["max_paid_generations"]
    spent = 0.0
    paid_generations = 0
    guarded: list[AssetDecision] = []
    for decision in decisions:
        is_paid_generate = decision.kind == "generate" and (decision.estimated_cost or 0.0) > 0
        if not is_paid_generate:
            guarded.append(decision)
            continue
        next_spent = round(spent + float(decision.estimated_cost or 0.0), 4)
        next_count = paid_generations + 1
        over_cost = max_paid_cost is not None and next_spent > max_paid_cost
        over_count = max_paid_generations is not None and next_count > max_paid_generations
        if over_cost or over_count:
            reasons = []
            if over_cost:
                reasons.append(f"paid asset budget would exceed {max_paid_cost:.4f}")
            if over_count:
                reasons.append(f"paid generation count would exceed {max_paid_generations}")
            guarded.append(
                replace(
                    decision,
                    kind="blocked",
                    reason="Asset generation blocked by configured budget: " + "; ".join(reasons) + ".",
                    estimated_cost=0.0,
                    metadata={
                        **decision.metadata,
                        "blocked_reason": "asset_budget_exceeded",
                        "budget_max_paid_cost": max_paid_cost,
                        "budget_max_paid_generations": max_paid_generations,
                        "budget_spent_before_decision": round(spent, 4),
                    },
                )
            )
            continue
        spent = next_spent
        paid_generations = next_count
        guarded.append(decision)
    return guarded

def _estimated_cost(settings: dict[str, Any], request: AssetRequest) -> float | None:
    costs = settings.get("estimated_asset_costs")
    if not isinstance(costs, dict):
        costs = settings.get("asset_costs") if isinstance(settings.get("asset_costs"), dict) else {}
    value = costs.get(request.kind) if isinstance(costs, dict) else None
    if isinstance(value, (int, float)):
        return float(value)
    generation = settings.get("generation")
    if isinstance(generation, dict):
        section = generation.get(request.kind)
        if isinstance(section, dict) and isinstance(section.get("estimated_cost"), (int, float)):
            return float(section["estimated_cost"])
    return 0.0

def _asset_budget(settings: dict[str, Any]) -> dict[str, Any]:
    raw = settings.get("asset_budget")
    if not isinstance(raw, dict):
        raw = settings.get("cost_budget") if isinstance(settings.get("cost_budget"), dict) else {}
    max_paid_cost = _float_or_none(_first_present(raw, "max_paid_cost", "max_asset_cost", fallback=settings.get("max_asset_paid_cost")))
    max_paid_generations = _int_or_none(
        _first_present(raw, "max_paid_generations", "max_generation_count", fallback=settings.get("max_paid_asset_generations"))
    )
    enabled = max_paid_cost is not None or max_paid_generations is not None
    warn_only = raw.get("warn_only") is True
    enforce = raw.get("enforce", True) is not False and not warn_only
    return {
        "enabled": enabled,
        "enforce": enforce,
        "warn_only": warn_only,
        "max_paid_cost": max_paid_cost,
        "max_paid_generations": max_paid_generations,
    }

def _budget_summary(settings: dict[str, Any], decisions: list[AssetDecision]) -> dict[str, Any]:
    budget = _asset_budget(settings)
    paid_generation_decisions = tuple(
        decision for decision in decisions if decision.kind == "generate" and (decision.estimated_cost or 0.0) > 0
    )
    blocked_by_budget = tuple(
        decision.decision_id
        for decision in decisions
        if decision.kind == "blocked" and decision.metadata.get("blocked_reason") == "asset_budget_exceeded"
    )
    estimated_paid_cost = round(sum(decision.estimated_cost or 0.0 for decision in paid_generation_decisions), 4)
    over_warn_cost = budget["max_paid_cost"] is not None and estimated_paid_cost > budget["max_paid_cost"]
    over_warn_count = budget["max_paid_generations"] is not None and len(paid_generation_decisions) > budget["max_paid_generations"]
    return {
        **budget,
        "estimated_paid_cost": estimated_paid_cost,
        "paid_generation_count": len(paid_generation_decisions),
        "blocked_by_budget_count": len(blocked_by_budget),
        "blocked_by_budget_ids": blocked_by_budget,
        "status": "blocked" if blocked_by_budget else "warning" if (over_warn_cost or over_warn_count) else "ok",
    }

def _float_or_none(value: Any) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None

def _int_or_none(value: Any) -> int | None:
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return None


def _first_present(values: dict[str, Any], *keys: str, fallback: Any = None) -> Any:
    for key in keys:
        if key in values:
            return values[key]
    return fallback
