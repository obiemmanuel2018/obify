from __future__ import annotations

import json
from dataclasses import asdict, replace
from pathlib import Path

import pytest
import yaml

from obify.domain import (
    EpisodePlan,
    EpisodeStrategyBrief,
    ProductionBrief,
    PublishPackage,
    TopicOpportunity,
)
from obify.domain.market_decisions import (
    MarketOpportunityDecisionArtifact,
    OpportunityCandidateAssessment,
)
from obify.domain.market_evidence import MarketEvidenceItem, MarketEvidenceMap, TopicCluster
from obify.domain.market_intelligence import (
    OpportunityEvidenceBundle,
    VideoOpportunityDecision,
)
from obify.domain.recommendations import NextVideoQueue
from obify.intelligence.market.analysis.creative_strategy import (
    MarketCreativeStrategyError,
    apply_market_creative_strategy,
    build_market_creative_strategy,
)
from obify.intelligence.market.analysis.decision_store import write_market_opportunity_decision
from obify.intelligence.market.analysis.evidence_store import write_market_evidence_map
from obify.intelligence.strategy.recommendation_queue import write_next_video_queue
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.stages.plan.strategy.channel_strategy_stage import ChannelStrategyStage
from obify.pipeline.stages.plan.research.research_stage import BriefResearchStage
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages.plan.strategy.handoff import (
    apply_strategy_to_production_brief,
    episode_strategy_payload,
    strategy_handoff_metadata,
)
from obify.quality.market_creative_review import market_creative_review_findings
from obify.storage import ChannelRef


def test_market_creative_contract_omits_source_copy_and_is_deterministic(
    tmp_path: Path,
) -> None:
    channel, selected, artifact, evidence_map = _fixtures(tmp_path)

    first = build_market_creative_strategy(
        selected,
        artifact,
        evidence_map,
        expected_decision_id=artifact.decision.decision_id,
        as_of="2026-07-16T12:00:00Z",
    )
    second = build_market_creative_strategy(
        selected,
        artifact,
        evidence_map,
        expected_decision_id=artifact.decision.decision_id,
        as_of="2026-07-16T12:00:00Z",
    )
    payload = json.dumps(asdict(first), sort_keys=True)

    assert first == second
    assert first.opportunity_id == selected.opportunity_id
    assert len(first.references) == 2
    assert {item.evidence_role for item in first.references} == {
        "support",
        "counter_evidence",
    }
    assert "Competitor Fee Trap Title" not in payload
    assert "DO NOT LEAK THIS DESCRIPTION" not in payload
    assert all(len(item.title_fingerprint) == 64 for item in first.references)
    assert "discovery leads" in first.research_requirements[0]
    assert first.no_copying_rules
    assert channel.channel_id == "demo"


def test_market_creative_strategy_enriches_existing_handoff_and_forces_research(
    tmp_path: Path,
) -> None:
    _channel, selected, artifact, evidence_map = _fixtures(tmp_path)
    market = build_market_creative_strategy(
        selected,
        artifact,
        evidence_map,
        as_of="2026-07-16T12:00:00Z",
    )
    brief = apply_market_creative_strategy(_episode_brief(selected), market)
    payload = episode_strategy_payload(brief)

    assert payload["market_creative_strategy"]["strategy_id"] == market.strategy_id
    assert any("Do not copy" in item for item in brief.constraints)
    production = apply_strategy_to_production_brief(
        ProductionBrief(title="Draft", premise="Draft premise", research_need="none"),
        brief,
    )
    assert production.metadata["market_strategy_id"] == market.strategy_id
    assert production.metadata["creative_brief"]["market_differentiation"]
    assert any("discovery leads" in item for item in production.source_constraints)

    context = PipelineContext(
        project_root=tmp_path / "standalone-episode",
        episode_id="standalone-episode",
    )
    context.project_root.mkdir()
    result = BriefResearchStage().run(
        context,
        PipelineState(production_brief=production),
    )

    assert result.research is not None
    requirement = result.research.metadata["requirement"]
    assert requirement["need"] == "standard"
    assert requirement["policy"] == "market_creative_strategy"
    assert requirement["market_strategy_id"] == market.strategy_id


