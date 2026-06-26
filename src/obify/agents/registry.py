from __future__ import annotations

from dataclasses import dataclass

from obify.agents.base import AgentInput, AgentResult, AgentRole, CreativeAgent


@dataclass(frozen=True)
class AgentRegistry:
    """Immutable lookup for v2 creative agents by role."""

    agents: dict[AgentRole, CreativeAgent]

    def get(self, role: AgentRole) -> CreativeAgent | None:
        return self.agents.get(role)

    def require(self, role: AgentRole) -> CreativeAgent:
        agent = self.get(role)
        if agent is None:
            raise ValueError(f"No agent registered for role: {role}")
        return agent

    def run(self, inputs: AgentInput) -> AgentResult:
        return self.require(inputs.role).run(inputs)

    def with_agent(self, agent: CreativeAgent) -> "AgentRegistry":
        return AgentRegistry(agents={**self.agents, agent.role: agent})
