from __future__ import annotations

from obify.agents.structured_outputs import MarketResearcherAgentOutput, output_model_for_role
from obify.app.cli.commands import _agent_model_for_role


def test_market_researcher_role_override_can_select_anthropic_independently() -> None:
    provider, model = _agent_model_for_role(
        "market_researcher",
        {},
        {
            "planning": {"model": "gpt-5.5"},
            "model_roles": {
                "market_researcher": {
                    "model": "anthropic:claude-sonnet-4-5",
                }
            },
        },
        default_provider="openai",
    )

    assert (provider, model) == ("anthropic", "claude-sonnet-4-5")
    assert output_model_for_role("market_researcher") is MarketResearcherAgentOutput
