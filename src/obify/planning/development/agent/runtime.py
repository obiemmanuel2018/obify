from __future__ import annotations

from typing import Any

from obify.planning.development.agent.prompts import system_prompt


class StoryDevelopmentAgentError(RuntimeError):
    pass


def build_story_development_agent(model: Any) -> Any:
    try:
        from langchain.agents import create_agent
    except ImportError as exc:
        raise StoryDevelopmentAgentError(
            "LangChain create_agent is required for script development; install langchain>=1.0"
        ) from exc
    agent = create_agent(
        model=model,
        tools=[],
        system_prompt=system_prompt(),
    )
    return AgentRuntime(agent)


class AgentRuntime:
    def __init__(self, agent: Any):
        self.agent = agent

    def invoke(self, agent_input: dict[str, Any]) -> Any:
        return self.agent.invoke({"messages": agent_input["messages"]})
