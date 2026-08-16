from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from obify.agents import AgentInput, AgentRegistry, AgentResult
from obify.domain import (
    EpisodePlan,
    EpisodeStrategyBrief,
    ProductionBrief,
    RetentionPlan,
    SceneBeat,
    ScenePlan,
    ScriptPlan,
    ScriptSegment,
    TimingPlan,
)
from obify.pipeline.context import PipelineContext
from obify.pipeline.stage_cache import asset_request_stage_cache_fingerprint
from obify.pipeline.stages.plan.planning_bundle_stage import PlanningBundleStage
from obify.pipeline.stages.plan.production_brief_stage import ProductionBriefStage
from obify.pipeline.stages.plan.retention_stage import RetentionStage
from obify.pipeline.stages.plan.script_stage import ScriptStage
from obify.pipeline.stages.prepare.visual_stage import VisualStage
from obify.pipeline.state import PipelineState
from obify.pipeline.strategy_handoff import (
    apply_strategy_to_production_brief,
    apply_strategy_to_retention_plan,
    strategy_handoff_metadata,
)
from obify.quality.promise_review import build_promise_review
from obify.quality.publisher import build_publish_package_model, upload_handoff_payload


def test_strategy_adapters_are_identity_without_explicit_selection() -> None:
    production = ProductionBrief(title="Existing", premise="Existing premise")
    retention = RetentionPlan(
        core_question="Existing question?",
        opening_hook="Existing hook.",
        viewer_implication="Existing implication.",
    )

    assert apply_strategy_to_production_brief(production, None) is production
    assert apply_strategy_to_retention_plan(retention, None) is retention


def test_selected_strategy_changes_planning_and_visual_cache_fingerprints(
    tmp_path: Path,
) -> None:
    first = _strategy()
    second = replace(
        first,
        opportunity_id="subscription-trap",
        topic="The subscription trap hiding in small monthly charges",
        title_directions=("The Subscriptions Quietly Draining Your Paycheck",),
    )
    context = _context(tmp_path)
    base = PipelineState(
        episode=EpisodePlan(episode_id="episode-001", title="Draft"),
        artifacts={"episode_strategy_brief": first},
    )
    changed = base.with_artifact("episode_strategy_brief", second)

    for stage in (PlanningBundleStage(), ProductionBriefStage(), RetentionStage()):
        assert stage.cache_fingerprint(context, base) != stage.cache_fingerprint(context, changed)

    first_brief = apply_strategy_to_production_brief(
        ProductionBrief(title="Draft", premise="Draft premise."), first
    )
    second_brief = apply_strategy_to_production_brief(
        ProductionBrief(title="Draft", premise="Draft premise."), second
    )
    visual_base = (
        base.with_production_brief(first_brief)
        .with_timing(TimingPlan(duration_sec=8.0))
        .with_scenes((ScenePlan(scene_id="scene-001", title="Draft", narration="Draft."),))
    )
    visual_changed = (
        changed.with_production_brief(second_brief)
        .with_timing(TimingPlan(duration_sec=8.0))
        .with_scenes((ScenePlan(scene_id="scene-001", title="Draft", narration="Draft."),))
    )
    assert asset_request_stage_cache_fingerprint(
        context, visual_base, "visual"
    ) != asset_request_stage_cache_fingerprint(context, visual_changed, "visual")


