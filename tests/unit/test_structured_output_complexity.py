from __future__ import annotations

from typing import Any

from obify.agents import AgentInput
from obify.agents.providers.role_agent import prompt_for_input
from obify.agents.structured_outputs import output_model_for_input, output_model_for_role


_MAX_OPTIONAL_PROPERTIES = 24
_MAX_UNION_NODES = 16


def test_provider_structured_outputs_stay_within_anthropic_complexity_budget() -> None:
    models = {
        role: output_model_for_role(role)
        for role in (
            "niche_strategist",
            "market_researcher",
            "opportunity_strategist",
            "plan_director",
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
            "visual_quality_review": output_model_for_input(
                AgentInput(
                    role="quality_reviewer",
                    task="Review visual.",
                    context={"asset_id": "asset-001"},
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


def test_provider_envelope_contains_only_intent() -> None:
    for role in ("plan_director", "scene_writer", "visual_director", "sound_director"):
        model = output_model_for_role(role)
        assert model is not None
        schema = model.model_json_schema()
        assert set(schema["properties"]) == {"intent"}
        assert schema["required"] == ["intent"]


def test_retired_creative_director_has_no_provider_schema() -> None:
    assert output_model_for_role("creative_director") is None


def test_prompt_does_not_advertise_removed_envelope_fields() -> None:
    import json

    prompt = json.loads(
        prompt_for_input(AgentInput(role="scene_writer", task="Write the script."))
    )
    contract = prompt["response_contract"]
    assert set(contract) == {"intent", "role_contract", "contract_authority"}
    assert "only top-level response field" in contract["intent"]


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
            "VisualDirectorClipDirectionOutput",
            {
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
