from __future__ import annotations

from obify.agents.structured_outputs import OpportunityStrategistAgentOutput, output_model_for_role
from obify.app.cli.commands import _agent_model_for_role


def test_opportunity_strategist_uses_planning_model_and_supports_override() -> None:
    provider, model = _agent_model_for_role(
        "opportunity_strategist",
        {},
        {
            "planning": {"model": "gpt-planning"},
            "model_roles": {
                "opportunity_strategist": {
                    "model": "anthropic:claude-sonnet-4-6",
                }
            },
        },
        default_provider="openai",
    )

    assert provider == "anthropic"
    assert model == "claude-sonnet-4-6"
    assert output_model_for_role("opportunity_strategist") is OpportunityStrategistAgentOutput