def test_selected_strategy_flows_through_deterministic_production(
    tmp_path: Path,
) -> None:
    strategy = _strategy()
    context = _context(tmp_path)
    state = PipelineState(
        episode=EpisodePlan(episode_id="episode-001", title="Draft episode"),
        artifacts={"episode_strategy_brief": strategy},
    )

    state = ProductionBriefStage().run(context, state)

    assert state.production_brief is not None
    assert state.production_brief.title == strategy.title_directions[0]
    assert state.production_brief.audience == strategy.target_viewer
    assert state.production_brief.hook == strategy.opening_contract
    assert state.production_brief.story_arc == strategy.retention_spine
    assert state.production_brief.metadata["strategy_opportunity_id"] == strategy.opportunity_id
    creative = state.production_brief.metadata["creative_brief"]
    assert creative["viewer_promise"] == strategy.viewer_promise
    assert creative["payoff"] == strategy.payoff
    assert any("Required evidence" in item for item in state.production_brief.source_constraints)

    reapplied = apply_strategy_to_production_brief(state.production_brief, strategy)
    assert reapplied.source_constraints == state.production_brief.source_constraints
    assert (
        reapplied.metadata["strategy_application"]
        == state.production_brief.metadata["strategy_application"]
    )

    state = RetentionStage().run(context, state)

    assert state.retention is not None
    assert state.retention.core_question == strategy.viewer_tension
    assert state.retention.opening_hook == strategy.opening_contract
    assert state.retention.reveal_ladder == strategy.retention_spine
    assert state.retention.closing_payoff == strategy.payoff
    assert state.retention.metadata["strategy_opportunity_id"] == strategy.opportunity_id

    state = state.with_script(
        ScriptPlan(
            title="Draft script",
            synopsis="Draft synopsis",
            segments=(
                ScriptSegment(
                    segment_id="segment-001",
                    scene_id="scene-001",
                    text="A late payment looks small until the second charge arrives.",
                ),
            ),
        )
    )
    state = ScriptStage().run(context, state)

    assert state.script is not None
    assert state.script.metadata["strategy_opportunity_id"] == strategy.opportunity_id
    assert state.script.metadata["strategy_alignment"]["payoff"] == strategy.payoff
    assert (
        state.script.metadata["promise_alignment"]["opening_contract"] == strategy.opening_contract
    )

    state = state.with_timing(TimingPlan(duration_sec=8.0)).with_scenes(
        (
            ScenePlan(
                scene_id="scene-001",
                title="The first fee",
                narration=state.script.segments[0].text,
                beats=(
                    SceneBeat(
                        beat_id="beat-001",
                        purpose="hook",
                        description="A bill beside a phone balance showing the first fee.",
                    ),
                ),
            ),
        )
    )
    state = VisualStage().run(context, state)

    assert state.assets is not None
    assert state.assets.metadata["strategy_opportunity_id"] == strategy.opportunity_id
    assert state.assets.requests[0].metadata["promise_alignment"]["payoff"] == strategy.payoff

    package = build_publish_package_model(context, state)
    state = state.with_publish_package(package)

    assert package.title == strategy.title_directions[0]
    assert package.metadata["strategy_opportunity_id"] == strategy.opportunity_id
    assert package.thumbnail_concepts[0].visual_direction == strategy.thumbnail_concept
    handoff = upload_handoff_payload(package)
    assert handoff["metadata"]["episode_strategy"]["opportunity_id"] == strategy.opportunity_id

    review = build_promise_review(state)
    assert review["status"] == "aligned"
    assert review["strategy_opportunity_id"] == strategy.opportunity_id
    assert all(review["strategy_checks"].values())


def test_creative_agents_receive_strategy_and_cannot_override_contract(
    tmp_path: Path,
) -> None:
    strategy = _strategy()
    context = _context(tmp_path)
    producer = _CaptureAgent("producer", _producer_intent())
    retention = _CaptureAgent("retention_director", _retention_intent())
    writer = _CaptureAgent("scene_writer", _script_intent())
    visual = _CaptureAgent(
        "visual_director",
        {"prompt": "A bill and phone balance.", "visible_character_ids": []},
    )
    agents = AgentRegistry(agents={})
    for agent in (producer, retention, writer, visual):
        agents = agents.with_agent(agent)
    state = PipelineState(
        episode=EpisodePlan(episode_id="episode-001", title="Agent draft"),
        artifacts={"episode_strategy_brief": strategy},
    )

    state = ProductionBriefStage(agents=agents).run(context, state)
    state = RetentionStage(agents=agents).run(context, state)
    state = ScriptStage(agents=agents).run(context, state)
    state = state.with_timing(TimingPlan(duration_sec=8.0)).with_scenes(
        (
            ScenePlan(
                scene_id="scene-001",
                title="Fee chain",
                narration="The first fee causes the next one.",
                beats=(
                    SceneBeat(
                        beat_id="beat-001",
                        purpose="evidence",
                        description="A marked bill and fee timeline.",
                    ),
                ),
            ),
        )
    )
    state = VisualStage(agents=agents).run(context, state)

    for agent in (producer, retention, writer, visual):
        assert agent.last_input is not None
        assert (
            agent.last_input.context["episode_strategy"]["opportunity_id"]
            == strategy.opportunity_id
        )
    assert state.production_brief is not None
    assert state.production_brief.hook == strategy.opening_contract
    assert state.retention is not None
    assert state.retention.closing_payoff == strategy.payoff
    assert state.script is not None
    assert state.script.metadata["strategy_opportunity_id"] == strategy.opportunity_id
    assert state.assets is not None
    assert state.assets.metadata["strategy_opportunity_id"] == strategy.opportunity_id


