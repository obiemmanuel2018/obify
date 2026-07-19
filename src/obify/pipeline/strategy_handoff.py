from __future__ import annotations

from dataclasses import replace
from typing import Any, Mapping

from obify.domain import EpisodeStrategyBrief, ProductionBrief, RetentionPlan


def episode_strategy_from_artifacts(
    artifacts: Mapping[str, Any] | None,
) -> EpisodeStrategyBrief | None:
    """Return the typed selected strategy contract from pipeline artifacts."""

    if not isinstance(artifacts, Mapping):
        return None
    value = artifacts.get("episode_strategy_brief")
    return value if isinstance(value, EpisodeStrategyBrief) else None


def episode_strategy_from_state(state: Any) -> EpisodeStrategyBrief | None:
    return episode_strategy_from_artifacts(getattr(state, "artifacts", None))


def episode_strategy_payload(brief: EpisodeStrategyBrief | None) -> dict[str, Any]:
    """Build the bounded, JSON-friendly contract supplied to creative roles."""

    if brief is None:
        return {}
    return {
        "opportunity_id": brief.opportunity_id,
        "topic": brief.topic,
        "angle": brief.angle,
        "reason_to_make": brief.reason_to_make,
        "target_viewer": brief.target_viewer,
        "viewer_tension": brief.viewer_tension,
        "viewer_promise": brief.viewer_promise,
        "click_trigger": brief.click_trigger,
        "payoff": brief.payoff,
        "title_directions": brief.title_directions,
        "thumbnail_concept": brief.thumbnail_concept,
        "title_thumbnail_relationship": brief.title_thumbnail_relationship,
        "opening_contract": brief.opening_contract,
        "retention_spine": brief.retention_spine,
        "must_cover_evidence": brief.must_cover_evidence,
        "visual_proof_opportunities": brief.visual_proof_opportunities,
        "risks": brief.risks,
        "constraints": brief.constraints,
        "applicable_lessons": brief.applicable_lessons,
        "strategy_version": brief.strategy_version,
        "evidence_ids": brief.evidence_ids,
        "channel_id": brief.metadata.get("channel_id"),
        "strategy_source": brief.metadata.get("strategy_source"),
        "strategy_sha256": brief.metadata.get("strategy_sha256"),
        "selection_policy": brief.metadata.get("selection_policy"),
        "market_creative_strategy": brief.metadata.get("market_creative_strategy"),
        "opportunity_preview_contract": brief.metadata.get("opportunity_preview_contract"),
    }


def strategy_alignment_contract(brief: EpisodeStrategyBrief | None) -> dict[str, Any]:
    if brief is None:
        return {}
    return {
        key: value
        for key, value in {
            "opportunity_id": brief.opportunity_id,
            "target_viewer": brief.target_viewer,
            "viewer_tension": brief.viewer_tension,
            "viewer_promise": brief.viewer_promise,
            "click_trigger": brief.click_trigger,
            "opening_contract": brief.opening_contract,
            "payoff": brief.payoff,
            "title_directions": brief.title_directions,
            "thumbnail_concept": brief.thumbnail_concept,
            "title_thumbnail_relationship": brief.title_thumbnail_relationship,
            "must_cover_evidence": brief.must_cover_evidence,
            "visual_proof_opportunities": brief.visual_proof_opportunities,
            "constraints": brief.constraints,
            "applicable_lessons": brief.applicable_lessons,
            "evidence_ids": brief.evidence_ids,
            "market_creative_strategy": brief.metadata.get("market_creative_strategy"),
            "opportunity_preview_contract": brief.metadata.get(
                "opportunity_preview_contract"
            ),
        }.items()
        if value not in (None, "", (), [], {})
    }


def strategy_creative_brief(brief: EpisodeStrategyBrief | None) -> dict[str, str]:
    if brief is None:
        return {}
    title_angle = brief.title_directions[0] if brief.title_directions else brief.topic
    visual_click_object = (
        brief.visual_proof_opportunities[0]
        if brief.visual_proof_opportunities
        else brief.thumbnail_concept
    )
    market = _mapping(brief.metadata.get("market_creative_strategy"))
    preview = _mapping(brief.metadata.get("opportunity_preview_contract"))
    differentiation = _first_text(market.get("differentiation_requirements"))
    return {
        key: value
        for key, value in {
            "viewer_promise": brief.viewer_promise,
            "click_trigger": brief.click_trigger,
            "title_angle": title_angle,
            "thumbnail_angle": brief.thumbnail_concept or brief.title_thumbnail_relationship,
            "visual_click_object": visual_click_object,
            "retention_promise": brief.payoff or brief.viewer_promise,
            "opening_contract": brief.opening_contract,
            "payoff": brief.payoff,
            "market_differentiation": differentiation,
            "market_strategy_id": str(brief.metadata.get("market_strategy_id") or ""),
            "preview_id": str(preview.get("preview_id") or ""),
            "preview_differentiation": str(preview.get("differentiation") or ""),
        }.items()
        if value
    }


