from __future__ import annotations

import json
from pathlib import Path

import pytest

from obify.agents import AgentInput, AgentResult, build_agent_creative_brief
from obify.agents.compliance import CompliantAgent
from obify.agents.contracts import AgentContractError
from obify.agents.providers.role_agent import (
    ModelProviderError,
    agent_result_from_response,
    prompt_for_input,
)
from obify.agents.structured_outputs import output_schema_for_input
from obify.domain import EpisodePlan
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.shared.creative_brief import creative_brief_for_role
from obify.pipeline.stages.plan.story.editorial_stage import _validate_story_editor_intent
from obify.pipeline.stages.plan.story.retention_stage import _validate_retention_intent
from obify.pipeline.stages.plan.foundation.creative_brief_stage import AgentCreativeBriefStage
from obify.pipeline.runtime.cache import state_attrs_stage_cache_fingerprint
from obify.pipeline.contracts.state import PipelineState


class _CyclingAgent:
    role = "scene_writer"
    name = "creative-brief-writer"

    def __init__(self, results: list[AgentResult]):
        self.results = results
        self.inputs: list[AgentInput] = []

    def run(self, inputs: AgentInput) -> AgentResult:
        self.inputs.append(inputs)
        return self.results[min(len(self.inputs) - 1, len(self.results) - 1)]


def _brief():
    return build_agent_creative_brief(
        role="scene_writer",
        channel={"promise": "Make hidden costs understandable."},
        episode={"title": "The late-fee spiral", "tone": "calm but urgent"},
        strategy={"viewer_promise": "Trace every added charge."},
        episode_role_direction="Open on the overdue notice.",
        channel_role_direction="Use plain language.",
    )


def _result_with_application(brief, *, applied_ids: tuple[str, ...] | None = None):
    return AgentResult(
        intent={
            "segments": [
                {"text": "The first fee appears.", "visual_anchor": "An overdue notice."}
            ]
        },
        metadata={
            "creative_brief_application": {
                "brief_fingerprint": brief.fingerprint,
                "applied_directive_ids": list(applied_ids or brief.required_directive_ids),
                "decision_summary": "The hook and language follow the episode and channel direction.",
            }
        },
    )


def test_brief_authority_order_and_fingerprint_change() -> None:
    first = _brief()
    changed = build_agent_creative_brief(
        role="scene_writer",
        channel={"promise": "Make hidden costs understandable."},
        episode={"title": "The late-fee spiral", "tone": "wry and fast"},
        strategy={"viewer_promise": "Trace every added charge."},
        episode_role_direction="Open on the overdue notice.",
        channel_role_direction="Use plain language.",
    )

    ids = tuple(item.directive_id for item in first.directives)
    assert ids.index("STRATEGY_VIEWER_PROMISE") < ids.index("EPISODE_TITLE")
    assert ids.index("EPISODE_SCENE_WRITER_OVERRIDE") < ids.index("CHANNEL_PROMISE")
    assert ids.index("CHANNEL_PROMISE") < ids.index("CHANNEL_SCENE_WRITER_OVERRIDE")
    assert first.fingerprint != changed.fingerprint


def test_story_workflow_contract_precedes_conflicting_episode_direction() -> None:
    brief = build_agent_creative_brief(
        role="story_editor",
        episode={"title": "Afonso's letter", "target_duration_sec": 600},
        episode_role_direction="Build a five-turn pressure story.",
    )

    assert brief.directives[0].directive_id == "WORKFLOW_AUTHORITY"
    assert brief.directives[0].source == "fixed_workflow_contract"
    assert brief.directives[1].directive_id == "WORKFLOW_STORY_EDITOR_STRUCTURE"
    assert "at least 8 structured editorial beats" in brief.directives[1].text
    assert brief.directives[2].directive_id == "EPISODE_TITLE"
    assert brief.directives[-1].text == "Build a five-turn pressure story."