def test_bundled_planner_receives_and_preserves_selected_strategy(
    tmp_path: Path,
) -> None:
    strategy = _strategy()
    context = _context(tmp_path)
    intent = {
        "production_brief": _producer_intent(),
        "retention": _retention_intent(),
        "editorial": {
            "title": "Agent editorial title",
            "premise": "Agent editorial premise.",
            "beats": [
                {
                    "summary": "Show the first charge.",
                    "purpose": "hook",
                    "visual_anchor": "The first bill.",
                },
                {
                    "summary": "Reveal the intervention point.",
                    "purpose": "payoff",
                    "visual_anchor": "The stopped fee timeline.",
                },
            ],
        },
    }
    agent = _CaptureAgent("plan_director", intent)
    state = PipelineState(
        episode=EpisodePlan(episode_id="episode-001", title="Agent draft"),
        artifacts={"episode_strategy_brief": strategy},
    )

    result = PlanningBundleStage(agents=AgentRegistry(agents={}).with_agent(agent)).run(
        context, state
    )

    assert agent.last_input is not None
    assert agent.last_input.context["episode_strategy"]["opportunity_id"] == strategy.opportunity_id
    assert result.production_brief is not None
    assert result.production_brief.hook == strategy.opening_contract
    assert result.production_brief.metadata["strategy_opportunity_id"] == strategy.opportunity_id
    assert result.retention is not None
    assert result.retention.closing_payoff == strategy.payoff
    assert result.retention.metadata["strategy_opportunity_id"] == strategy.opportunity_id


def test_bundled_planner_schema_complexity_falls_back_even_when_agents_block(
    tmp_path: Path,
) -> None:
    class _SchemaComplexityAgent:
        name = "schema_complexity_agent"
        role = "plan_director"

        def run(self, inputs: AgentInput) -> AgentResult:
            raise RuntimeError("Anthropic Messages API failed: Schema is too complex.")

    context = _context(tmp_path)
    context.settings["agents"] = {"fallback_policy": "block"}
    state = PipelineState(episode=EpisodePlan(episode_id="episode-001", title="Agent draft"))

    result = PlanningBundleStage(
        agents=AgentRegistry(agents={}).with_agent(_SchemaComplexityAgent())
    ).run(context, state)

    assert result.production_brief is None
    diagnostic = result.artifacts["planning_bundle"]
    assert diagnostic["status"] == "rejected"
    assert diagnostic["fallback"] == "separate planning stages"
    assert "Schema is too complex" in diagnostic["reason"]


def test_bundled_planner_grammar_timeout_falls_back_even_when_agents_block(
    tmp_path: Path,
) -> None:
    class _GrammarTimeoutAgent:
        name = "grammar_timeout_agent"
        role = "plan_director"

        def run(self, inputs: AgentInput) -> AgentResult:
            raise RuntimeError("Anthropic Messages API failed: Grammar compilation timed out.")

    context = _context(tmp_path)
    context.settings["agents"] = {"fallback_policy": "block"}
    state = PipelineState(episode=EpisodePlan(episode_id="episode-001", title="Agent draft"))

    result = PlanningBundleStage(
        agents=AgentRegistry(agents={}).with_agent(_GrammarTimeoutAgent())
    ).run(context, state)

    assert result.production_brief is None
    diagnostic = result.artifacts["planning_bundle"]
    assert diagnostic["status"] == "rejected"
    assert diagnostic["fallback"] == "separate planning stages"
    assert "Grammar compilation timed out" in diagnostic["reason"]

