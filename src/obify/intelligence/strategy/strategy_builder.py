from __future__ import annotations

from obify.domain.channel_strategy import EpisodeStrategyBrief, TopicOpportunity
from obify.intelligence.channel.channel_memory import ChannelMemory, ChannelStrategyValidationError


def select_topic_opportunity(
    memory: ChannelMemory,
    *,
    requested_id: str | None = None,
) -> TopicOpportunity | None:
    """Return only an explicitly selected opportunity."""

    selected_id = (requested_id or memory.selected_opportunity_id or "").strip()
    if not selected_id:
        return None
    for opportunity in memory.opportunities:
        if opportunity.opportunity_id == selected_id:
            return opportunity
    raise ChannelStrategyValidationError(
        f"Selected opportunity {selected_id!r} is not present in channel strategy."
    )


def build_episode_strategy_brief(
    memory: ChannelMemory,
    opportunity: TopicOpportunity,
) -> EpisodeStrategyBrief:
    """Project durable channel memory into a compact episode contract."""

    strategy = memory.strategy
    preview_contract = opportunity.metadata.get("opportunity_preview_contract")
    metadata = {
        "channel_id": strategy.channel_id,
        "strategy_source": memory.provenance.source_path,
        "strategy_sha256": memory.provenance.source_sha256,
        "selection_policy": "explicit",
    }
    if isinstance(preview_contract, dict):
        metadata.update(
            {
                "opportunity_preview_contract": dict(preview_contract),
                "selected_preview_id": opportunity.metadata.get("selected_preview_id"),
                "preview_handoff_applied": True,
            }
        )
    return EpisodeStrategyBrief(
        opportunity_id=opportunity.opportunity_id,
        topic=opportunity.topic,
        angle=opportunity.angle,
        reason_to_make=opportunity.rationale,
        target_viewer=opportunity.target_viewer or strategy.target_audience,
        viewer_tension=opportunity.viewer_tension or opportunity.audience_question,
        viewer_promise=opportunity.viewer_promise,
        click_trigger=opportunity.click_trigger,
        payoff=opportunity.payoff,
        title_directions=opportunity.title_directions,
        thumbnail_concept=opportunity.thumbnail_concept,
        title_thumbnail_relationship=opportunity.title_thumbnail_relationship,
        opening_contract=opportunity.opening_contract,
        retention_spine=opportunity.retention_spine,
        must_cover_evidence=opportunity.must_cover_evidence,
        visual_proof_opportunities=opportunity.visual_proof_opportunities,
        risks=opportunity.risks,
        constraints=(*strategy.exclusions, *opportunity.constraints),
        applicable_lessons=opportunity.applicable_lessons,
        strategy_version=strategy.schema_version,
        evidence_ids=opportunity.evidence_ids,
        metadata=metadata,
    )