def test_channel_strategy_stage_loads_selected_market_bundle(tmp_path: Path) -> None:
    channel, selected, artifact, evidence_map = _fixtures(tmp_path)
    episode = channel.root / "videos" / "episode-001"
    episode.mkdir(parents=True)
    channel.strategy_dir.mkdir(parents=True)
    channel.default_strategy_path.write_text(
        yaml.safe_dump(
            {
                "schema_version": 1,
                "document_version": 1,
                "channel_id": "demo",
                "channel_promise": "Explain hidden household costs clearly.",
                "target_audience": "Working adults",
                "content_pillars": ["Hidden fees"],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    write_market_evidence_map(channel, evidence_map)
    write_market_opportunity_decision(channel, artifact)
    write_next_video_queue(
        channel,
        NextVideoQueue(
            channel_id="demo",
            opportunities=(selected,),
            selected_opportunity_id=selected.opportunity_id,
            metadata={
                "selection_policy": "explicit",
                "market_decision_id": artifact.decision.decision_id,
            },
        ),
        expected_version=0,
    )
    context = PipelineContext(
        project_root=episode,
        episode_id=episode.name,
        settings={"intelligence": {"market_as_of": "2026-07-16T12:00:00Z"}},
    )

    result = ChannelStrategyStage().run(
        context,
        PipelineState(episode=EpisodePlan(episode_id=episode.name, title="Draft")),
    )

    market = result.artifacts["market_creative_strategy"]
    brief = result.artifacts["episode_strategy_brief"]
    assert market.market_decision_id == artifact.decision.decision_id
    assert brief.metadata["market_strategy_id"] == market.strategy_id
    assert result.artifacts["market_evidence_map_id"] == evidence_map.evidence_map_id
    assert result.artifacts["selected_topic_opportunity"].status == "selected"


def test_stale_or_mismatched_market_selection_fails_before_production(
    tmp_path: Path,
) -> None:
    _channel, selected, artifact, evidence_map = _fixtures(tmp_path)

    with pytest.raises(MarketCreativeStrategyError, match="stale"):
        build_market_creative_strategy(
            selected,
            artifact,
            evidence_map,
            as_of="2026-08-15T12:00:00Z",
        )
    with pytest.raises(MarketCreativeStrategyError, match="another market decision"):
        build_market_creative_strategy(
            selected,
            artifact,
            evidence_map,
            expected_decision_id="market-decision-other",
            as_of="2026-07-16T12:00:00Z",
        )
    with pytest.raises(MarketCreativeStrategyError, match="insufficient"):
        build_market_creative_strategy(
            selected,
            replace(
                artifact,
                decision=replace(
                    artifact.decision,
                    status="insufficient_evidence",
                ),
            ),
            evidence_map,
            as_of="2026-07-16T12:00:00Z",
        )
    selected_bundle_id = str(selected.metadata["bundle_id"])
    mismatched_approval = replace(
        artifact,
        bundles=tuple(
            replace(bundle, youtube_derived_metrics_approval_id="approval-other")
            if bundle.bundle_id == selected_bundle_id
            else bundle
            for bundle in artifact.bundles
        ),
    )
    with pytest.raises(MarketCreativeStrategyError, match="approval provenance"):
        build_market_creative_strategy(
            selected,
            mismatched_approval,
            evidence_map,
            as_of="2026-07-16T12:00:00Z",
        )


def test_market_review_blocks_exact_reference_title_and_broken_trace(tmp_path: Path) -> None:
    _channel, selected, artifact, evidence_map = _fixtures(tmp_path)
    market = build_market_creative_strategy(
        selected,
        artifact,
        evidence_map,
        as_of="2026-07-16T12:00:00Z",
    )
    brief = apply_market_creative_strategy(_episode_brief(selected), market)
    metadata = strategy_handoff_metadata(brief)
    state = PipelineState(
        production_brief=ProductionBrief(
            title="Competitor Fee Trap Title",
            premise="A source-grounded original investigation.",
            metadata=metadata,
        ),
        publish_package=PublishPackage(
            episode_id="episode-001",
            title="Competitor Fee Trap Title",
            metadata={},
        ),
        artifacts={
            "episode_strategy_brief": brief,
            "market_creative_strategy": market,
        },
    )

    findings = market_creative_review_findings(state)

    assert any("exactly matches" in item.message for item in findings)
    assert any("Publish package lost" in item.message for item in findings)
    assert all(item.severity == "error" for item in findings)


def _fixtures(
    tmp_path: Path,
) -> tuple[
    ChannelRef,
    TopicOpportunity,
    MarketOpportunityDecisionArtifact,
    MarketEvidenceMap,
]:
    channel = ChannelRef(root=tmp_path / "content" / "channels" / "demo", channel_id="demo")
    support = MarketEvidenceItem(
        record_id="youtube-video-support",
        video_id="support-video",
        channel_id="public-channel-a",
        title="Competitor Fee Trap Title",
        description="DO NOT LEAK THIS DESCRIPTION",
        published_at="2026-07-10T12:00:00Z",
        source_url="https://youtube.com/watch?v=support-video",
        query_ids=("query-fees",),
        content_format="long_form",
    )
    counter = MarketEvidenceItem(
        record_id="youtube-video-counter",
        video_id="counter-video",
        channel_id="public-channel-b",
        title="A Different View of Household Fees",
        description="DO NOT LEAK THIS COUNTER DESCRIPTION",
        published_at="2026-07-11T12:00:00Z",
        source_url="https://youtube.com/watch?v=counter-video",
        query_ids=("query-counter",),
        content_format="long_form",
    )
    cluster = TopicCluster(
        cluster_id="topic-cluster-hidden-fees",
        label="Hidden paycheck fees",
        summary="Trace recurring charges and their practical consequences.",
        source_record_ids=(support.record_id,),
        counter_evidence_record_ids=(counter.record_id,),
        query_ids=("query-fees", "query-counter"),
        channel_ids=(support.channel_id, counter.channel_id),
        content_formats=("long_form",),
        audience_phrases=("fees quietly drain your paycheck",),
    )
    evidence_map = MarketEvidenceMap(
        evidence_map_id="market-evidence-map-phase26",
        scan_id="market-scan-phase26",
        channel_id="demo",
        generated_at="2026-07-15T12:00:00Z",
        expires_at="2026-08-14T12:00:00Z",
        analysis_version="market-evidence-map-v1",
        clusters=(cluster,),
        evidence_items=(support, counter),
        unclustered_record_ids=(counter.record_id,),
        warnings=(),
    )
    selected = TopicOpportunity(
        opportunity_id="market-topic-cluster-hidden-fees",
        topic=cluster.label,
        angle=cluster.summary,
        target_viewer="Working adults",
        viewer_tension="Where does the paycheck actually leak?",
        viewer_promise="Show the recurring fee chain and how to interrupt it.",
        click_trigger="The invisible monthly fee chain",
        payoff="Reveal the practical intervention point.",
        title_directions=("The Fees Quietly Draining Your Paycheck",),
        thumbnail_concept="An original paycheck breakdown with highlighted fee lines.",
        title_thumbnail_relationship="The title names the cost; the image reveals the chain.",
        opening_contract="Open on a paycheck losing value one small charge at a time.",
        retention_spine=("Show the first fee.", "Trace the chain.", "Reveal the intervention."),
        visual_proof_opportunities=("An original fee-chain diagram.",),
        applicable_lessons=("Prove the opening number before expanding.",),
        evidence_ids=(support.record_id, counter.record_id),
        status="selected",
        metadata={
            "candidate_source": "public_youtube_market_decision",
            "cluster_id": cluster.cluster_id,
            "bundle_id": "opportunity-bundle-phase26",
        },
    )
    bundle = OpportunityEvidenceBundle(
        bundle_id="opportunity-bundle-phase26",
        opportunity_id=selected.opportunity_id,
        source_record_ids=(support.record_id, counter.record_id),
        facts=("Support records: 1.", "Counter-evidence records: 1."),
        inferences=("Current coverage leaves the practical intervention unresolved.",),
        creative_judgments=("Lead with the invisible recurring cost to working adults.",),
        counter_evidence=("One related record presents a different interpretation.",),
        generated_at="2026-07-15T12:00:00Z",
        expires_at="2026-08-14T12:00:00Z",
        analysis_version="market-opportunity-synthesis-v1",
        youtube_derived_metrics_approval_id="approval-2026",
    )
    assessment = OpportunityCandidateAssessment(
        opportunity_id=selected.opportunity_id,
        bundle_id=bundle.bundle_id,
        rank=1,
        eligibility="eligible",
        component_scores={"channel_fit": 0.8, "market_strength": 0.7},
        penalties={"market_saturation": 0.1},
        overall_score=0.75,
        confidence=0.8,
        reasons=("Strong channel fit and current market evidence.",),
        unknowns=(),
        source_signal_ids=("market-signal-interest",),
        source_performance_snapshot_ids=(),
    )
    decision = VideoOpportunityDecision(
        decision_id="market-decision-phase26",
        channel_id="demo",
        status="manual_review",
        winner_bundle_id=None,
        alternative_bundle_ids=(bundle.bundle_id,),
        rationale="Creator selected this credible alternative explicitly.",
        confidence=0.8,
        unknowns=("credible_alternative_depth",),
        generated_at="2026-07-15T12:00:00Z",
        expires_at="2026-08-14T12:00:00Z",
        analysis_version="market-opportunity-decision-v1",
    )
    artifact = MarketOpportunityDecisionArtifact(
        decision=decision,
        bundles=(bundle,),
        assessments=(assessment,),
        evidence_map_id=evidence_map.evidence_map_id,
        signal_set_id="market-signal-set-phase26",
        source_memory_version="memory-v1",
        generated_at=decision.generated_at,
        expires_at=decision.expires_at,
        delete_by="2029-07-14T12:00:00Z",
        analysis_version="market-opportunity-decision-v1",
        youtube_derived_metrics_approval_id="approval-2026",
        metadata={"selection_policy": "explicit"},
    )
    return channel, selected, artifact, evidence_map


def _episode_brief(selected: TopicOpportunity) -> EpisodeStrategyBrief:
    return EpisodeStrategyBrief(
        opportunity_id=selected.opportunity_id,
        topic=selected.topic,
        angle=selected.angle,
        target_viewer=selected.target_viewer,
        viewer_tension=selected.viewer_tension,
        viewer_promise=selected.viewer_promise,
        click_trigger=selected.click_trigger,
        payoff=selected.payoff,
        title_directions=selected.title_directions,
        thumbnail_concept=selected.thumbnail_concept,
        title_thumbnail_relationship=selected.title_thumbnail_relationship,
        opening_contract=selected.opening_contract,
        retention_spine=selected.retention_spine,
        visual_proof_opportunities=selected.visual_proof_opportunities,
        applicable_lessons=selected.applicable_lessons,
        evidence_ids=selected.evidence_ids,
        metadata={
            "channel_id": "demo",
            "strategy_source": "strategy/channel-strategy.yaml",
            "strategy_sha256": "strategy-hash",
            "selection_policy": "explicit",
        },
    )
