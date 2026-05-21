import json
from pathlib import Path

import pytest
import yaml

from obify.core.settings import PlanningSettings
from obify.planning import (
    IntelligenceAgentError,
    IntelligentPlanner,
    LangChainIntelligenceAgent,
    build_planning_context,
    build_production_plan,
    build_planning_messages,
    build_planning_tools,
    check_intelligent_planning_readiness,
)


class _FakeAgent:
    def __init__(self, content: str):
        self.content = content
        self.input = None

    def invoke(self, agent_input):
        self.input = agent_input
        return {"output": self.content}


class _SequenceAgent:
    def __init__(self, contents: list[str]):
        self.contents = list(contents)
        self.inputs: list[dict] = []

    def invoke(self, agent_input):
        self.inputs.append(agent_input)
        return {"output": self.contents.pop(0)}


def _write_project(video: Path) -> None:
    channel = video.parents[1]
    channel.mkdir(parents=True, exist_ok=True)
    (channel / "channel.yaml").write_text(
        yaml.safe_dump(
            {
                "defaults": {
                    "generation": {
                        "defaults": {
                            "voiceover": {"provider": "elevenlabs"},
                            "stills": {"provider": "fal"},
                            "motion": {
                                "provider": "fal",
                                "model": "fal-ai/kling-video/v2.1/master/image-to-video",
                            },
                        },
                    },
                },
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    video.mkdir(parents=True, exist_ok=True)
    (video / "script.md").write_text(
        """---
title: Test Episode
---

## Scene 01: Opening
duration: 12s

Voiceover:
Hello from the script.

Visual:
A quiet room.
""",
        encoding="utf-8",
    )


def _valid_llm_json() -> str:
    return """
{
  "title": "Directed Test Episode",
  "slug": "directed-test-episode",
  "production_style": "restrained cinematic realism",
  "characters": [
    {
      "id": "shiphrah",
      "name": "Shiphrah",
      "role": "midwife",
      "description": "Calm, resolute Hebrew midwife.",
      "visual_traits": {"wardrobe": "earth-toned linen"},
      "reference_prompt": "Character reference portrait of Shiphrah.",
      "lock_strength": "high"
    }
  ],
  "scenes": [
    {
      "id": "scene-01",
      "title": "Opening",
      "duration": "12s",
      "characters": ["shiphrah"],
      "voiceover": {"text": "Hello from the script."},
      "still": {"prompt": "A quiet room, cinematic soft light."},
      "motion": {"prompt": "Slow dolly toward the doorway."}
    }
  ]
}
"""


def test_langchain_intelligent_planner_uses_agent_output(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    context = build_planning_context(video)
    runtime = _FakeAgent(_valid_llm_json())
    planning_agent = LangChainIntelligenceAgent(
        PlanningSettings(provider="openai", model="test-model"),
        agent=runtime,
    )

    plan = IntelligentPlanner(agent=planning_agent).plan(context)

    assert plan.title == "Directed Test Episode"
    assert plan.metadata["planner_mode"] == "intelligent"
    assert plan.metadata["planner_provider"] == "openai"
    assert plan.metadata["planner_model"] == "test-model"
    assert plan.scenes[0].characters == ("shiphrah",)
    assert plan.scenes[0].motion.prompt == "Slow dolly toward the doorway."
    assert "messages" in runtime.input
    assert "input" in runtime.input
    registry_path = video / "inputs" / "references" / "characters.yaml"
    assert registry_path.exists()
    registry = yaml.safe_load(registry_path.read_text(encoding="utf-8"))
    assert registry["characters"][0]["id"] == "shiphrah"
    assert registry["characters"][0]["approved"] is False


def test_planning_agent_rejects_invalid_json(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    context = build_planning_context(video)
    agent = LangChainIntelligenceAgent(PlanningSettings(), agent=_FakeAgent("not json"))

    with pytest.raises(IntelligenceAgentError, match="invalid JSON"):
        agent.create_result(context)


def test_planning_agent_repairs_invalid_json_and_writes_diagnostics(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    context = build_planning_context(video)
    runtime = _SequenceAgent(["not json", _valid_llm_json()])
    agent = LangChainIntelligenceAgent(
        PlanningSettings(max_repair_attempts=1),
        agent=runtime,
    )

    result = agent.create_result(context)

    assert result.title == "Directed Test Episode"
    assert len(runtime.inputs) == 2
    assert "Repair the previous production intelligence response" in runtime.inputs[1]["input"]

    planning_cache = video / "cache" / "planning"
    input_payload = json.loads((planning_cache / "intelligence.input.json").read_text(encoding="utf-8"))
    raw_payload = json.loads((planning_cache / "intelligence.raw.json").read_text(encoding="utf-8"))
    assert input_payload["settings"]["api_key_env"] == "OPENAI_API_KEY"
    assert "test-secret" not in json.dumps(input_payload)
    assert [attempt["status"] for attempt in raw_payload["attempts"]] == ["invalid_json", "ok"]


def test_planning_agent_repairs_validation_errors(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    context = build_planning_context(video)
    invalid = _valid_llm_json().replace('"voiceover": {"text": "Hello from the script."}', '"voiceover": {"text": ""}')
    runtime = _SequenceAgent([invalid, _valid_llm_json()])
    agent = LangChainIntelligenceAgent(
        PlanningSettings(max_repair_attempts=1),
        agent=runtime,
    )

    result = agent.create_result(context)

    assert result.scenes[0].voiceover.text == "Hello from the script."
    assert len(runtime.inputs) == 2
    assert "voiceover text is required" in runtime.inputs[1]["input"]


def test_build_production_plan_falls_back_to_deterministic_when_configured(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)

    plan = build_production_plan(
        video,
        planner="intelligent",
        planning_settings=PlanningSettings(
            planner="intelligent",
            fallback="deterministic",
            api_key_env="MISSING_OBIFY_TEST_KEY",
        ),
    )

    assert plan.metadata["planner_mode"] == "deterministic"
    assert plan.metadata["requested_planner"] == "intelligent"
    assert "MISSING_OBIFY_TEST_KEY" in plan.metadata["fallback_reason"]


def test_build_production_plan_fails_when_intelligent_fallback_disabled(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)

    with pytest.raises(Exception, match="MISSING_OBIFY_TEST_KEY"):
        build_production_plan(
            video,
            planner="intelligent",
            planning_settings=PlanningSettings(
                planner="intelligent",
                fallback="fail",
                api_key_env="MISSING_OBIFY_TEST_KEY",
            ),
        )


def test_build_planning_messages_preserve_scene_ids(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    context = build_planning_context(video)

    messages = build_planning_messages(context)

    assert "Preserve every scene id exactly" in messages[0][1]
    assert '"id": "scene-01"' in messages[1][1]


def test_build_planning_tools_expose_agent_context(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    context = build_planning_context(video)

    tools = build_planning_tools(context)

    names = {tool.name for tool in tools}
    assert names == {"get_script_context", "get_project_defaults", "get_output_schema"}
    script_tool = next(tool for tool in tools if tool.name == "get_script_context")
    assert '"id": "scene-01"' in script_tool.invoke({})


def test_build_production_plan_falls_back_when_create_agent_is_missing(
    monkeypatch,
    tmp_path: Path,
):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    monkeypatch.setenv("OBIFY_TEST_OPENAI_KEY", "test-key")

    plan = build_production_plan(
        video,
        planner="intelligent",
        planning_settings=PlanningSettings(
            planner="intelligent",
            fallback="deterministic",
            api_key_env="OBIFY_TEST_OPENAI_KEY",
        ),
    )

    assert plan.metadata["planner_mode"] == "deterministic"
    assert "create_agent" in plan.metadata["fallback_reason"]


def test_intelligent_planning_readiness_reports_missing_key(monkeypatch):
    monkeypatch.delenv("MISSING_OBIFY_TEST_KEY", raising=False)

    issues = check_intelligent_planning_readiness(
        PlanningSettings(api_key_env="MISSING_OBIFY_TEST_KEY")
    )

    assert any("MISSING_OBIFY_TEST_KEY" in issue.message for issue in issues)