def test_structural_validators_reject_conflicting_short_story_shapes() -> None:
    short_editorial = {
        "beats": [
            {"summary": "A beat", "purpose": "introduce", "visual_anchor": "A letter"}
            for _ in range(5)
        ]
    }
    short_retention = {
        "core_question": "Why did this matter?",
        "opening_hook": "A sealed letter changes the room.",
        "viewer_implication": "The record changes what we assume.",
        "reveal_ladder": ["A clue"],
        "scene_beats": [
            {
                "role": "cold open",
                "viewer_question": "What happened?",
                "tension": "The answer is withheld.",
                "transition_hook": "Look closer.",
            }
            for _ in range(5)
        ],
    }

    with pytest.raises(AgentContractError, match="cannot reduce this workflow requirement"):
        _validate_story_editor_intent(short_editorial, minimum_beats=8)
    with pytest.raises(AgentContractError, match="cannot reduce this workflow requirement"):
        _validate_retention_intent(short_retention, minimum_beats=8)

    wrong_opening = {**short_retention, "scene_beats": short_retention["scene_beats"] + [short_retention["scene_beats"][0]] * 3}
    with pytest.raises(AgentContractError, match="first scene beat role must be hook or opening"):
        _validate_retention_intent(wrong_opening, minimum_beats=8)


def test_role_projections_are_distinct_and_intelligence_omits_episode() -> None:
    common = {
        "channel": {
            "promise": "Explain hidden costs.",
            "target_audience": "Working adults",
            "voice_principles": ("Plain language",),
            "visual_principles": ("Use receipts",),
            "packaging_principles": ("One concrete number",),
        },
        "episode": {"title": "Late fees", "input_direction": "Follow one household."},
        "strategy": {"viewer_promise": "Trace every charge."},
    }
    writer = build_agent_creative_brief(role="scene_writer", **common)
    visual = build_agent_creative_brief(role="visual_director", **common)
    market = build_agent_creative_brief(role="market_researcher", **common)

    assert "voice_principles" in writer.channel
    assert "visual_principles" in visual.channel
    assert "voice_principles" not in visual.channel
    assert visual.episode["input_direction"] == "Follow one household."
    assert market.episode == {}
    assert len({writer.fingerprint, visual.fingerprint, market.fingerprint}) == 3


def test_prompt_serializes_dataclasses_paths_enums_and_tuples_as_json(tmp_path: Path) -> None:
    prompt = prompt_for_input(
        AgentInput(
            role="scene_writer",
            task="Write.",
            context={
                "episode": EpisodePlan("ep", "A title"),
                "path": tmp_path / "input.md",
                "items": ("one", "two"),
            },
            creative_brief=_brief(),
        )
    )
    payload = json.loads(prompt)

    assert payload["creative_brief"]["episode"]["title"] == "The late-fee spiral"
    assert payload["context"]["episode"]["episode_id"] == "ep"
    assert payload["context"]["path"].endswith("input.md")
    assert payload["context"]["items"] == ["one", "two"]


def test_prompt_rejects_unsupported_data_before_provider_call() -> None:
    with pytest.raises(ModelProviderError, match="cannot be represented safely as JSON"):
        prompt_for_input(
            AgentInput(
                role="scene_writer",
                task="Write.",
                context={"unsupported": object()},
            )
        )


def test_prompt_keeps_long_source_material_once() -> None:
    source = "Long source material. " * 100
    payload = json.loads(
        prompt_for_input(
            AgentInput(
                role="scene_writer",
                task="Write.",
                context={
                    "prompt": source,
                    "episode": EpisodePlan("ep", "Title", source_prompt=source),
                    "settings": {"prompt": source},
                },
            )
        )
    )

    encoded_context = json.dumps(payload["context"], ensure_ascii=False)
    assert encoded_context.count(source) == 1


def test_valid_brief_alignment_uses_one_call() -> None:
    brief = _brief()
    primary = _CyclingAgent([_result_with_application(brief)])
    result = CompliantAgent(primary=primary, mode="deterministic").run(
        AgentInput(role="scene_writer", task="Write.", creative_brief=brief)
    )

    assert len(primary.inputs) == 1
    assert result.metadata["compliance_status"] == "instruction_compliant"


def test_provider_envelope_keeps_brief_application_out_of_business_intent() -> None:
    brief = _brief()
    raw = {
        "intent": {"segments": [{"text": "A line", "visual_anchor": "A receipt"}]},
        "brief_application": {
            "brief_fingerprint": brief.fingerprint,
            "applied_directive_ids": list(brief.required_directive_ids),
            "decision_summary": "The receipt drives the opening.",
        },
    }
    result = agent_result_from_response(
        raw,
        role="scene_writer",
        model="test-model",
        provider="test-provider",
    )
    schema = output_schema_for_input(
        AgentInput(role="scene_writer", task="Write.", creative_brief=brief)
    )

    assert "brief_application" not in result.intent
    assert result.metadata["creative_brief_fingerprint"] == brief.fingerprint
    assert schema is not None
    assert "brief_application" in schema["properties"]