def strategy_handoff_metadata(brief: EpisodeStrategyBrief | None) -> dict[str, Any]:
    if brief is None:
        return {}
    market = brief.metadata.get("market_creative_strategy")
    preview = brief.metadata.get("opportunity_preview_contract")
    return {
        "episode_strategy": episode_strategy_payload(brief),
        "strategy_alignment": strategy_alignment_contract(brief),
        "strategy_opportunity_id": brief.opportunity_id,
        **(
            {
                "market_creative_strategy": market,
                "market_strategy_id": brief.metadata.get("market_strategy_id"),
            }
            if isinstance(market, dict)
            else {}
        ),
        **(
            {
                "opportunity_preview_contract": preview,
                "selected_preview_id": brief.metadata.get("selected_preview_id"),
                "preview_handoff_applied": True,
            }
            if isinstance(preview, dict)
            else {}
        ),
    }


def apply_strategy_to_production_brief(
    production_brief: ProductionBrief,
    strategy: EpisodeStrategyBrief | None,
) -> ProductionBrief:
    """Make the explicit strategy authoritative while retaining producer trace."""

    if strategy is None:
        return production_brief
    producer_creative = _mapping(production_brief.metadata.get("creative_brief"))
    strategy_creative = strategy_creative_brief(strategy)
    creative = {**producer_creative, **strategy_creative}
    strategy_focus = _strategy_focus(strategy, fallback=production_brief.premise)
    prior_application = _mapping(production_brief.metadata.get("strategy_application"))
    metadata = {
        **production_brief.metadata,
        **strategy_handoff_metadata(strategy),
        "creative_brief": creative,
        "strategy_application": prior_application
        or {
            "policy": "explicit_selection_is_authoritative",
            "producer_title": production_brief.title,
            "producer_premise": production_brief.premise,
            "producer_audience": production_brief.audience,
            "producer_hook": production_brief.hook,
            "producer_creative_brief": producer_creative,
        },
    }
    return replace(
        production_brief,
        title=(strategy.title_directions[0] if strategy.title_directions else None)
        or strategy.topic
        or production_brief.title,
        premise=strategy_focus,
        audience=strategy.target_viewer or production_brief.audience,
        hook=strategy.opening_contract or strategy.click_trigger or production_brief.hook,
        story_arc=strategy.retention_spine or production_brief.story_arc,
        source_constraints=_merge_strings(
            production_brief.source_constraints,
            strategy.constraints,
            tuple(f"Required evidence: {item}" for item in strategy.must_cover_evidence),
        ),
        risks=_merge_strings(production_brief.risks, strategy.risks),
        metadata=metadata,
    )


def apply_strategy_to_retention_plan(
    retention: RetentionPlan,
    strategy: EpisodeStrategyBrief | None,
) -> RetentionPlan:
    """Apply opening, reveal, and payoff requirements to a retention plan."""

    if strategy is None:
        return retention
    prior_application = _mapping(retention.metadata.get("strategy_application"))
    return replace(
        retention,
        core_question=strategy.viewer_tension or retention.core_question,
        opening_hook=strategy.opening_contract or strategy.click_trigger or retention.opening_hook,
        reveal_ladder=strategy.retention_spine or retention.reveal_ladder,
        closing_payoff=strategy.payoff or retention.closing_payoff,
        metadata={
            **retention.metadata,
            **strategy_handoff_metadata(strategy),
            "strategy_application": prior_application
            or {
                "policy": "explicit_selection_is_authoritative",
                "original_core_question": retention.core_question,
                "original_opening_hook": retention.opening_hook,
                "original_reveal_ladder": retention.reveal_ladder,
                "original_closing_payoff": retention.closing_payoff,
            },
        },
    )


def _strategy_focus(strategy: EpisodeStrategyBrief, *, fallback: str) -> str:
    values = (strategy.topic, strategy.angle, strategy.viewer_promise)
    parts = []
    seen: set[str] = set()
    for value in values:
        text = " ".join(str(value or "").split()).strip(" .")
        normalized = text.casefold()
        if text and normalized not in seen:
            parts.append(text)
            seen.add(normalized)
    return ". ".join(parts) + "." if parts else fallback


def _mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def _merge_strings(*values: Any) -> tuple[str, ...]:
    merged: list[str] = []
    for value in values:
        if isinstance(value, str) and value.strip():
            merged.append(value.strip())
        elif isinstance(value, (list, tuple)):
            merged.extend(str(item).strip() for item in value if str(item).strip())
    return tuple(dict.fromkeys(merged))


def _first_text(value: Any) -> str:
    if isinstance(value, (list, tuple)):
        return next(
            (
                str(item).strip()
                for item in value
                if isinstance(item, str) and item.strip()
            ),
            "",
        )
    return ""
