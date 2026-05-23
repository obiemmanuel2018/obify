from pathlib import Path

from click.testing import CliRunner

from obify.cli.main import cli
from obify.planning.development import (
    LangChainStoryDevelopmentAgent,
    StoryDevelopmentAgentError,
    build_story_development_messages,
    develop_story,
    parse_story_file,
    render_developed_script,
)
from obify.planning.development.agent.validator import validate_developed_script
from obify.planning.development.models import DevelopedScene, DevelopedScript
from obify.planning.script import parse_script, validate_script
from obify.core.settings import (
    DevelopmentBudgetSettings,
    DevelopmentBudgetsSettings,
    DevelopmentSettings,
    PlanningSettings,
)


class _FakeStoryDevelopmentAgent:
    def __init__(self, settings):
        self.settings = settings

    def develop(self, request):
        return develop_story(request)


def _stub_story_development_agent(monkeypatch):
    monkeypatch.setattr(
        "obify.planning.development.LangChainStoryDevelopmentAgent",
        _FakeStoryDevelopmentAgent,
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
        self.inputs = []

    def invoke(self, agent_input):
        self.inputs.append(agent_input)
        return {"output": self.contents.pop(0)}


def _valid_development_json() -> str:
    return """
{
  "title": "The Gate",
  "frontmatter": {
    "tone": "reflective",
    "visual_style": "cinematic biblical realism"
  },
  "notes": ["Review before generation."],
  "scenes": [
    {
      "id": "scene-01",
      "title": "At The Gate",
      "duration": "10s",
      "characters": ["widow"],
      "voiceover": "At the gate, the whole story narrowed into one choice.",
      "visual": "A widow at an ancient city gate, cinematic biblical realism.",
      "motion": "Subtle push-in toward the widow.",
      "music": "Quiet reflective strings.",
      "sfx": "Soft wind and distant street tone.",
      "production_priority": {
        "motion": 7,
        "music": 8,
        "sfx": 6,
        "reason": "Opening hook and primary character introduction."
      }
    }
  ]
}
"""


def test_parse_story_file_reads_frontmatter(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text(
        """---
title: The Hidden Witness
target_duration: 6m
tone: reflective
visual_style: ancient documentary realism
constraints:
  - keep visuals reverent
---

# Ignored Body Title

The witness stood quietly in the courtyard.
""",
        encoding="utf-8",
    )

    request = parse_story_file(story)

    assert request.title == "The Hidden Witness"
    assert request.target_duration == "6m"
    assert request.tone == "reflective"
    assert request.visual_style == "ancient documentary realism"
    assert request.constraints == ("keep visuals reverent",)
    assert "Ignored Body Title" not in request.body


def test_develop_story_renders_valid_obify_script(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text(
        """---
title: Widow of Zarephath
visual_style: cinematic biblical realism
---

The city was hungry, and the widow had almost nothing left. She gathered sticks near the gate.

Then a prophet asked for bread before her last meal. Her quiet choice became the hinge of the story.
""",
        encoding="utf-8",
    )

    request = parse_story_file(story)
    developed = develop_story(request)
    rendered = render_developed_script(developed)
    document = parse_script(rendered)
    issues = validate_script(document)

    assert document.title == "Widow of Zarephath"
    assert len(document.scenes) >= 2
    assert all(scene.voiceover.strip() for scene in document.scenes)
    assert all(scene.visual for scene in document.scenes)
    assert not [issue for issue in issues if issue.level == "error"]


def test_develop_story_respects_motion_music_sfx_budgets(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text(
        """---
title: Budgeted Story
---

A door opened in the wind. The city waited.

Fire moved in the courtyard. Water ran beside the stone.

Night came over the gate. The crowd fell silent.
""",
        encoding="utf-8",
    )
    request = parse_story_file(story)
    settings = PlanningSettings(
        development=DevelopmentSettings(
            budgets=DevelopmentBudgetsSettings(
                motion_scenes=DevelopmentBudgetSettings(count=1, strategy="highest_impact"),
                music_tracks=DevelopmentBudgetSettings(count=1, strategy="reusable_beds"),
                sfx_cues=DevelopmentBudgetSettings(count=2, strategy="story_beats_only"),
            )
        )
    )

    developed = develop_story(request, settings=settings)

    assert sum(1 for scene in developed.scenes if scene.motion) <= 1
    assert sum(1 for scene in developed.scenes if scene.music) <= 1
    assert sum(1 for scene in developed.scenes if scene.sfx) <= 2


def test_script_develop_command_writes_script(tmp_path: Path, monkeypatch):
    _stub_story_development_agent(monkeypatch)
    story = tmp_path / "story.md"
    story.write_text(
        """---
title: The Gate
---

    At the gate, the whole story narrowed into one choice. A woman held the last pieces of what she had.
""",
        encoding="utf-8",
    )
    settings = tmp_path / "settings.yaml"
    settings.write_text(
        "planning:\n"
        "  provider: openai\n"
        "  model: gpt-4o-mini\n",
        encoding="utf-8",
    )

    runner = CliRunner()
    result = runner.invoke(cli, ["--settings", str(settings), "script", "develop", str(story)])

    assert result.exit_code == 0, result.output
    assert "Developed script: The Gate" in result.output
    script = tmp_path / "script.md"
    assert script.exists()
    document = parse_script(script.read_text(encoding="utf-8"))
    assert document.title == "The Gate"
    assert document.frontmatter["generated_by"] == "openai:gpt-4o-mini"
    assert len(document.scenes) == 1


def test_script_develop_command_accepts_episode_slug_from_content_root(tmp_path: Path, monkeypatch):
    _stub_story_development_agent(monkeypatch)
    content_root = tmp_path / "content"
    video = content_root / "channels" / "the-footnoted" / "videos" / "episode-04"
    video.mkdir(parents=True)
    (video / "story.md").write_text(
        """---
title: Episode Four
---

The woman stood at the gate with two sticks and one final decision.
""",
        encoding="utf-8",
    )
    settings = tmp_path / "obify.settings.yaml"
    settings.write_text(f"content_root: {content_root.as_posix()}\n", encoding="utf-8")

    runner = CliRunner()
    result = runner.invoke(
        cli,
        [
            "--settings",
            str(settings),
            "script",
            "develop",
            "episode-04",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "Developed script: Episode Four" in result.output
    script = video / "script.md"
    assert script.exists()
    document = parse_script(script.read_text(encoding="utf-8"))
    assert document.title == "Episode Four"


def test_script_develop_command_accepts_episode_directory(tmp_path: Path, monkeypatch):
    _stub_story_development_agent(monkeypatch)
    video = tmp_path / "episode-04"
    video.mkdir()
    (video / "story.md").write_text(
        """---
title: Episode Directory
---

The story waited inside an episode folder.
""",
        encoding="utf-8",
    )

    runner = CliRunner()
    result = runner.invoke(
        cli,
        ["script", "develop", str(video)],
    )

    assert result.exit_code == 0, result.output
    assert "Developed script: Episode Directory" in result.output
    assert (video / "script.md").exists()


def test_script_develop_command_replaces_existing_script(tmp_path: Path, monkeypatch):
    _stub_story_development_agent(monkeypatch)
    story = tmp_path / "story.md"
    story.write_text(
        """---
title: Replacement
---

A short story that should replace the old script.
""",
        encoding="utf-8",
    )
    script = tmp_path / "script.md"
    script.write_text("existing", encoding="utf-8")

    runner = CliRunner()
    result = runner.invoke(
        cli,
        ["script", "develop", str(story)],
    )

    assert result.exit_code == 0, result.output
    assert "wrote:" in result.output
    assert "Replacement" in script.read_text(encoding="utf-8")


def test_script_smoke_writes_example_script():
    runner = CliRunner()
    with runner.isolated_filesystem():
        example = Path("examples/story-development-video")
        example.mkdir(parents=True)
        (example / "story.md").write_text(
            """---
title: Smoke Story
---

The lamp was lit at the door. A tired courier stopped beside it.
""",
            encoding="utf-8",
        )

        result = runner.invoke(cli, ["script", "smoke"])

        assert result.exit_code == 0, result.output
        assert "Script smoke:" in result.output
        assert "story.md" in result.output
        assert "OK: script smoke passed" in result.output
        script = example / "script.md"
        assert script.exists()
        document = parse_script(script.read_text(encoding="utf-8"))
        assert document.title == "Smoke Story"
        assert document.scenes


def test_story_development_agent_creates_developed_script(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("At the gate, the whole story narrowed into one choice.", encoding="utf-8")
    request = parse_story_file(story)
    runtime = _FakeAgent(_valid_development_json())
    agent = LangChainStoryDevelopmentAgent(
        PlanningSettings(provider="openai", model="test-model"),
        agent=runtime,
    )

    developed = agent.develop(request)
    rendered = render_developed_script(developed)
    document = parse_script(rendered)

    assert developed.frontmatter["development_method"] == "intelligent"
    assert developed.frontmatter["development_model"] == "test-model"
    assert developed.frontmatter["generated_by"] == "openai:test-model"
    assert developed.scenes[0].characters == ("widow",)
    assert developed.scenes[0].production_priority.motion == 7
    assert developed.scenes[0].production_priority.music == 8
    assert developed.scenes[0].production_priority.sfx == 6
    assert developed.scenes[0].production_priority.reason == "Opening hook and primary character introduction."
    assert document.frontmatter["generated_by"] == "openai:test-model"
    assert document.scenes[0].visual.startswith("A widow")
    assert "messages" in runtime.input
    assert (tmp_path / "cache" / "development" / "development.raw.json").exists()


def test_story_development_agent_repairs_invalid_json(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("At the gate, the whole story narrowed into one choice.", encoding="utf-8")
    request = parse_story_file(story)
    runtime = _SequenceAgent(["not json", _valid_development_json()])
    agent = LangChainStoryDevelopmentAgent(
        PlanningSettings(max_repair_attempts=1),
        agent=runtime,
    )

    developed = agent.develop(request)

    assert developed.title == "The Gate"
    assert len(runtime.inputs) == 2
    assert "Repair the previous Obify script development response" in runtime.inputs[1]["input"]


def test_story_development_agent_repairs_invalid_rendered_script(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("At the gate, the whole story narrowed into one choice.", encoding="utf-8")
    request = parse_story_file(story)
    invalid_rendered_script_json = """
{
  "title": "The Gate",
  "scenes": [
    {
      "id": "scene-01",
      "title": "At The Gate",
      "duration": "10s",
      "voiceover": "At the gate, the choice arrived.\\n\\n## Scene 99: Broken",
      "visual": "A widow at an ancient city gate."
    }
  ]
}
"""
    runtime = _SequenceAgent([invalid_rendered_script_json, _valid_development_json()])
    agent = LangChainStoryDevelopmentAgent(
        PlanningSettings(max_repair_attempts=1),
        agent=runtime,
    )

    developed = agent.develop(request)

    assert developed.title == "The Gate"
    assert len(runtime.inputs) == 2
    assert "rendered script validation error" in runtime.inputs[1]["input"]
    assert "Do not include markdown headings inside field values" in runtime.inputs[1]["input"]


def test_story_development_agent_prunes_optional_fields_over_max_budget(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("At the gate, the whole story narrowed into one choice.", encoding="utf-8")
    request = parse_story_file(story)
    over_budget_json = """
{
  "title": "The Gate",
  "scenes": [
    {
      "id": "scene-01",
      "title": "Plain Setup",
      "voiceover": "The road was quiet.",
      "visual": "A quiet road outside the city.",
      "music": "Music one.",
      "sfx": "SFX one.",
      "production_priority": {
        "music": 2,
        "sfx": 2,
        "reason": "Low-impact setup."
      }
    },
    {
      "id": "scene-02",
      "title": "The Last Choice",
      "voiceover": "The widow faced the last choice before the miracle.",
      "visual": "A starving widow holding a jar of oil and bread.",
      "music": "Intimate music for the emotional turning point.",
      "sfx": "Clay jar, oil, and fire ambience.",
      "production_priority": {
        "music": 9,
        "sfx": 8,
        "reason": "Central emotional choice."
      }
    },
    {
      "id": "scene-03",
      "title": "Final Revelation",
      "voiceover": "The final reveal landed with quiet hope.",
      "visual": "The miracle payoff at dawn.",
      "music": "Reflective resolve for the ending payoff.",
      "sfx": "Soft silence, wind, and dawn room tone.",
      "production_priority": {
        "music": 10,
        "sfx": 9,
        "reason": "Final reveal and payoff."
      }
    }
  ]
}
"""
    settings = PlanningSettings(
        max_repair_attempts=0,
        development=DevelopmentSettings(
            budgets=DevelopmentBudgetsSettings(
                music_tracks=DevelopmentBudgetSettings(count=2),
                sfx_cues=DevelopmentBudgetSettings(count=2),
            )
        ),
    )
    agent = LangChainStoryDevelopmentAgent(settings, agent=_FakeAgent(over_budget_json))

    developed = agent.develop(request)

    assert sum(1 for scene in developed.scenes if scene.music) == 2
    assert sum(1 for scene in developed.scenes if scene.sfx) == 2
    assert developed.scenes[0].music is None
    assert developed.scenes[0].sfx is None
    assert developed.scenes[1].music
    assert developed.scenes[1].sfx
    assert developed.scenes[2].music
    assert developed.scenes[2].sfx


def test_story_development_agent_rejects_invalid_schema(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("At the gate, the whole story narrowed into one choice.", encoding="utf-8")
    request = parse_story_file(story)
    agent = LangChainStoryDevelopmentAgent(
        PlanningSettings(max_repair_attempts=0),
        agent=_FakeAgent('{"title": "Bad", "scenes": []}'),
    )

    try:
        agent.develop(request)
    except StoryDevelopmentAgentError as exc:
        assert "invalid JSON" in str(exc)
    else:
        raise AssertionError("expected StoryDevelopmentAgentError")


def test_story_development_messages_include_schema(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: Test\n---\n\nStory body.", encoding="utf-8")
    request = parse_story_file(story)

    messages = build_story_development_messages(request)

    assert "story development agent" in messages[0][1]
    assert "executive producer" in messages[0][1]
    assert "Do not merely summarize" in messages[0][1]
    assert '"expected_schema"' in messages[1][1]
    assert '"creative_direction"' in messages[1][1]
    assert '"production_budgets"' in messages[1][1]
    assert "rank the scenes by story impact" in messages[1][1]
    assert '"selection_priority"' in messages[1][1]
    assert '"production_priority"' in messages[1][1]
    assert "Story body." in messages[1][1]


def test_validate_developed_script_enforces_exact_budget():
    script = DevelopedScript(
        title="Budget",
        scenes=(
            DevelopedScene(
                id="scene-01",
                title="One",
                voiceover="One.",
                visual="Visual one.",
                motion="Move.",
            ),
            DevelopedScene(
                id="scene-02",
                title="Two",
                voiceover="Two.",
                visual="Visual two.",
            ),
        ),
    )
    settings = PlanningSettings(
        development=DevelopmentSettings(
            budgets=DevelopmentBudgetsSettings(
                motion_scenes=DevelopmentBudgetSettings(mode="exact", count=2),
            )
        )
    )

    errors = validate_developed_script(script, settings=settings)

    assert "budget mismatch for motion_scenes: expected exactly 2, got 1" in errors
