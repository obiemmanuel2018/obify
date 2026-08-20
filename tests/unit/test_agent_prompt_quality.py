from pathlib import Path
import re
from typing import get_args

import pytest

from obify.agents.base import AgentRole
from obify.agents.providers.role_agent import instructions_for_role


PROMPT_ROOT = Path("src/obify/agents/prompts")
ACTIVE_ROLES = tuple(get_args(AgentRole))


def test_every_model_backed_role_has_a_prompt() -> None:
    prompt_roles = {path.stem for path in PROMPT_ROOT.glob("*.md")}

    assert prompt_roles == set(ACTIVE_ROLES)


@pytest.mark.parametrize("role", ACTIVE_ROLES)
def test_role_prompt_has_professional_decision_framework(role: AgentRole) -> None:
    prompt = (PROMPT_ROOT / f"{role}.md").read_text(encoding="utf-8")

    assert prompt.startswith("# ")
    assert "## Professional Mandate" in prompt
    assert "## Operating Method" in prompt
    assert re.search(r"^## .+ Standard$", prompt, flags=re.MULTILINE)
    assert "## Boundaries" in prompt
    assert "## Final Check" in prompt
    assert len(prompt.split()) >= 175


@pytest.mark.parametrize("role", ACTIVE_ROLES)
def test_runtime_instructions_include_the_complete_role_prompt(role: AgentRole) -> None:
    prompt = (PROMPT_ROOT / f"{role}.md").read_text(encoding="utf-8").strip()
    instructions = instructions_for_role(role)

    assert prompt in instructions
    assert "Authority order:" in instructions
    assert "Operating contract:" in instructions
