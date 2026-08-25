from __future__ import annotations

from typing import Any

from obify.agents import AgentInput
from obify.agents.providers.role_agent import prompt_for_input
from obify.agents.structured_outputs import (
    VisualDirectorClipAgentOutput,
    VisualDirectorSceneStoryboardAgentOutput,
    output_model_for_input,
    output_model_for_role,
)


_MAX_OPTIONAL_PROPERTIES = 25
_MAX_UNION_NODES = 16


def test_provider_structured_outputs_stay_within_anthropic_complexity_budget() -> None:
    models = {
        role: output_model_for_role(role)
        for role in (
            "niche_strategist",
            "market_researcher",
            "opportunity_strategist",
            "producer",
            "retention_director",
            "story_editor",
            "scene_writer",
            "voice_director",
            "visual_director",
            "sound_director",
            "quality_reviewer",
            "publisher",
        )
    }
    models.update(
        {
            "visual_director_scene": output_model_for_input(
                AgentInput(
                    role="visual_director",
                    task="Direct a scene batch.",
                    context={"clips": ()},
                )
            ),
            "niche_evidence_review": output_model_for_input(
                AgentInput(
                    role="niche_strategist",
                    task="Review evidence.",
                    context={"stage": "evidence_review"},
                )
            ),
            "motion_depthflow": output_model_for_input(
                AgentInput(
                    role="motion_director",
                    task="Direct motion.",
                    context={"provider": "depthflow"},
                )
            ),
            "motion_fal": output_model_for_input(
                AgentInput(
                    role="motion_director",
                    task="Direct motion.",
                    context={"provider": "fal"},
                )
            ),
        }
    )

    for name, model in models.items():
        assert model is not None, name
        optional_properties, union_nodes = _schema_complexity(model.model_json_schema())
        assert optional_properties <= _MAX_OPTIONAL_PROPERTIES, (
            name,
            optional_properties,
        )
        assert union_nodes <= _MAX_UNION_NODES, (name, union_nodes)


def test_provider_envelope_contains_intent_and_optional_brief_trace() -> None:
    for role in ("producer", "scene_writer", "visual_director", "sound_director"):
        model = output_model_for_role(role)
        assert model is not None
        schema = model.model_json_schema()
        assert set(schema["properties"]) == {"intent", "brief_application"}
        assert schema["required"] == ["intent"]


def test_visual_director_uses_distinct_clip_and_storyboard_schemas() -> None:
    clip_model = output_model_for_input(
        AgentInput(role="visual_director", task="Direct one clip.", context={})
    )
    storyboard_model = output_model_for_input(
        AgentInput(
            role="visual_director",
            task="Refine a scene storyboard.",
            context={"storyboard_task": True},
        )
    )

    assert clip_model is VisualDirectorClipAgentOutput
    assert storyboard_model is VisualDirectorSceneStoryboardAgentOutput
    assert "prompt" in clip_model.model_json_schema()["$defs"]["VisualDirectorClipIntentOutput"][
        "required"
    ]
    assert "scene_storyboard" in storyboard_model.model_json_schema()["$defs"][
        "VisualDirectorSceneStoryboardIntentOutput"
    ]["required"]


def test_prompt_advertises_business_intent_and_brief_trace() -> None:
    import json

    prompt = json.loads(prompt_for_input(AgentInput(role="scene_writer", task="Write the script.")))
    contract = prompt["response_contract"]
    assert set(contract) == {
        "intent",
        "brief_application",
        "role_contract",
        "contract_authority",
    }
    assert "business decision" in contract["intent"]
    assert "required when creative_brief is present" in contract["brief_application"]


def test_role_schemas_omit_pipeline_owned_and_no_op_fields() -> None:
    cases = (
        (
            output_model_for_role("scene_writer"),
            "SceneWriterSegmentOutput",
            {
                "segment_id",
                "scene_id",
                "estimated_duration_sec",
                "speaker",
                "music_note",
                "sfx_note",
                "timing_risk",
            },
        ),
        (
            output_model_for_role("voice_director"),
            "VoiceDirectorChunkOutput",
            {"delivery_intent", "tags_used", "pacing_note", "pronunciation_notes"},
        ),
        (
            output_model_for_role("visual_director"),
            "VisualDirectorIntentOutput",
            {
                "clip_directions",
                "negative_prompt",
                "composition_notes",
                "continuity_notes",
                "generation_priority",
                "provider_model",
            },
        ),
        (
            output_model_for_role("publisher"),
            "PublisherIntentOutput",
            {"packaging_rationale", "warnings"},
        ),
        (
            output_model_for_role("market_researcher"),
            "MarketResearcherIntentOutput",
            {"unclustered_record_ids"},
        ),
    )
    for model, definition, removed in cases:
        assert model is not None
        properties = set(model.model_json_schema()["$defs"][definition]["properties"])
        assert properties.isdisjoint(removed), (definition, properties & removed)


def _schema_complexity(schema: dict[str, Any]) -> tuple[int, int]:
    optional_properties = 0
    union_nodes = 0
    pending: list[object] = [schema]
    while pending:
        node = pending.pop()
        if isinstance(node, dict):
            properties = node.get("properties")
            if isinstance(properties, dict):
                optional_properties += len(set(properties) - set(node.get("required") or ()))
            union_nodes += int("anyOf" in node) + int("oneOf" in node)
            pending.extend(node.values())
        elif isinstance(node, list):
            pending.extend(node)
    return optional_properties, union_nodes