def test_missing_alignment_repairs_once() -> None:
    brief = _brief()
    primary = _CyclingAgent([AgentResult(intent={"segments": []}), _result_with_application(brief)])
    result = CompliantAgent(primary=primary, mode="deterministic").run(
        AgentInput(role="scene_writer", task="Write.", creative_brief=brief)
    )

    assert len(primary.inputs) == 2
    assert result.metadata["compliance_repair_attempted"] is True
    assert result.metadata["compliance_selected_candidate"] == "repair"


@pytest.mark.parametrize("policy", ["warn", "block"])
def test_unresolved_alignment_follows_fallback_policy(policy: str) -> None:
    brief = _brief()
    primary = _CyclingAgent([AgentResult(intent={"segments": []})])
    inputs = AgentInput(
        role="scene_writer",
        task="Write.",
        context={"settings": {"agents": {"fallback_policy": policy}}},
        creative_brief=brief,
    )

    if policy == "block":
        with pytest.raises(AgentContractError, match="failed creative brief alignment"):
            CompliantAgent(primary=primary, mode="deterministic").run(inputs)
    else:
        result = CompliantAgent(primary=primary, mode="deterministic").run(inputs)
        assert result.has_errors
        assert result.messages[-1].code == "creative_brief_alignment_failed"
    assert len(primary.inputs) == 2


def test_unknown_and_omitted_directive_ids_are_rejected() -> None:
    brief = _brief()
    invalid = _result_with_application(brief, applied_ids=("UNKNOWN_DIRECTIVE",))
    primary = _CyclingAgent([invalid])
    result = CompliantAgent(primary=primary, mode="deterministic").run(
        AgentInput(
            role="scene_writer",
            task="Write.",
            context={"settings": {"agents": {"fallback_policy": "warn"}}},
            creative_brief=brief,
        )
    )

    violations = result.metadata["compliance_violations"]
    assert result.has_errors
    assert any(item["requirement_id"] == "BRIEF-DIRECTIVES" for item in violations)


def test_stage_persists_brief_and_uses_short_reference_for_long_input(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path,
        episode_id="episode",
        settings={"title": "Long source", "prompt": "x" * 2_000},
    )
    context.ensure_structure()

    state = AgentCreativeBriefStage().run(context, PipelineState())
    brief = creative_brief_for_role(context, state, "producer")

    assert context.cache.plan_artifact("agent-creative-brief").exists()
    assert "input_direction" not in brief.episode
    assert brief.episode["input_reference"].endswith("context.settings.prompt.")
    assert brief.provenance["episode_input"]["character_count"] == 2_000


def test_pipeline_brief_preserves_channel_and_episode_override_authority(
    tmp_path: Path,
) -> None:
    context = PipelineContext(
        project_root=tmp_path,
        episode_id="episode",
        settings={
            "title": "A title",
            "prompt": "A video input",
            "_creative_prompt_sources": {
                "channel_role_overrides": {"scene_writer": "Use dry wit."},
                "episode_role_overrides": {"scene_writer": "Open with the receipt."},
            },
        },
    )
    brief = creative_brief_for_role(context, PipelineState(), "scene_writer")
    ids = tuple(item.directive_id for item in brief.directives)

    assert ids.index("EPISODE_SCENE_WRITER_OVERRIDE") < ids.index(
        "CHANNEL_SCENE_WRITER_OVERRIDE"
    )
    assert next(
        item.text
        for item in brief.directives
        if item.directive_id == "EPISODE_SCENE_WRITER_OVERRIDE"
    ) == "Open with the receipt."


def test_creative_brief_fingerprint_invalidates_stage_cache(tmp_path: Path) -> None:
    first_context = PipelineContext(
        project_root=tmp_path,
        episode_id="episode",
        settings={"title": "A title", "prompt": "First direction"},
    )
    second_context = PipelineContext(
        project_root=tmp_path,
        episode_id="episode",
        settings={"title": "A title", "prompt": "Second direction"},
    )
    first_state = AgentCreativeBriefStage().run(first_context, PipelineState())
    second_state = AgentCreativeBriefStage().run(second_context, PipelineState())

    first = state_attrs_stage_cache_fingerprint(
        first_context,
        first_state,
        stage_name="script",
        input_attrs=(),
    )
    second = state_attrs_stage_cache_fingerprint(
        second_context,
        second_state,
        stage_name="script",
        input_attrs=(),
    )

    assert first != second
