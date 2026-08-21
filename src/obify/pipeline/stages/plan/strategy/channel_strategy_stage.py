from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from obify.intelligence.channel.channel_memory import load_channel_memory
from obify.intelligence.strategy.projection import (
    DEFAULT_PROJECTION_MAX_CHARS,
    DEFAULT_PROJECTION_MAX_ITEMS,
    build_channel_memory_projection,
)
from obify.intelligence.strategy.strategy_builder import (
    build_episode_strategy_brief,
    select_topic_opportunity,
)
from obify.intelligence.market.analysis.creative_strategy import (
    apply_market_creative_strategy,
    build_market_creative_strategy,
    is_market_opportunity,
)
from obify.intelligence.market.analysis.decision_store import load_market_opportunity_decision
from obify.intelligence.market.analysis.evidence_store import load_market_evidence_map
from obify.intelligence.strategy.strategy_quality import build_strategy_quality_report
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.storage import ChannelRef


@dataclass(frozen=True)
class ChannelStrategyStage:
    """Load optional durable channel strategy before creative planning."""

    name: str = "channel_strategy"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        settings = _intelligence_settings(context.settings)
        if settings.get("enabled") is False:
            return state
        channel = _channel_ref(context, settings)
        if channel is None:
            return state
        strategy_path = settings.get("strategy_path")
        memory = load_channel_memory(
            channel,
            strategy_path=strategy_path if isinstance(strategy_path, (str, Path)) else None,
        )
        if memory is None:
            return state

        updated = state.with_artifact("channel_memory", memory)
        updated = updated.with_artifact("channel_strategy", memory.strategy)
        updated = updated.with_artifact("topic_opportunities", memory.opportunities)
        updated = updated.with_artifact("strategy_provenance", memory.provenance)

        if settings.get("ignore_selected_opportunity") is True:
            selected = None
        else:
            requested_id = settings.get("selected_opportunity_id")
            if not isinstance(requested_id, str):
                requested_id = context.settings.get("topic_opportunity_id")
            selected = select_topic_opportunity(
                memory,
                requested_id=requested_id if isinstance(requested_id, str) else None,
            )
        projection_settings = (
            settings.get("projection") if isinstance(settings.get("projection"), dict) else {}
        )
        projection = build_channel_memory_projection(
            memory,
            selected_opportunity=selected,
            max_chars=_bounded_int(
                projection_settings.get("max_chars"),
                default=DEFAULT_PROJECTION_MAX_CHARS,
                minimum=256,
                maximum=50_000,
            ),
            max_items_per_section=_bounded_int(
                projection_settings.get("max_items_per_section"),
                default=DEFAULT_PROJECTION_MAX_ITEMS,
                minimum=1,
                maximum=50,
            ),
        )
        updated = updated.with_artifact("channel_memory_projection", projection)
        if selected is None:
            return updated.with_artifact(
                "strategy_quality_report",
                build_strategy_quality_report(memory),
            )
        brief = build_episode_strategy_brief(memory, selected)
        market_strategy = None
        market_decision = None
        if is_market_opportunity(selected):
            market_decision = load_market_opportunity_decision(channel)
            if market_decision is None:
                raise ValueError(
                    "The selected market opportunity has no current decision. "
                    f"Run: obify strategy recommend {channel.channel_id}"
                )
            evidence_map = load_market_evidence_map(channel)
            if evidence_map is None:
                raise ValueError(
                    "The selected market opportunity has no current evidence map. "
                    f"Run: obify discover market-map {channel.channel_id}"
                )
            queue_metadata = (
                memory.recommendation_queue.metadata
                if memory.recommendation_queue is not None
                else {}
            )
            expected_decision_id = queue_metadata.get("market_decision_id")
            if not isinstance(expected_decision_id, str) or not expected_decision_id:
                raise ValueError(
                    "The selected market queue lost its decision ID. "
                    f"Run: obify strategy recommend {channel.channel_id}"
                )
            market_as_of = settings.get("market_as_of")
            market_strategy = build_market_creative_strategy(
                selected,
                market_decision,
                evidence_map,
                expected_decision_id=expected_decision_id,
                as_of=market_as_of if isinstance(market_as_of, str) else None,
            )
            brief = apply_market_creative_strategy(brief, market_strategy)
        result = (
            updated.with_artifact("selected_topic_opportunity", selected)
            .with_artifact("episode_strategy_brief", brief)
            .with_artifact(
                "strategy_quality_report",
                build_strategy_quality_report(memory, opportunity=selected),
            )
        )

        if market_strategy is not None and market_decision is not None:
            result = (
                result.with_artifact("market_creative_strategy", market_strategy)
                .with_artifact("market_opportunity_decision", market_decision)
                .with_artifact("market_evidence_map_id", market_decision.evidence_map_id)
            )
        return result


def _intelligence_settings(settings: dict[str, Any]) -> dict[str, Any]:
    value = settings.get("intelligence")
    return dict(value) if isinstance(value, dict) else {}


def _channel_ref(
    context: PipelineContext,
    settings: dict[str, Any],
) -> ChannelRef | None:
    configured_root = settings.get("channel_root")
    if isinstance(configured_root, (str, Path)) and str(configured_root).strip():
        root = Path(configured_root)
        if not root.is_absolute():
            root = context.project_root / root
        channel_id = settings.get("channel_id")
        return ChannelRef(
            root=root,
            channel_id=channel_id.strip()
            if isinstance(channel_id, str) and channel_id.strip()
            else root.name,
        )
    return ChannelRef.from_episode_root(context.project_root)


def _bounded_int(value: Any, *, default: int, minimum: int, maximum: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        return default
    return max(minimum, min(maximum, value))