def test_strategy_trace_review_reports_broken_consumer_as_advisory() -> None:
    strategy = _strategy()
    metadata = strategy_handoff_metadata(strategy)
    state = PipelineState(
        production_brief=ProductionBrief(
            title="Late fees",
            premise="A fee chain.",
            metadata={
                **metadata,
                "creative_brief": {
                    "viewer_promise": strategy.viewer_promise,
                    "click_trigger": strategy.click_trigger,
                },
            },
        ),
        retention=RetentionPlan(
            core_question=strategy.viewer_tension,
            opening_hook=strategy.opening_contract,
            viewer_implication="This can happen to any working adult.",
            metadata=metadata,
        ),
        script=ScriptPlan(
            title="Late fees",
            segments=(
                ScriptSegment(
                    segment_id="segment-001",
                    scene_id="scene-001",
                    text=strategy.viewer_promise,
                ),
            ),
            metadata={**metadata, "promise_alignment": {"viewer_promise": strategy.viewer_promise}},
        ),
        artifacts={"episode_strategy_brief": strategy},
    )

    review = build_promise_review(state)

    assert review["status"] == "advisory"
    assert review["strategy_checks"]["visuals"] is False
    assert review["strategy_checks"]["publisher"] is False
    messages = tuple(item.message for item in review["findings"])
    assert "Visual plan lost the selected opportunity trace." in messages
    assert "Publish package lost the selected opportunity trace." in messages


class _CaptureAgent:
    name = "strategy_capture"

    def __init__(self, role: str, intent: dict) -> None:
        self.role = role
        self.intent = intent
        self.last_input: AgentInput | None = None

    def run(self, inputs: AgentInput) -> AgentResult:
        self.last_input = inputs
        return AgentResult(intent=self.intent, confidence=0.9)


def _strategy() -> EpisodeStrategyBrief:
    return EpisodeStrategyBrief(
        opportunity_id="late-fee-chain",
        topic="The real cost of one late payment",
        angle="Trace how one missed date creates a chain of avoidable charges.",
        reason_to_make="Concrete stakes and strong channel fit.",
        target_viewer="Working adults living paycheck to paycheck",
        viewer_tension="Why does one late bill keep creating new charges?",
        viewer_promise="Trace every added cost and show where the chain can be stopped.",
        click_trigger="$147 from one missed date",
        payoff="Reveal the exact intervention point that prevents the next charge.",
        title_directions=("Why One Late Payment Costs More Than You Think",),
        thumbnail_concept="A $40 bill splitting into three red fee notices.",
        title_thumbnail_relationship="The title names the mystery; the image shows multiplication.",
        opening_contract="Open on the first $40 fee becoming $147 within one billing cycle.",
        retention_spine=(
            "Show the first fee.",
            "Reveal the second-order charges.",
            "Return to the point where the chain could have stopped.",
        ),
        must_cover_evidence=("A sourced fee-chain calculation",),
        visual_proof_opportunities=("The bill-to-fee timeline",),
        risks=("Do not imply every provider charges identical fees.",),
        constraints=("Use current, sourced fee examples.",),
        applicable_lessons=("Prove the opening number before expanding.",),
        evidence_ids=("manual:fee-chain",),
        metadata={
            "channel_id": "demo",
            "strategy_source": "strategy/channel-strategy.yaml",
            "strategy_sha256": "abc123",
            "selection_policy": "explicit",
        },
    )


def _context(tmp_path: Path) -> PipelineContext:
    root = tmp_path / "episode-001"
    root.mkdir()
    return PipelineContext(
        project_root=root,
        episode_id="episode-001",
        settings={"title": "Draft episode", "prompt": "Explain a late-payment fee chain."},
    )


def _producer_intent() -> dict:
    return {
        "title": "Agent title that should be overridden",
        "premise": "Agent premise.",
        "audience": "Everyone",
        "hook": "Agent hook that should be overridden.",
        "research_need": "none",
        "story_arc": ["Agent setup", "Agent payoff"],
        "source_constraints": ["Do not invent facts."],
        "viewer_promise": "Agent promise that should be overridden.",
    }


def _retention_intent() -> dict:
    return {
        "core_question": "Agent question?",
        "opening_hook": "Agent opening.",
        "viewer_implication": "The viewer may recognize this pattern.",
        "reveal_ladder": ["Agent reveal", "Agent payoff"],
        "closing_payoff": "Agent payoff that should be overridden.",
        "scene_beats": [
            {
                "role": "hook",
                "viewer_question": "What caused the fee?",
                "tension": "The charge keeps growing.",
                "transition_hook": "The second charge changes the answer.",
            }
        ],
    }


def _script_intent() -> dict:
    return {
        "title": "Late fee chain",
        "synopsis": "Trace the chain.",
        "segments": [
            {
                "segment_id": "segment-001",
                "scene_id": "scene-001",
                "text": "One late payment creates a second charge.",
                "visual_anchor": "A bill beside a growing fee total.",
            }
        ],
    }
