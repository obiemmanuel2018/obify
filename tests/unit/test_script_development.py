import json
import sys
import types
from dataclasses import replace
from pathlib import Path

import pytest
from click.testing import CliRunner

from obify.cli.main import cli
from obify.planning.development import (
    StoryDevelopmentService,
    StoryDevelopmentAgentError,
    develop_story,
    parse_story_file,
    render_developed_script,
)
from obify.planning.development.agents import STAGE_PROMPTS, build_stage_agent_input
from obify.planning.development.agents.base import RoleAgentError, validate_role_response_size
from obify.planning.development.agents.producer.run import run as run_producer
from obify.planning.development.agents.scene_writer.run import run as run_scene_writer
from obify.planning.development.agents.sound_music_designer.run import run as run_sound_music_designer
from obify.planning.development.agents.story_editor.run import run as run_story_editor
from obify.planning.development.agents.visual_director.run import (
    PROVIDER_POLICY_GUIDELINES,
    run as run_visual_director,
)
from obify.planning.development.assembly.assembler import assemble_developed_script
from obify.planning.development.pipeline.artifacts import read_stage_artifact
from obify.planning.development.pipeline.context import DevelopmentChainContext
from obify.planning.development.pipeline.context import StageResult
from obify.planning.development.pipeline.qa import run_chain_qa
from obify.planning.development.pipeline.runner import (
    _repair_scene_writer_unbacked_quote_marks,
    run_development_chain,
)
from obify.planning.development.pipeline.shards import run_visual_director_scene_shards
from obify.planning.development.providers.anthropic import _claude_agent_options
from obify.planning.development.providers.factory import (
    build_story_development_provider,
    check_story_development_readiness,
)
from obify.planning.development.providers.openai import (
    OpenAIStoryDevelopmentProvider,
    _effective_max_tokens as _openai_effective_max_tokens,
    _openai_agent,
    _openai_output_type,
)
from obify.planning.development.validation.normalizer import normalize_developed_script_budgets
from obify.planning.development.validation.schema import developed_script_from_output
from obify.planning.development.validation.validator import (
    validate_developed_script,
    validate_rendered_script,
)
from obify.planning.development.models import (
    AmbienceCue,
    DevelopedScene,
    DevelopedScript,
    ProductionPriority,
    SfxCue,
    StoryDevelopmentRequest,
    VisualClip,
)
from obify.planning.script import parse_script, validate_script
from obify.core.settings import (
    DevelopmentBudgetSettings,
    DevelopmentBudgetsSettings,
    DevelopmentMediaStrategySettings,
    DevelopmentSettings,
    DevelopmentVisualStrategySettings,
    PlanningSettings,
)


class _FakeStoryDevelopmentAgent:
    def __init__(self, settings):
        self.settings = settings

    def develop(self, request):
        return develop_story(request, settings=self.settings)


def _stub_story_development_agent(monkeypatch):
    monkeypatch.setattr(
        "obify.planning.development.StoryDevelopmentService",
        _FakeStoryDevelopmentAgent,
    )

def _default_stage_payload(stage):
    payloads = {
        "producer": {
            "stage": "producer",
            "summary": "Producer route complete.",
            "data": {
                "source_type": "story",
                "content_type": "general",
                "user_intent": "develop a short narrated story",
                "recommended_format": "narrated short",
                "readiness": "ready",
                "target_duration": "45s",
                "target_word_count": 90,
                "audience": "general viewers",
                "tone": "clear",
                "route": "enhance_then_script",
                "production_goal": "Create a clear narrated production.",
                "risk_level": "low",
                "truth_sensitivity": "low",
                "source_strengths": ["Clear central idea."],
                "source_gaps": [],
                "must_preserve": ["Preserve the source meaning."],
                "development_strategy": {
                    "story_editor": "Create locked beats.",
                    "scene_writer": "Write scene narration.",
                    "visual_director": "Assign concrete visuals.",
                    "sound_music_designer": "Assign tasteful sound and music.",
                },
                "visual_constraints": ["Keep visuals readable."],
                "audio_constraints": ["Keep voiceover clear."],
                "editorial_priorities": ["Keep the story coherent."],
            },
        },
        "story_editor": {
            "stage": "story_editor",
            "summary": "Story edit complete.",
            "data": {
                "enhanced_story": "The lamp at the door becomes the focus of a clear narrated moment.",
                "story_summary": "A short story about a lamp at a doorway.",
                "core_promise": "Make the central moment clear.",
                "narrative_beats": [
                    {
                        "id": "beat_01",
                        "title": "Lamp At The Door",
                        "summary": "The lamp was lit at the door.",
                        "source_anchor": "The lamp was lit at the door.",
                        "emotional_state": "quiet focus",
                        "must_preserve": ["The lamp was lit at the door."],
                        "visual_potential": "A lit doorway.",
                    }
                ],
                "emotional_arc": [
                    {"beat_id": "beat_01", "emotion": "quiet focus", "intensity": 4, "purpose": "Open clearly."}
                ],
                "story_contract": {
                    "must_preserve": ["The lamp was lit at the door."],
                    "allowed_inference": ["Simple visual atmosphere."],
                    "must_not_invent": ["Unsupported events."],
                },
                "truth_review": {
                    "verified_source_claims": ["The lamp was lit at the door."],
                    "interpretive_framing": [],
                    "unsupported_or_risky_claims": [],
                },
                "scene_writing_guidance": {
                    "recommended_scene_count": 1,
                    "target_duration": "45s",
                    "target_word_count": 90,
                    "voiceover_style": "clear",
                    "emphasize": ["clarity"],
                    "avoid": ["Unsupported events."],
                },
            },
        },
        "scene_writer": {
            "stage": "scene_writer",
            "summary": "One scene written.",
            "data": {
                "scenes": [
                    {
                        "id": "scene-01",
                        "title": "Lamp At The Door",
                        "duration_target": "12s",
                        "characters": [],
                        "source_beat_id": "beat_01",
                        "source_anchor": "The lamp was lit at the door.",
                        "story_beat": "The lamp was lit at the door.",
                        "purpose": "Open the production clearly.",
                        "voiceover": "The lamp was lit at the door, holding the whole moment in a quiet frame.",
                        "voiceover_direction": "calm and clear",
                        "word_count_target": 90,
                    }
                ]
            },
        },
        "visual_director": {
            "stage": "visual_director",
            "summary": "One visual assigned.",
            "data": {
                "visuals": [
                    {
                        "scene_id": "scene-01",
                        "transition_in": "fade",
                        "clips": [
                            {
                                "type": "still",
                                "prompt": "A cinematic lit doorway at dusk, clear focal lamp.",
                                "anchor_text": "The lamp was lit",
                                "visual_intent": "Establish the central image.",
                                "ken_burns": "hold",
                                "fit": "cover",
                            }
                        ],
                    }
                ],
                "characters": [],
            },
        },
        "sound_music_designer": {
            "stage": "sound_music_designer",
            "summary": "Sound assigned.",
            "data": {
                "ambience": [
                    {
                        "id": "ambience-01",
                        "scene_id": "scene-01",
                        "prompt": "Soft room tone under narration.",
                        "starts_before_scene_sec": 0.0,
                        "ends_after_scene_sec": 0.8,
                    }
                ],
                "sfx": [{"scene_id": "scene-01", "prompt": "Soft room tone under narration.", "anchor": "The lamp was lit"}],
                "music_arcs": [],
            },
        },
    }
    return payloads[stage]


class _FakeStageProvider:
    def __init__(self):
        self.inputs = []

    def invoke_stage(self, agent_input, context):
        self.inputs.append(agent_input)
        stage = agent_input["stage"]
        if stage == "producer":
            return {
                "output": """
{
  "stage": "producer",
  "summary": "Producer route complete.",
  "data": {
    "source_type": "education brief",
    "user_intent": "teach a simple concept",
    "recommended_format": "bright explainer",
    "readiness": "ready",
    "audience": "students",
    "tone": "clear",
    "target_duration": "45s",
    "route": "enhance_then_script"
  }
}
"""
            }
        if stage == "story_editor":
            return {
                "output": """
{
  "stage": "story_editor",
  "summary": "Story edit complete.",
  "data": {
    "enhanced_story": "Light helps students understand what they can and cannot see.",
    "story_summary": "A simple education story about light and visibility.",
    "core_promise": "Make the invisible idea visible.",
    "emotional_arc": ["curiosity", "clarity"],
    "story_contract": {
      "must_preserve": ["light explains visibility"],
      "allowed_inference": ["classroom-friendly metaphor"],
      "must_not_invent": ["unsupported science claims"]
    }
  }
}
"""
            }
        raise AssertionError(stage)


class _GenericStageProvider:
    def __init__(self):
        self.inputs = []

    def invoke_stage(self, agent_input, context):
        del context
        self.inputs.append(agent_input)
        stage = agent_input["stage"]
        return {"output": json.dumps(_default_stage_payload(stage))}


class _AgenticAssemblyStageProvider:
    def invoke_stage(self, agent_input, context):
        del context
        stage = agent_input["stage"]
        payloads = {
            "scene_writer": {
                "stage": "scene_writer",
                "summary": "Two locked agentic scenes.",
                "data": {
                    "scenes": [
                        {
                            "id": "S01",
                            "title": "Silent Opening",
                            "voiceover": "The dust held its breath at the edge of the city.",
                            "voiceover_direction": "Let the opening narration feel spare.",
                            "duration_target": "8s",
                            "characters": [],
                            "story_beat": "Two sticks lie in the dust at the city edge.",
                            "purpose": "Open on the visual thesis.",
                        },
                        {
                            "id": "S02",
                            "title": "Narrated Choice",
                            "voiceover": "The choice was made before the proof arrived.",
                            "voiceover_direction": "Measured narration.",
                            "duration_target": "10s",
                            "characters": ["widow"],
                            "story_beat": "The widow stands at the gate with her last bread.",
                            "purpose": "State the thesis plainly.",
                        },
                    ],
                },
            },
            "visual_director": {
                "stage": "visual_director",
                "summary": "Two visuals.",
                "data": {
                    "characters": [
                        {
                            "id": "widow",
                            "name": "The Widow",
                            "description": "A reserved woman at the center of the story.",
                            "prompt": "Reference portrait of the widow.",
                            "visual_traits": {"wardrobe": "worn linen"},
                            "lock_strength": "high",
                        }
                    ],
                    "visuals": [
                        {"scene_id": "S01", "prompt": "Two sticks in dust.", "transition_in": "fade"},
                        {
                            "scene_id": "S02",
                            "prompt": "The widow at the gate.",
                            "transition_in": "dissolve",
                            "clips": [
                                {
                                    "type": "still",
                                    "prompt": "Wide frame of the widow at the city gate.",
                                    "ken_burns": "slow_zoom_in",
                                    "fit": "cover",
                                    "anchor": "The choice was made",
                                    "shot_type": "establishing",
                                    "edit": {
                                        "emphasis": "medium",
                                        "hold_after_sec": 0.0,
                                        "silence_after_sec": 0.0,
                                        "cut_style": "soft",
                                    },
                                    "camera": {
                                        "move": "slow_push",
                                        "intensity": "subtle",
                                        "anchor": "horizon",
                                    },
                                    "grade": {
                                        "temperature": "warm",
                                        "contrast": "soft",
                                        "saturation": "restrained",
                                        "vignette": "subtle",
                                        "grain": "fine",
                                    },
                                },
                                {
                                    "type": "still",
                                    "prompt": "Close frame of her hand holding the last bread.",
                                    "ken_burns": "hold",
                                    "fit": "contain",
                                    "anchor": "before the proof arrived",
                                },
                            ],
                        },
                    ]
                },
            },
            "sound_music_designer": {
                "stage": "sound_music_designer",
                "summary": "Sound and music assigned.",
                "data": {
                    "ambience": [
                        {
                            "id": "gate-bed",
                            "start_scene_id": "S01",
                            "end_scene_id": "S02",
                            "prompt": "Dry city-gate air and restrained room tone under narration.",
                            "starts_before_scene_sec": 0.4,
                            "ends_after_scene_sec": 0.9,
                            "mix": {
                                "role": "ambience",
                                "base_gain_db": -19.0,
                                "duck_under_voiceover": True,
                                "ducked_gain_db": -29.0,
                            },
                        }
                    ],
                    "sfx": [
                        {"scene_id": "S01", "prompt": "Dry wind over quiet dust."},
                        {"scene_id": "S02", "prompt": "Soft gate ambience under narration."}
                    ],
                    "music_arcs": [
                        {
                            "id": "music-arc-01",
                            "prompt": "Restrained strings under the whole decision.",
                            "start_scene_id": "S01",
                            "end_scene_id": "S02",
                            "purpose": "Carry the choice from silence into narration.",
                            "duck_under_voiceover": True
                        }
                    ]
                },
            },
        }
        return {"output": json.dumps(payloads.get(stage, _default_stage_payload(stage)))}


class _UnsupportedVisualVocabularyProvider:
    def invoke_stage(self, agent_input, context):
        del context
        stage = agent_input["stage"]
        payloads = {
            "scene_writer": {
                "stage": "scene_writer",
                "summary": "Two scenes with referenced characters.",
                "data": {
                    "scenes": [
                        {
                            "id": "scene_01",
                            "title": "At The Gate",
                            "duration_target": "8s",
                            "characters": ["Widow", "Elijah"],
                            "voiceover": "The widow met Elijah at the gate.",
                            "voiceover_direction": "quiet",
                            "story_beat": "The widow meets Elijah at the city gate.",
                        },
                        {
                            "id": "scene_02",
                            "title": "The Jar",
                            "duration_target": "8s",
                            "characters": ["Widow"],
                            "voiceover": "The jar did not run dry.",
                            "voiceover_direction": "wonder",
                            "story_beat": "The jar remains full on the table.",
                        },
                    ]
                },
            },
            "visual_director": {
                "stage": "visual_director",
                "summary": "Unsupported human-language visual labels.",
                "data": {
                    "visuals": [
                        {
                            "scene_id": "scene_01",
                            "transition_in": "fade up from black",
                            "clips": [
                                {
                                    "type": "still",
                                    "prompt": "The widow and Elijah at the gate.",
                                    "ken_burns": "slow micro-zoom in",
                                    "fit": "full frame",
                                    "anchor": "widow met Elijah",
                                }
                            ],
                        },
                        {
                            "scene_id": "scene_02",
                            "transition_in": "hard cut",
                            "clips": [],
                        },
                    ],
                    "characters": [],
                },
            },
        }
        return {"output": json.dumps(payloads.get(stage, _default_stage_payload(stage)))}


class _AnchorTimingProvider:
    def invoke_stage(self, agent_input, context):
        del context
        stage = agent_input["stage"]
        payloads = {
            "scene_writer": {
                "stage": "scene_writer",
                "summary": "Two scenes.",
                "data": {
                    "scenes": [
                        {
                            "id": "scene_1",
                            "title": "Opening",
                            "duration_target": "8s",
                            "characters": [],
                            "voiceover": "The widow gathered two sticks.",
                            "voiceover_direction": "quiet",
                            "story_beat": "The widow gathered two sticks.",
                        },
                        {
                            "id": "scene_2",
                            "title": "Request",
                            "duration_target": "8s",
                            "characters": [],
                            "voiceover": "Elijah asked her for water and bread.",
                            "voiceover_direction": "tense",
                            "story_beat": "Elijah asked her for water and bread.",
                        },
                    ]
                },
            },
            "visual_director": {
                "stage": "visual_director",
                "summary": "Anchored visual clips.",
                "data": {
                    "visuals": [
                        {
                            "scene_id": "scene_1",
                            "transition_in": "fade",
                            "clips": [
                                {
                                    "type": "still",
                                    "prompt": "First still.",
                                    "anchor": "first",
                                    "ken_burns": "slow_zoom_in",
                                    "fit": "cover",
                                },
                                {
                                    "type": "still",
                                    "prompt": "Second still.",
                                    "anchor": "second",
                                    "ken_burns": "hold",
                                    "fit": "cover",
                                },
                            ],
                        },
                        {
                            "scene_id": "scene_2",
                            "transition_in": "cut",
                            "clips": [
                                {
                                    "type": "still",
                                    "prompt": "Request wide.",
                                    "anchor": "water",
                                    "ken_burns": "pan_right",
                                    "fit": "cover",
                                },
                                {
                                    "type": "still",
                                    "prompt": "Request close.",
                                    "anchor": "bread",
                                    "ken_burns": "slow_zoom_in",
                                    "fit": "cover",
                                },
                            ],
                        },
                    ],
                    "characters": [],
                },
            },
        }
        return {"output": json.dumps(payloads.get(stage, _default_stage_payload(stage)))}


def _valid_development_json() -> str:
    return """
{
  "title": "The Gate",
  "frontmatter": {
    "tone": "reflective",
    "visual_style": "cinematic biblical realism"
  },
  "notes": ["Review before generation."],
  "development_brief": {
    "story_type": "biblical narrative",
    "recommended_format": "cinematic narrated documentary",
    "central_question": "What choice happens at the gate?"
  },
  "creative_treatment": {
    "tone": "reflective",
    "visual_language": "grounded biblical realism",
    "narration_strategy": "voiceover-led"
  },
  "music_arcs": [
    {
      "id": "music-arc-01",
      "prompt": "Quiet reflective strings that carry the opening tension.",
      "start_scene_id": "scene-01",
      "end_scene_id": "scene-01",
      "purpose": "Hold the emotional bed under the opening choice.",
      "duck_under_voiceover": true
    }
  ],
  "characters": [
    {
      "id": "widow",
      "name": "The Widow",
      "description": "A famine-worn widow whose composure hides the pressure of her last choice.",
      "prompt": "Cinematic reference portrait of a famine-worn ancient widow, clear face, worn linen, neutral background.",
      "visual_traits": {
        "wardrobe": "worn linen",
        "emotional_signature": "restrained grief and resolve"
      },
      "lock_strength": "high"
    }
  ],
  "quality_check": {
    "source_preservation": "Preserves the story's central choice.",
    "unsupported_inventions": []
  },
  "scenes": [
    {
      "id": "scene-01",
      "title": "At The Gate",
      "duration": "10s",
      "characters": ["widow"],
      "audio_intent": "voiceover_led",
      "voiceover": "At the gate, the whole story narrowed into one choice.",
      "visual": "A widow at an ancient city gate, cinematic biblical realism.",
      "motion": "Subtle push-in toward the widow.",
      "sfx": "Soft wind and distant street tone.",
      "production_priority": {
        "motion": 7,
        "video": 5,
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


def test_producer_fallback_does_not_generate_production_brief(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text(
        """---
title: Widow of Zarephath
---

Elijah came to Zarephath during famine. A widow gathered two sticks for one final meal.
The Lord provided meal and oil, and later restored her son to life.
Jesus remembered her story in Nazareth.
""",
        encoding="utf-8",
    )
    request = parse_story_file(story)

    artifact = run_producer(DevelopmentChainContext(request=request), PlanningSettings())

    assert artifact.summary == "No local producer brief generated; external producer agent is expected."
    assert artifact.data == {}


def test_story_editor_fallback_does_not_generate_narrative_map(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text(
        """---
title: Widow of Zarephath
---

Elijah came to Zarephath during famine. A widow gathered two sticks for one final meal.
The Lord provided meal and oil. Later her son stopped breathing and the Lord restored him to life.
Jesus remembered her story in Nazareth.
""",
        encoding="utf-8",
    )
    request = parse_story_file(story)
    producer = StageResult(
        "producer",
        "Agent decided biblical production brief.",
        {
            "source_type": "biblical_story",
            "truth_sensitivity": "high",
            "target_duration": "8-12 minutes",
            "target_word_count": 1300,
            "tone": "reverent, intimate, cinematic",
            "production_goal": "Make the widow's faith emotionally vivid while preserving source truth.",
            "must_preserve": [
                "Preserve Elijah, Zarephath, the widow, the provision, the restoration, and Jesus' Nazareth reference."
            ],
        },
    )

    artifact = run_story_editor(
        DevelopmentChainContext(request=request, artifacts=(producer,)),
        PlanningSettings(),
    )
    data = artifact.data

    assert artifact.summary == "No local story edit generated; external story editor agent is expected."
    assert data == {}


def test_non_visual_agents_use_story_editor_narrative_map(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text(
        """---
title: Locked Beats
---

Elijah asked the widow for water. The widow held the last meal and oil.
The child later drew breath again.
""",
        encoding="utf-8",
    )
    request = parse_story_file(story)
    producer = StageResult(
        "producer",
        "Producer brief.",
        {
            "source_type": "biblical_story",
            "truth_sensitivity": "high",
            "tone": "reverent, intimate",
            "production_goal": "Preserve the widow story.",
            "must_preserve": ["Do not invent the widow's name."],
        },
    )
    story_editor = StageResult(
        "story_editor",
        "Story map.",
        {
            "enhanced_story": request.body,
            "narrative_beats": [
                {
                    "id": "beat_01",
                    "title": "Water Request",
                    "summary": "Elijah asked the widow for water.",
                    "source_anchor": "Elijah asked the widow for water.",
                    "emotional_state": "tension",
                },
                {
                    "id": "beat_02",
                    "title": "Meal And Oil",
                    "summary": "The widow held the last meal and oil.",
                    "source_anchor": "The widow held the last meal and oil.",
                    "emotional_state": "desperation",
                },
            ],
            "emotional_arc": [
                {"beat_id": "beat_01", "emotion": "tension", "intensity": 6, "purpose": "Build pressure."},
                {"beat_id": "beat_02", "emotion": "desperation", "intensity": 8, "purpose": "Show cost."},
            ],
            "scene_writing_guidance": {
                "recommended_scene_count": 2,
                "voiceover_style": "reverent, intimate",
                "emphasize": ["source truth"],
                "avoid": ["invented dialogue"],
            },
        },
    )
    context = DevelopmentChainContext(request=request, artifacts=(producer, story_editor))

    scene_writer = run_scene_writer(context, PlanningSettings())
    context = context.add(scene_writer)
    sound_music = run_sound_music_designer(context, PlanningSettings())

    assert scene_writer.data == {"scenes": []}
    assert sound_music.data == {"ambience": [], "sfx": [], "music_arcs": []}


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
        "  model: anthropic:claude-sonnet-4-6\n",
        encoding="utf-8",
    )

    runner = CliRunner()
    result = runner.invoke(cli, ["--settings", str(settings), "script", "develop", str(story)])

    assert result.exit_code == 0, result.output
    assert "Developed script: The Gate" in result.output
    assert "characters:" in result.output
    assert "voiceover cues:" in result.output
    assert "still cues:" in result.output
    assert "music arcs:" in result.output
    assert "music cues:" not in result.output
    script = tmp_path / "script.md"
    assert script.exists()
    document = parse_script(script.read_text(encoding="utf-8"))
    assert document.title == "The Gate"
    assert document.frontmatter["generated_by"] == "anthropic:claude-sonnet-4-6"
    assert len(document.scenes) == 1


def test_script_develop_command_uses_role_agent_pipeline_by_default(tmp_path: Path, monkeypatch):
    provider = _GenericStageProvider()
    monkeypatch.setattr(
        "obify.planning.development.providers.factory.build_story_development_provider",
        lambda settings: provider,
    )
    story = tmp_path / "story.md"
    story.write_text(
        """---
title: Chain CLI Story
---

The lamp was lit at the door. A tired courier stopped beside it.
""",
        encoding="utf-8",
    )
    settings = tmp_path / "settings.yaml"
    settings.write_text(
        "planning:\n"
        "  model: anthropic:claude-sonnet-4-6\n",
        encoding="utf-8",
    )

    runner = CliRunner()
    result = runner.invoke(cli, ["--settings", str(settings), "script", "develop", str(story)])

    assert result.exit_code == 0, result.output
    assert "Developed script: Chain CLI Story" in result.output
    script = tmp_path / "script.md"
    assert script.exists()
    document = parse_script(script.read_text(encoding="utf-8"))
    assert document.title == "Chain CLI Story"
    assert document.frontmatter["development_method"] == "role_agent_pipeline"
    assert document.frontmatter["generated_by"] == "anthropic:claude-sonnet-4-6"
    assert (tmp_path / "cache" / "development" / "06-script-assembly.json").exists()
    assert provider.inputs


def test_script_develop_command_respects_unlimited_visual_clip_budget(tmp_path: Path, monkeypatch):
    class _UnlimitedClipService:
        def __init__(self, *args, **kwargs):
            pass

        def develop(self, request):
            return DevelopedScript(
                title=request.title or "Unlimited CLI Clips",
                scenes=(
                    DevelopedScene(
                        id="scene_07",
                        title="Dense Scene",
                        voiceover=" ".join(f"beat {index}" for index in range(1, 9)),
                        visual_clips=tuple(
                            VisualClip(
                                id=f"scene_07_clip_{index:02d}",
                                type="still",
                                prompt=f"Visual beat {index}.",
                                anchor=f"beat {index}",
                            )
                            for index in range(1, 9)
                        ),
                    ),
                ),
            )

    monkeypatch.setattr("obify.planning.development.StoryDevelopmentService", _UnlimitedClipService)
    monkeypatch.setattr(
        "obify.planning.development.providers.factory.build_story_development_provider",
        lambda settings: object(),
    )
    story = tmp_path / "story.md"
    story.write_text(
        """---
title: Unlimited CLI Clips
---

The report needs a dense visual sequence.
""",
        encoding="utf-8",
    )
    settings = tmp_path / "settings.yaml"
    settings.write_text(
        "planning:\n"
        "  model: anthropic:claude-sonnet-4-6\n"
        "  development:\n"
        "    visual_strategy:\n"
        "      stills:\n"
        "        max_per_scene:\n",
        encoding="utf-8",
    )

    runner = CliRunner()
    result = runner.invoke(cli, ["--settings", str(settings), "script", "develop", str(story)])

    assert result.exit_code == 0, result.output
    document = parse_script((tmp_path / "script.md").read_text(encoding="utf-8"))
    assert len(document.scenes[0].visual_clips) == 8


def test_script_develop_command_uses_channel_development_strategy(tmp_path: Path, monkeypatch):
    class _ChannelClipService:
        def __init__(self, *args, **kwargs):
            pass

        def develop(self, request):
            return DevelopedScript(
                title=request.title or "Channel Clips",
                scenes=(
                    DevelopedScene(
                        id="scene_01",
                        title="Channel Scene",
                        voiceover="First beat. Second beat. Third beat.",
                        visual_clips=tuple(
                            VisualClip(
                                id=f"scene_01_clip_{index:02d}",
                                type="still",
                                prompt=f"Channel visual beat {index}.",
                                anchor=f"beat {index}",
                            )
                            for index in range(1, 4)
                        ),
                    ),
                ),
            )

    monkeypatch.setattr("obify.planning.development.StoryDevelopmentService", _ChannelClipService)
    monkeypatch.setattr(
        "obify.planning.development.providers.factory.build_story_development_provider",
        lambda settings: object(),
    )
    content_root = tmp_path / "content"
    channel = content_root / "channels" / "strategy-channel"
    video = channel / "videos" / "episode-01"
    video.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        "name: Strategy Channel\n"
        "development:\n"
        "  visual_strategy:\n"
        "    stills:\n"
        "      max_per_scene:\n",
        encoding="utf-8",
    )
    (video / "story.md").write_text(
        """---
title: Channel Strategy
---

The channel wants dense visual coverage.
""",
        encoding="utf-8",
    )
    settings = tmp_path / "settings.yaml"
    settings.write_text(
        f"content_root: {content_root.as_posix()}\n"
        "planning:\n"
        "  development:\n"
        "    visual_strategy:\n"
        "      stills:\n"
        "        max_per_scene: 1\n",
        encoding="utf-8",
    )

    runner = CliRunner()
    result = runner.invoke(cli, ["--settings", str(settings), "script", "develop", str(video)])

    assert result.exit_code == 0, result.output
    document = parse_script((video / "script.md").read_text(encoding="utf-8"))
    assert len(document.scenes[0].visual_clips) == 3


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

def test_story_development_service_runs_chain_and_writes_stage_artifacts(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text(
        """---
title: Chain Story
---

The lamp was lit at the door. A tired courier stopped beside it.
""",
        encoding="utf-8",
    )
    request = parse_story_file(story)
    service = StoryDevelopmentService(PlanningSettings(), provider=_GenericStageProvider())

    developed = service.develop(request)
    rendered = render_developed_script(developed)
    document = parse_script(rendered)
    issues = validate_script(document)

    artifact_dir = tmp_path / "cache" / "development"
    expected_artifacts = [
        "01-producer.json",
        "02-story-editor.json",
        "03-scene-writer.json",
        "04-visual-director.json",
        "05-sound-music-designer.json",
        "06-script-assembly.json",
    ]

    assert developed.frontmatter["development_method"] == "role_agent_pipeline"
    assert developed.scenes
    assert developed.quality_check["chain_qa"]["ok"] is True
    assert not [issue for issue in issues if issue.level == "error"]
    assert all((artifact_dir / name).exists() for name in expected_artifacts)
    assert (artifact_dir / "development.input.json").exists()
    assert (artifact_dir / "development.qa.json").exists()
    assert (artifact_dir / "development.raw.json").exists()


def test_development_chain_has_real_prompt_for_every_stage(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: Prompt Story\n---\n\nA small source idea.", encoding="utf-8")
    request = parse_story_file(story)

    expected = {
        "producer",
        "publisher",
        "story_editor",
        "scene_writer",
        "visual_director",
        "sound_music_designer",
    }

    assert set(STAGE_PROMPTS) == expected
    agent_input = build_stage_agent_input(
        "sound_music_designer",
        context=DevelopmentChainContext(request=request),
        settings=PlanningSettings(),
    )
    assert "Sound" in agent_input["system"]
    assert "Return only valid JSON" in agent_input["input"]


def test_publisher_constraints_are_profile_aware(tmp_path: Path):
    cases = [
        ("documentary", "market_explainer", "finance", "number/data shock"),
        ("news", "reported_update", "news", "source/evidence artifact"),
        ("documentary", "long_form_narrative", "storytelling", "human emotion"),
        ("documentary", "tech_review", "tech_review", "product/object reveal"),
        ("documentary", "educational_explainer", "education", "clear misconception visual"),
    ]
    for content_mode, format_profile, profile, hook in cases:
        story = tmp_path / f"{profile}.md"
        story.write_text(
                (
                    "---\n"
                    f"title: {profile}\n"
                    f"content_mode: {content_mode}\n"
                    f"format_profile: {format_profile}\n"
                    "reporting_cutoff: '2026-01-01'\n"
                    "---\n\n"
                    "A small source idea."
                ),
            encoding="utf-8",
        )
        request = parse_story_file(story)

        agent_input = build_stage_agent_input(
            "publisher",
            context=DevelopmentChainContext(request=request),
            settings=PlanningSettings(),
        )
        payload = json.loads(agent_input["input"])
        thumbnail = payload["production_constraints"]["publisher"]["thumbnail_strategy"]

        assert thumbnail["profile"] == profile
        assert hook in thumbnail["primary_hook_types"]
        assert "empty landscape" in " ".join(thumbnail["reject_if"])
        assert "the curiosity gap" in thumbnail["must_state_in_thumbnail_concept"]
        assert "Follow production_constraints.publisher" in agent_input["system"]


def test_role_agent_input_keeps_runtime_settings_out_of_prompt(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: Budgeted Prompt\n---\n\nA small source idea.", encoding="utf-8")
    request = parse_story_file(story)
    settings = PlanningSettings(
        model="anthropic:claude-sonnet-4-6",
        max_tokens=6000,
        development=DevelopmentSettings(
            models={"visual_director": "anthropic:haiku"},
        ),
    )

    agent_input = build_stage_agent_input(
        "visual_director",
        context=DevelopmentChainContext(request=request),
        settings=settings,
    )
    payload = json.loads(agent_input["input"])

    assert "settings" not in payload
    assert "output_budget" not in payload["production_constraints"]
    assert any("Do not repeat the full source material" in rule for rule in payload["response_rules"])


def test_editorial_agent_inputs_do_not_include_media_limits(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: Editorial Prompt\n---\n\nA small source idea.", encoding="utf-8")
    request = parse_story_file(story)
    context = DevelopmentChainContext(request=request)

    for stage in ("producer", "story_editor", "scene_writer"):
        agent_input = build_stage_agent_input(stage, context=context, settings=PlanningSettings())
        payload = json.loads(agent_input["input"])

        assert "media_limits" not in payload["production_constraints"]
        assert "output_budget" not in payload["production_constraints"]


def test_late_role_agent_input_includes_only_direct_locked_dependencies(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: Compact Story\n---\n\n" + "A long source. " * 1000, encoding="utf-8")
    request = parse_story_file(story)
    context = DevelopmentChainContext(
        request=request,
        artifacts=(
            StageResult(
                stage="producer",
                summary="Producer complete.",
                data={"large": "x" * 10_000},
            ),
            StageResult(
                stage="scene_writer",
                summary="Scenes drafted.",
                data={"scenes": [{"id": "scene-01", "voiceover": "y" * 3000}]},
            ),
        ),
    )

    agent_input = build_stage_agent_input(
        "visual_director",
        context=context,
        settings=PlanningSettings(),
    )
    payload = json.loads(agent_input["input"])

    assert payload["task"]["role"] == "visual_director"
    assert "body" not in payload["story"]
    assert [item["stage"] for item in payload["locked_artifacts"]] == ["scene_writer"]
    assert payload["locked_artifacts"][0]["data"]["scenes"][0]["id"] == "scene-01"


def test_visual_director_scene_shards_merge_provider_outputs(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: Sharded Visuals\n---\n\nA source idea.", encoding="utf-8")
    request = parse_story_file(story)
    context = DevelopmentChainContext(
        request=request,
        artifacts=(
            StageResult(
                stage="scene_writer",
                summary="Scenes drafted.",
                data={
                    "scenes": [
                        {"id": "scene-01", "title": "One", "voiceover": "First scene."},
                        {"id": "scene-02", "title": "Two", "voiceover": "Second scene."},
                    ]
                },
            ),
        ),
    )

    class Provider:
        def __init__(self):
            self.scene_ids = []
            self.locked_character_ids = []

        def invoke_stage(self, agent_input, context):
            del context
            payload = json.loads(agent_input["input"])
            locked_data = payload["locked_artifacts"][0]["data"]
            scenes = locked_data["scenes"]
            self.locked_character_ids.append(
                [
                    character["id"]
                    for character in locked_data.get("scene_scope", {}).get("locked_characters", [])
                ]
            )
            scene_id = scenes[0]["id"]
            self.scene_ids.append(scene_id)
            return {
                "structured_response": {
                    "stage": "visual_director",
                    "summary": f"Visuals for {scene_id}.",
                    "data": {
                        "visuals": [
                            {
                                "scene_id": scene_id,
                                "clips": [
                                    {
                                        "type": "still",
                                        "prompt": f"Prompt for {scene_id}.",
                                        "anchor_text": scenes[0]["voiceover"],
                                    }
                                ],
                            }
                        ],
                        "characters": [
                            {
                                "id": "shared-character",
                                "name": "Shared Character",
                                "description": "Shared visual reference.",
                                "prompt": "Reference portrait.",
                            }
                        ],
                    },
                }
            }

    provider = Provider()

    artifact = run_visual_director_scene_shards(
        context=context,
        settings=PlanningSettings(),
        spec=STAGE_PROMPTS["visual_director"],
        provider=provider,
        fallback=run_visual_director,
        cache_dir=tmp_path / "cache" / "development",
        cache_version="test-version",
    )

    assert provider.scene_ids == ["scene-01", "scene-02"]
    assert provider.locked_character_ids == [[], ["shared-character"]]
    assert artifact.stage == "visual_director"
    assert [item["scene_id"] for item in artifact.data["visuals"]] == ["scene-01", "scene-02"]
    assert [item["id"] for item in artifact.data["characters"]] == ["shared-character"]
    assert (
        tmp_path / "cache" / "development" / "visual-director-scenes" / "scene-01.json"
    ).exists()


def test_visual_director_scene_shards_reuse_cached_scene_outputs(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: Cached Shards\n---\n\nA source idea.", encoding="utf-8")
    request = parse_story_file(story)
    context = DevelopmentChainContext(
        request=request,
        artifacts=(
            StageResult(
                stage="scene_writer",
                summary="Scenes drafted.",
                data={
                    "scenes": [
                        {"id": "scene-01", "title": "One", "voiceover": "First scene."},
                        {"id": "scene-02", "title": "Two", "voiceover": "Second scene."},
                    ]
                },
            ),
        ),
    )
    cache_dir = tmp_path / "cache" / "development"

    class Provider:
        def __init__(self):
            self.calls = 0

        def invoke_stage(self, agent_input, context):
            del context
            self.calls += 1
            payload = json.loads(agent_input["input"])
            scene_id = payload["locked_artifacts"][0]["data"]["scenes"][0]["id"]
            return {
                "structured_response": {
                    "stage": "visual_director",
                    "summary": f"Visuals for {scene_id}.",
                    "data": {"visuals": [{"scene_id": scene_id, "clips": []}], "characters": []},
                }
            }

    first_provider = Provider()
    second_provider = Provider()

    first = run_visual_director_scene_shards(
        context=context,
        settings=PlanningSettings(),
        spec=STAGE_PROMPTS["visual_director"],
        provider=first_provider,
        fallback=run_visual_director,
        cache_dir=cache_dir,
        cache_version="test-version",
    )
    second = run_visual_director_scene_shards(
        context=context,
        settings=PlanningSettings(),
        spec=STAGE_PROMPTS["visual_director"],
        provider=second_provider,
        fallback=run_visual_director,
        cache_dir=cache_dir,
        cache_version="test-version",
    )

    assert first_provider.calls == 2
    assert second_provider.calls == 0
    assert first.data["visuals"] == second.data["visuals"]


def test_sound_designer_receives_compact_visual_context(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: Compact Sound Context\n---\n\nA source idea.", encoding="utf-8")
    request = parse_story_file(story)
    context = DevelopmentChainContext(
        request=request,
        artifacts=(
            StageResult(
                stage="visual_director",
                summary="Visuals drafted.",
                data={
                    "visuals": [
                        {
                            "scene_id": "scene-01",
                            "clips": [
                                {
                                    "id": "scene-01-clip-01",
                                    "type": "still",
                                    "prompt": "A deliberately long generation prompt.",
                                    "anchor_text": "Opening words",
                                    "visual_intent": "Establish the location.",
                                    "camera": {"move": "slow_push"},
                                }
                            ],
                        }
                    ]
                },
            ),
        ),
    )

    agent_input = build_stage_agent_input(
        "sound_music_designer",
        context=context,
        settings=PlanningSettings(),
    )
    payload = json.loads(agent_input["input"])
    clip = payload["locked_artifacts"][0]["data"]["visuals"][0]["clips"][0]

    assert clip == {
        "id": "scene-01-clip-01",
        "type": "still",
        "anchor_text": "Opening words",
        "visual_intent": "Establish the location.",
    }


def test_visual_director_agent_input_includes_video_strategy_and_allowed_clip_types(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: Visual Budget\n---\n\nA small source idea.", encoding="utf-8")
    request = parse_story_file(story)
    settings = PlanningSettings(
        development=DevelopmentSettings(
            budgets=DevelopmentBudgetsSettings(
                motion_scenes=DevelopmentBudgetSettings(mode="max", count=0),
                still_clips_per_scene=DevelopmentBudgetSettings(mode="max", count=4, strategy="balanced"),
            )
        )
    )

    agent_input = build_stage_agent_input(
        "visual_director",
        context=DevelopmentChainContext(request=request),
        settings=settings,
    )
    payload = json.loads(agent_input["input"])
    visual_constraints = payload["production_constraints"]["visuals"]

    assert "media_limits" not in payload["production_constraints"]
    assert "motion" not in payload["production_constraints"]["media_strategy"]
    assert "quality_profile" not in payload["production_constraints"]
    assert "selection" not in payload["production_constraints"]["media_strategy"]["video"]
    assert visual_constraints["allowed_clip_types"] == ["still", "video"]
    assert "max_motion_clips" not in visual_constraints
    assert visual_constraints["max_visual_clips_per_scene"] == 4
    assert visual_constraints["still_clip_density_strategy"] == "balanced"
    assert visual_constraints["video_selection_strategy"] == "source_or_high_impact"
    assert visual_constraints["visual_beat_pacing"]["profile"] == "documentary"
    assert visual_constraints["visual_beat_pacing"]["max_seconds_per_beat"] == 16
    assert "slow_zoom_in" in visual_constraints["supported_ken_burns"]
    assert "dissolve" in visual_constraints["supported_transitions"]
    assert visual_constraints["directorial_metadata"]["shot_type"] == [
        "establishing",
        "medium",
        "closeup",
        "insert",
        "reaction",
        "detail",
        "final_hold",
    ]
    assert visual_constraints["directorial_metadata"]["edit"]["cut_style"] == [
        "normal",
        "hard",
        "soft",
        "delayed",
        "audio_first",
        "picture_first",
    ]
    assert visual_constraints["directorial_metadata"]["camera"]["move"] == [
        "slow_push",
        "pull_back",
        "pan",
        "drift",
        "locked",
        "settle",
        "orbit",
        "dolly_zoom",
        "rack_focus",
    ]
    assert visual_constraints["directorial_metadata"]["grade"]["temperature"] == [
        "neutral",
        "warm",
        "cool",
    ]
    assert any("still-to-motion intent" in rule for rule in visual_constraints["rules"])
    assert visual_constraints["max_visual_clips_per_scene"] == 4
    assert visual_constraints["still_clip_density_strategy"] == "balanced"


def test_visual_director_agent_input_includes_template_direction(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: Template Story\n---\n\nA source idea.", encoding="utf-8")
    direction_dir = tmp_path / "cache" / "ae" / "directing"
    direction_dir.mkdir(parents=True)
    (direction_dir / "template-brief.json").write_text(
        json.dumps(
            {
                "version": 1,
                "template": {"id": "cinematic-doc"},
                "render_mode": "hybrid",
            }
        ),
        encoding="utf-8",
    )
    (direction_dir / "scene-slot-plan.json").write_text(
        json.dumps({"version": 1, "scenes": [{"scene_id": "scene_01"}]}),
        encoding="utf-8",
    )
    (direction_dir / "visual-style-briefs.json").write_text(
        json.dumps({"version": 1, "briefs": [{"scene_id": "scene_01"}]}),
        encoding="utf-8",
    )
    (direction_dir / "typography-plan.json").write_text(
        json.dumps({"version": 1, "scenes": [{"scene_id": "scene_01"}]}),
        encoding="utf-8",
    )
    (direction_dir / "motion-plan.json").write_text(
        json.dumps({"version": 1, "scenes": [{"scene_id": "scene_01"}]}),
        encoding="utf-8",
    )
    request = parse_story_file(story)

    agent_input = build_stage_agent_input(
        "visual_director",
        context=DevelopmentChainContext(request=request),
        settings=PlanningSettings(),
    )
    payload = json.loads(agent_input["input"])

    assert payload["template_direction"]["template_brief"]["template"]["id"] == "cinematic-doc"
    assert payload["template_direction"]["template_brief"]["render_mode"] == "hybrid"
    assert "template_direction" in agent_input["system"]


def test_sound_music_designer_agent_input_includes_ambience_contract(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: Sound Contract\n---\n\nA small source idea.", encoding="utf-8")
    request = parse_story_file(story)

    agent_input = build_stage_agent_input(
        "sound_music_designer",
        context=DevelopmentChainContext(request=request),
        settings=PlanningSettings(),
    )
    payload = json.loads(agent_input["input"])
    audio_constraints = payload["production_constraints"]["audio"]

    assert "media_limits" not in payload["production_constraints"]
    assert "selection" not in payload["production_constraints"]["audio_strategy"]["music"]
    assert "selection" not in payload["production_constraints"]["audio_strategy"]["sfx"]
    assert payload["production_constraints"]["audio_strategy"]["budget_semantics"] == {
        "null": "uncapped; use only when the episode truly benefits from more cues",
        "0": "disabled; produce no cues of that type",
        "positive_integer": "hard maximum count; choose the strongest cues only",
    }
    assert audio_constraints["cue_layers"]["ambience"].startswith("Continuous")
    assert audio_constraints["cue_layers"]["sfx"].startswith("Discrete")
    assert "ambience" in audio_constraints["supported_mix_roles"]
    assert any("Ambience cues must use scene IDs" in rule for rule in audio_constraints["rules"])


def test_visual_director_agent_input_ignores_motion_clip_budget(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: Visual Budget\n---\n\nA small source idea.", encoding="utf-8")
    request = parse_story_file(story)
    settings = PlanningSettings(
        development=DevelopmentSettings(
            budgets=DevelopmentBudgetsSettings(
                motion_scenes=DevelopmentBudgetSettings(mode="max", count=2),
            )
        )
    )

    agent_input = build_stage_agent_input(
        "visual_director",
        context=DevelopmentChainContext(request=request),
        settings=settings,
    )
    payload = json.loads(agent_input["input"])

    assert payload["production_constraints"]["visuals"]["allowed_clip_types"] == ["still", "video"]
    assert "max_motion_clips" not in payload["production_constraints"]["visuals"]
    assert "motion" not in payload["production_constraints"]["media_strategy"]
    assert "media_limits" not in payload["production_constraints"]


def test_visual_director_agent_input_explains_unlimited_still_density(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: Visual Budget\n---\n\nA small source idea.", encoding="utf-8")
    request = parse_story_file(story)
    settings = PlanningSettings(
        development=DevelopmentSettings(
            budgets=DevelopmentBudgetsSettings(
                still_clips_per_scene=DevelopmentBudgetSettings(
                    mode="max",
                    count=-1,
                    strategy="dense_anchors",
                ),
            )
        )
    )

    agent_input = build_stage_agent_input(
        "visual_director",
        context=DevelopmentChainContext(request=request),
        settings=settings,
    )
    payload = json.loads(agent_input["input"])

    assert payload["production_constraints"]["visuals"]["max_visual_clips_per_scene"] is None
    assert payload["production_constraints"]["visuals"]["still_clip_density_strategy"] == "dense_anchors"


def test_visual_director_agent_input_uses_news_pacing_contract(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: News Visual Rhythm\n---\n\nA small source idea.", encoding="utf-8")
    request = replace(
        parse_story_file(story),
        content_mode="news",
        format_profile="reported_update",
        reporting_cutoff="2026-06-06T00:00:00Z",
    )

    agent_input = build_stage_agent_input(
        "visual_director",
        context=DevelopmentChainContext(request=request),
        settings=PlanningSettings(),
    )
    payload = json.loads(agent_input["input"])
    visual_constraints = payload["production_constraints"]["visuals"]

    assert visual_constraints["visual_beat_pacing"] == {
        "profile": "news",
        "min_seconds_per_beat": 5,
        "max_seconds_per_beat": 8,
        "min_words_per_beat": 22,
        "max_words_per_beat": 36,
        "single_clip_max_seconds": 8,
        "evidence_hold_max_seconds": 14,
        "rhythm": "direct evidence and current consequence",
    }
    assert any("5-8 seconds" in rule for rule in visual_constraints["rules"])
    assert any("Never rely on one still for a long scene" in rule for rule in visual_constraints["rules"])


def test_visual_director_agent_input_includes_provider_policy_guidelines(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: Visual Policy\n---\n\nA small source idea.", encoding="utf-8")
    request = replace(
        parse_story_file(story),
        content_mode="news",
        format_profile="reported_update",
        reporting_cutoff="2026-06-05T00:00:00Z",
    )

    agent_input = build_stage_agent_input(
        "visual_director",
        context=DevelopmentChainContext(request=request),
        settings=PlanningSettings(),
    )

    assert PROVIDER_POLICY_GUIDELINES in agent_input["system"]
    assert "distressing depictions of children" in agent_input["system"]
    assert "symbolic or environmental shots" in agent_input["system"]
    assert "high-quality photoreal editorial images" not in agent_input["system"]
    assert "the image must carry the news" not in agent_input["system"]
    payload = json.loads(agent_input["input"])
    visual_rules = payload["production_constraints"]["visuals"]["rules"]
    assert any("photoreal editorial b-roll" in rule for rule in visual_rules)
    assert any("visual-only" in rule for rule in visual_rules)
    assert any("broadcast-safe" in rule for rule in visual_rules)
    assert any("UI screens" in rule for rule in visual_rules)
    assert any("approved production media" in rule for rule in visual_rules)


def test_visual_director_agent_input_omits_news_policy_for_documentary(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: Visual Policy\n---\n\nA small source idea.", encoding="utf-8")
    request = parse_story_file(story)

    agent_input = build_stage_agent_input(
        "visual_director",
        context=DevelopmentChainContext(request=request),
        settings=PlanningSettings(),
    )

    assert PROVIDER_POLICY_GUIDELINES in agent_input["system"]
    assert "the image must carry the news" not in agent_input["system"]
    payload = json.loads(agent_input["input"])
    visual_rules = payload["production_constraints"]["visuals"]["rules"]
    assert not any("For news" in rule for rule in visual_rules)
    assert any("Documentary visuals" in rule for rule in visual_rules)


def test_role_response_size_validation_rejects_oversized_stage_output():
    settings = PlanningSettings(
        max_tokens=100,
    )
    artifact = StageResult(
        "producer",
        "Producer complete.",
        {"notes": "x" * 2000},
    )

    with pytest.raises(RoleAgentError, match="too large"):
        validate_role_response_size("producer", artifact, settings)


def test_visual_director_fallback_does_not_generate_visuals(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: Visual Fallback\n---\n\nA small source idea.", encoding="utf-8")
    request = parse_story_file(story)
    context = DevelopmentChainContext(
        request=request,
        artifacts=(
            StageResult(
                "scene_writer",
                "ok",
                {
                    "scenes": [
                        {
                            "id": "scene-01",
                            "title": "Opening Door",
                            "voiceover": "The light opened over the quiet room.",
                            "story_beat": "A door opens and warm light moves across a quiet room.",
                            "purpose": "Reveal the change in the room.",
                        },
                        {
                            "id": "scene-02",
                            "title": "Held Room",
                            "voiceover": "The room held its breath.",
                            "story_beat": "The room waits in stillness.",
                            "purpose": "Hold the quiet aftermath.",
                        },
                    ]
                },
            ),
        ),
    )
    settings = PlanningSettings(
        development=DevelopmentSettings(
            budgets=DevelopmentBudgetsSettings(
                motion_scenes=DevelopmentBudgetSettings(mode="exact", count=1),
            )
        )
    )

    result = run_visual_director(context, settings)

    assert result.summary == "No local visuals generated; external visual director agent is expected."
    assert result.data == {"visuals": [], "characters": []}


def test_visual_director_fallback_does_not_generate_character_prompts(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: Character Prompt\n---\n\nElijah met the widow.", encoding="utf-8")
    request = parse_story_file(story)
    context = DevelopmentChainContext(
        request=request,
        artifacts=(
            StageResult(
                "scene_writer",
                "ok",
                {
                    "scenes": [
                        {
                            "id": "scene-01",
                            "title": "At The Gate",
                            "voiceover": "Elijah met the widow at the gate.",
                            "story_beat": "Elijah met the widow at the city gate.",
                            "purpose": "Establish both characters clearly.",
                            "characters": ["Elijah", "The Widow"],
                        },
                    ]
                },
            ),
        ),
    )

    result = run_visual_director(context, PlanningSettings())

    assert result.data == {"visuals": [], "characters": []}


def test_visual_director_fallback_does_not_choose_visual_density(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: Dense Visuals\n---\n\nA long narrated scene.", encoding="utf-8")
    request = parse_story_file(story)
    voiceover = (
        "The widow reaches the gate before the sun has climbed high. "
        "She bends down and searches the dust for two thin sticks. "
        "Elijah stands in the shade and calls to her for water. "
        "She turns toward the street as if obedience costs her nothing. "
        "Then he asks for bread, and her feet stop on the stone. "
        "The last flour waits at home beside the oil. "
        "Her son sits in the dim room without enough strength to cry. "
        "The whole day narrows to the choice in her hand."
    )
    context = DevelopmentChainContext(
        request=request,
        artifacts=(
            StageResult(
                "scene_writer",
                "ok",
                {
                    "scenes": [
                        {
                            "id": "scene-01",
                            "title": "The Request",
                            "voiceover": voiceover,
                            "story_beat": "The widow gathers sticks, hears Elijah, and faces the cost of bread.",
                            "purpose": "Keep each narrated turn visually grounded.",
                            "characters": ["Elijah", "The Widow", "Widow's Son"],
                        },
                    ]
                },
            ),
        ),
    )

    settings = PlanningSettings(
        development=DevelopmentSettings(
            budgets=DevelopmentBudgetsSettings(
                still_clips_per_scene=DevelopmentBudgetSettings(mode="max", count=3, strategy="balanced"),
            )
        )
    )

    result = run_visual_director(context, settings)

    assert result.data == {"visuals": [], "characters": []}


def test_chain_qa_warns_when_news_scene_holds_one_visual_too_long(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: One Clip News\n---\n\nA source idea.", encoding="utf-8")
    request = replace(
        parse_story_file(story),
        content_mode="news",
        format_profile="reported_update",
    )
    voiceover = (
        "Washington moved first with another trade signal, and Beijing answered by pointing to its own leverage. "
        "The immediate issue is not only tariffs, but who controls the critical inputs behind chips, electric vehicles, "
        "and advanced manufacturing. For companies caught between both governments, the next few weeks could decide "
        "whether supply chains stay stable or become more expensive."
    )
    script = DevelopedScript(
        title="One Clip News",
        frontmatter={"content_mode": "news", "format_profile": "reported_update"},
        scenes=(
            DevelopedScene(
                id="scene_01",
                title="Trade Signal",
                voiceover=voiceover,
                duration="26s",
                visual_clips=(
                    VisualClip(
                        type="still",
                        prompt="A realistic port and semiconductor logistics scene at dusk.",
                        anchor="Washington moved first",
                        fit="cover",
                    ),
                ),
            ),
        ),
    )
    context = DevelopmentChainContext(
        request=request,
        artifacts=tuple(
            StageResult(stage, "ok", {})
            for stage in (
                "producer",
                "story_editor",
                "scene_writer",
                "visual_director",
                "sound_music_designer",
                "script_assembly",
            )
        ),
        developed_script=script,
    )

    report = run_chain_qa(context, PlanningSettings())

    assert any("news pacing expects roughly" in warning for warning in report.warnings)
    assert any("Add anchored visual beats every 8s" in item for item in report.recommendations)


def test_sound_music_designer_fallback_does_not_invent_audio_prompts(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: Sound Fallback\n---\n\nA small source idea.", encoding="utf-8")
    request = parse_story_file(story)
    context = DevelopmentChainContext(
        request=request,
        artifacts=(
            StageResult(
                "story_editor",
                "ok",
                {
                    "emotional_arc": [
                        {"beat_id": "beat_01", "emotion": "tension"},
                        {"beat_id": "beat_02", "emotion": "wonder"},
                    ]
                },
            ),
            StageResult(
                "scene_writer",
                "ok",
                {
                    "scenes": [
                        {
                            "id": "scene-01",
                            "title": "Door In Wind",
                            "source_anchor": "The door opened in the wind.",
                            "story_beat": "The door opened in the wind.",
                        }
                    ]
                },
            ),
        ),
    )

    result = run_sound_music_designer(context, PlanningSettings())

    assert result.summary == "No local sound design generated; external sound agent is expected."
    assert result.data == {"ambience": [], "sfx": [], "music_arcs": []}


def test_story_editor_fallback_does_not_write_scene_ready_editorial_map(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text(
        """---
title: Widow Story
---

The widow stood in famine with only a little oil and bread. The door opened as the prophet asked for water.
The provision did not fail, and the house moved from fear into wonder.
""",
        encoding="utf-8",
    )
    request = parse_story_file(story)
    context = DevelopmentChainContext(
        request=request,
        artifacts=(
            StageResult(
                "producer",
                "ok",
                {
                    "production_goal": "Create a faithful cinematic story about provision.",
                    "truth_sensitivity": "high",
                    "target_duration": "90s",
                    "target_word_count": 220,
                    "tone": "reverent and intimate",
                },
            ),
        ),
    )

    result = run_story_editor(context, PlanningSettings())
    data = result.data

    assert result.summary == "No local story edit generated; external story editor agent is expected."
    assert data == {}


def test_scene_writer_fallback_does_not_write_grounded_cinematic_scenes(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: Scene Writer\n---\n\nA small source idea.", encoding="utf-8")
    request = parse_story_file(story)
    context = DevelopmentChainContext(
        request=request,
        artifacts=(
            StageResult(
                "story_editor",
                "ok",
                {
                    "narrative_beats": [
                        {
                            "id": "beat_01",
                            "title": "Door Opens",
                            "summary": "The door opened in the wind.",
                            "source_anchor": "The door opened in the wind.",
                            "emotional_state": "anticipation",
                            "visual_potential": "threshold imagery and moving wind.",
                        },
                        {
                            "id": "beat_02",
                            "title": "Quiet Room",
                            "summary": "The room became still.",
                            "source_anchor": "The room became still.",
                            "emotional_state": "resolution",
                            "visual_potential": "quiet interior and held silence.",
                        },
                    ],
                    "scene_writing_guidance": {
                        "target_word_count": 160,
                        "voiceover_style": "reverent, intimate",
                    },
                },
            ),
        ),
    )

    result = run_scene_writer(context, PlanningSettings())
    scenes = result.data["scenes"]

    assert result.summary == "No local scenes generated; external scene writer agent is expected."
    assert scenes == []


def test_anthropic_stage_provider_requests_structured_output():
    captured = {}

    class Options:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    options = _claude_agent_options(
        Options,
        PlanningSettings(
            model="anthropic:claude-opus-4-6",
            development=DevelopmentSettings(
                models={"producer": "anthropic:claude-sonnet-4-5"},
            ),
        ),
        {"stage": "producer", "system": "System prompt.", "settings": {"max_tokens": 1600}},
    )

    assert isinstance(options, Options)
    assert captured["model"] == "claude-sonnet-4-5"
    assert captured["max_turns"] == 2
    assert captured["max_output_tokens"] == 1600
    assert captured["output_format"]["type"] == "json_schema"
    schema = captured["output_format"]["schema"]
    assert schema["properties"]["stage"]["const"] == "producer"
    assert schema["required"] == ["stage", "summary", "data"]

    captured.clear()
    _claude_agent_options(
        Options,
        PlanningSettings(model="anthropic:claude-haiku-4-5"),
        {"stage": "sound_music_designer", "system": "System prompt."},
    )

    assert captured["max_turns"] == 3


def test_openai_stage_provider_builds_structured_agent():
    captured = {}

    class Agent:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    class ModelSettings:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    agent = _openai_agent(
        Agent,
        PlanningSettings(
            model="openai:gpt-5.5",
            development=DevelopmentSettings(models={"producer": "openai:gpt-5-mini"}),
        ),
        {"stage": "producer", "system": "System prompt.", "settings": {"max_tokens": 1700}},
        model_settings_cls=ModelSettings,
    )

    assert isinstance(agent, Agent)
    assert captured["name"] == "obify-producer"
    assert captured["model"] == "gpt-5-mini"
    assert captured["instructions"] == "System prompt."
    assert captured["output_type"].__name__ == "OpenAIStageResponse"
    assert captured["model_settings"].kwargs == {"max_tokens": 1700}


def test_openai_effective_max_tokens_falls_back_to_global_budget():
    settings = PlanningSettings(
        model="openai:gpt-5.5",
        max_tokens=6000,
    )

    assert _openai_effective_max_tokens(settings, {"stage": "visual_director"}) == 6000


def test_openai_stage_provider_uses_non_strict_output_schema_when_available():
    captured = {}

    class AgentOutputSchema:
        def __init__(self, output_type, *, strict_json_schema=True):
            captured["output_type"] = output_type
            captured["strict_json_schema"] = strict_json_schema

    output_type = _openai_output_type(AgentOutputSchema)

    assert isinstance(output_type, AgentOutputSchema)
    assert captured["output_type"].__name__ == "OpenAIStageResponse"
    assert captured["strict_json_schema"] is False


def test_factory_routes_by_stage_model(monkeypatch):
    from obify.planning.development.providers import factory

    calls = []

    class Provider:
        def __init__(self, name):
            self.name = name

        def invoke_stage(self, agent_input, context):
            del context
            calls.append((self.name, agent_input["stage"]))
            return {"output": '{"stage":"scene_writer","summary":"ok","data":{}}'}

    monkeypatch.setattr(
        factory,
        "AnthropicStoryDevelopmentProvider",
        lambda settings: Provider("anthropic"),
    )
    monkeypatch.setattr(
        factory,
        "OpenAIStoryDevelopmentProvider",
        lambda settings: Provider("openai"),
    )
    settings = PlanningSettings(
        model="anthropic:sonnet",
        development=DevelopmentSettings(models={"scene_writer": "openai:gpt-5.5"}),
    )

    provider = factory.build_story_development_provider(settings)
    provider.invoke_stage(
        {
            "stage": "scene_writer",
            "settings": {
                "provider": settings.provider_for_stage("scene_writer"),
                "model": settings.model_for_stage("scene_writer"),
            },
        },
        None,
    )

    assert calls == [("openai", "scene_writer")]


def test_openai_readiness_reports_missing_sdk_and_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    settings = PlanningSettings(model="openai:gpt-5.5")

    issues = check_story_development_readiness(settings)

    messages = [issue.message for issue in issues]
    assert any("openai-agents is required" in message for message in messages)
    assert "OPENAI_API_KEY is required for openai planning models" in messages


def test_openai_stage_provider_invokes_agents_sdk(monkeypatch, tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: OpenAI\n---\n\nSource.", encoding="utf-8")
    request = parse_story_file(story)
    captured = {}

    class Agent:
        def __init__(self, **kwargs):
            captured["agent_kwargs"] = kwargs

    class Result:
        final_output = {
            "stage": "producer",
            "summary": "OpenAI stage complete.",
            "data": {"source_type": "story"},
        }

    class Runner:
        @staticmethod
        def run_sync(agent, input, max_turns=None):
            captured["agent"] = agent
            captured["input"] = input
            captured["max_turns"] = max_turns
            return Result()

    monkeypatch.setitem(sys.modules, "agents", types.SimpleNamespace(Agent=Agent, Runner=Runner))
    provider = OpenAIStoryDevelopmentProvider(
        PlanningSettings(model="openai:gpt-5.5")
    )
    context = DevelopmentChainContext(request=request)

    response = provider.invoke_stage(
        {
            "stage": "producer",
            "system": "System prompt.",
            "input": '{"stage": "producer"}',
        },
        context,
    )

    assert response["structured_response"]["summary"] == "OpenAI stage complete."
    assert captured["agent_kwargs"]["model"] == "gpt-5.5"
    assert captured["input"] == '{"stage": "producer"}'
    assert captured["max_turns"] == 1


def test_openai_stage_provider_retries_raw_output_after_json_parse_failure(
    monkeypatch, tmp_path: Path
):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: OpenAI\n---\n\nSource.", encoding="utf-8")
    request = parse_story_file(story)
    captured = {"agents": []}

    class Agent:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            captured["agents"].append(kwargs)

    class Result:
        final_output = """
{
  "stage": "visual_director",
  "summary": "Visual pass complete.",
  "data": {"visuals": [], "characters": []}
}
"""

    class Runner:
        calls = 0

        @classmethod
        def run_sync(cls, agent, input):
            del agent, input
            cls.calls += 1
            if cls.calls == 1:
                raise ValueError('Invalid JSON when parsing {"stage":"visual_director","data":{"defaults"')
            return Result()

    monkeypatch.setitem(sys.modules, "agents", types.SimpleNamespace(Agent=Agent, Runner=Runner))
    provider = OpenAIStoryDevelopmentProvider(
        PlanningSettings(model="openai:gpt-5.5")
    )

    response = provider.invoke_stage(
        {
            "stage": "visual_director",
            "system": "System prompt.",
            "input": '{"stage": "visual_director"}',
        },
        DevelopmentChainContext(request=request),
    )

    assert response["output"].strip().startswith("{")
    assert Runner.calls == 2
    assert "output_type" in captured["agents"][0]
    assert "output_type" not in captured["agents"][1]
    assert "could not be parsed as JSON" in captured["agents"][1]["instructions"]


def test_development_chain_can_use_agentic_stages(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text(
        """---
title: Agentic Chain
target_duration: 45s
audience: students
constraints:
  - keep it simple
---

Light helps people understand what they can and cannot see.
""",
        encoding="utf-8",
    )
    request = parse_story_file(story)
    provider = _GenericStageProvider()

    developed = run_development_chain(
        request,
        settings=PlanningSettings(development=DevelopmentSettings(allow_deterministic_fallback=True)),
        stage_provider=provider,
        agentic_stages={"producer", "story_editor", "scene_writer", "visual_director", "sound_music_designer"},
    )

    assert [item["stage"] for item in provider.inputs] == [
        "producer",
        "story_editor",
        "scene_writer",
        "visual_director",
        "sound_music_designer",
    ]
    assert developed.development_brief["producer"]["source_type"] == "story"
    assert developed.frontmatter["development_method"] == "role_agent_pipeline"
    assert (tmp_path / "cache" / "development" / "01-producer.json").exists()


def test_scene_writer_quote_mark_repair_when_dossier_has_no_quotes(tmp_path: Path):
    request = StoryDevelopmentRequest(
        path=tmp_path / "story.md",
        frontmatter={},
        title="GitLab AI Restructure",
        body="",
        content_mode="news",
        format_profile="reported_update",
        reporting_cutoff="2026-06-09T07:26:03Z",
        research_dossier={
            "sources": [{"id": "source_01", "url": "https://example.test", "title": "Report"}],
            "claims": [{"id": "claim_01", "source_ids": ["source_01"], "status": "supported"}],
            "quotes": [],
        },
    )
    artifact = StageResult(
        "scene_writer",
        "ok",
        {
            "scenes": [
                {
                    "id": "scene_01",
                    "voiceover": 'GitLab describes this as an "agentic era" pivot.',
                    "voiceover_tts": "GitLab describes this as an “agentic era” pivot.",
                    "claim_ids": ["claim_01"],
                    "source_ids": ["source_01"],
                    "quote_ids": [],
                }
            ]
        },
    )

    repaired = _repair_scene_writer_unbacked_quote_marks(request, artifact)
    scene = repaired.data["scenes"][0]

    assert scene["voiceover"] == "GitLab describes this as an agentic era pivot."
    assert scene["voiceover_tts"] == "GitLab describes this as an agentic era pivot."
    assert scene["claim_ids"] == ["claim_01"]
    assert scene["source_ids"] == ["source_01"]
    assert "Repaired unbacked quote marks" in repaired.summary


def test_visual_director_receives_approved_media_context(tmp_path: Path):
    asset_dir = tmp_path / "assets"
    asset_dir.mkdir()
    (asset_dir / "market.mp4").write_bytes(b"placeholder")
    story = tmp_path / "story.md"
    story.write_text(
        """---
title: Media Context
reporting_cutoff: "2026-06-08"
research_dossier:
  media_candidates:
    - id: media-001
      kind: video
      url: https://example.test/market.mp4
      source_id: source-001
      caption: Dawn market footage.
      rights_status: licensed
media_approvals:
  media-001:
    decision: publishable
    rights_status: licensed
    local_path: assets/market.mp4
    available: true
    reviewed_by: producer
---

The market opened before dawn.
""",
        encoding="utf-8",
    )
    request = parse_story_file(story)
    provider = _GenericStageProvider()

    run_development_chain(
        request,
        settings=PlanningSettings(development=DevelopmentSettings(allow_deterministic_fallback=True)),
        stage_provider=provider,
        agentic_stages={"producer", "story_editor", "scene_writer", "visual_director", "sound_music_designer"},
    )

    visual_input = next(item for item in provider.inputs if item["stage"] == "visual_director")
    payload = json.loads(visual_input["input"])

    assert payload["media_context"]["production_assets"][0]["id"] == "media-001"
    assert payload["media_context"]["production_assets"][0]["local_path"] == "assets/market.mp4"
    assert payload["media_context"]["candidate_decisions"][0]["decision"] == "publishable"


def test_development_chain_resumes_from_completed_stage_cache(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text(
        """---
title: Resumed Chain
target_duration: 45s
audience: students
constraints:
  - keep it simple
---

Light helps people understand what they can and cannot see.
""",
        encoding="utf-8",
    )
    request = parse_story_file(story)
    first_provider = _GenericStageProvider()

    run_development_chain(
        request,
        settings=PlanningSettings(development=DevelopmentSettings(allow_deterministic_fallback=True)),
        stage_provider=first_provider,
        agentic_stages={"producer", "story_editor", "scene_writer", "visual_director", "sound_music_designer"},
    )
    (tmp_path / "cache" / "development" / "02-story-editor.json").unlink()
    second_provider = _GenericStageProvider()

    developed = run_development_chain(
        request,
        settings=PlanningSettings(development=DevelopmentSettings(allow_deterministic_fallback=True)),
        stage_provider=second_provider,
        agentic_stages={"producer", "story_editor", "scene_writer", "visual_director", "sound_music_designer"},
    )

    assert [item["stage"] for item in second_provider.inputs] == [
        "story_editor",
        "scene_writer",
        "visual_director",
        "sound_music_designer",
    ]
    assert developed.development_brief["producer"]["source_type"] == "story"


def test_agentic_script_assembly_preserves_staged_scene_count_and_characters(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text(
        """---
title: Agentic Assembly
---

This source is intentionally longer than two sentences. It should not be re-chunked by the legacy developer.
The staged script controls the final structure.
""",
        encoding="utf-8",
    )
    request = parse_story_file(story)

    developed = run_development_chain(
        request,
        settings=PlanningSettings(),
        stage_provider=_AgenticAssemblyStageProvider(),
        agentic_stages={
            "producer",
            "story_editor",
            "scene_writer",
            "visual_director",
            "sound_music_designer",
        },
    )

    assert [scene.id for scene in developed.scenes] == ["scene_01", "scene_02"]
    assert len(developed.scenes) == 2
    assert [character.id for character in developed.characters] == ["widow"]
    assert developed.scenes[1].characters == ("widow",)


def test_agentic_script_assembly_preserves_multi_visual_clips(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: Multi Visual\n---\n\nA short source.", encoding="utf-8")
    request = parse_story_file(story)

    developed = run_development_chain(
        request,
        settings=PlanningSettings(),
        stage_provider=_AgenticAssemblyStageProvider(),
        agentic_stages={
            "producer",
            "story_editor",
            "scene_writer",
            "visual_director",
            "sound_music_designer",
        },
    )

    scene = developed.scenes[1]
    assert scene.visual is None
    assert len(scene.visual_clips) == 2
    assert scene.visual_clips[0].prompt.startswith("Wide frame")
    assert scene.visual_clips[0].ken_burns == "slow_zoom_in"
    assert scene.visual_clips[0].anchor == "The choice was made"
    assert scene.visual_clips[0].shot_type == "establishing"
    assert scene.visual_clips[0].camera == {
        "move": "slow_push",
        "intensity": "subtle",
        "anchor": "horizon",
    }
    assert scene.visual_clips[0].grade["temperature"] == "warm"
    assert scene.visual_clips[0].edit["cut_style"] == "soft"
    assert scene.visual_clips[1].ken_burns == "hold"
    assert scene.visual_clips[1].fit == "contain"
    assert scene.transition_in == "dissolve"
    assert developed.ambience_cues[0].id == "gate-bed"
    assert developed.ambience_cues[0].start_scene_id == "scene_01"
    assert developed.ambience_cues[0].end_scene_id == "scene_02"
    assert developed.ambience_cues[0].mix.role == "ambience"

    rendered = render_developed_script(developed)
    assert "Visual Clips:" in rendered
    assert "ambience_cues:" in rendered
    document = parse_script(rendered, path=tmp_path / "script.md")
    assert len(document.scenes[1].visual_clips) == 2
    assert document.scenes[1].visual_clips[0].shot_type == "establishing"
    assert document.scenes[1].visual_clips[0].camera["anchor"] == "horizon"
    assert document.scenes[1].visual_clips[0].grade["grain"] == "fine"
    assert document.ambience_cues[0].id == "gate-bed"
    assert document.ambience_cues[0].starts_before_scene_sec == 0.4
    assert not [issue for issue in validate_script(document) if issue.level == "error"]


def test_role_agent_assembly_normalizes_visual_vocabulary_and_missing_characters(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: Visual Vocabulary\n---\n\nA short source.", encoding="utf-8")
    request = parse_story_file(story)

    developed = run_development_chain(
        request,
        settings=PlanningSettings(),
        stage_provider=_UnsupportedVisualVocabularyProvider(),
        agentic_stages={"producer", "story_editor", "scene_writer", "visual_director", "sound_music_designer"},
    )

    assert developed.scenes[0].transition_in == "fade"
    assert developed.scenes[0].visual_clips[0].ken_burns == "slow_zoom_in"
    assert developed.scenes[0].visual_clips[0].fit == "cover"
    assert developed.scenes[1].transition_in == "cut"
    assert developed.scenes[1].visual == "The jar remains full on the table."
    assert {character.id for character in developed.characters} == {"Elijah", "Widow"}

    rendered = render_developed_script(developed)
    document = parse_script(rendered, path=tmp_path / "script.md")
    assert not [issue for issue in validate_script(document) if issue.level == "error"]


def test_assemble_developed_script_repairs_numeric_audio_refs_for_story_scene_ids(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: Audio Refs\n---\n\nA short source.", encoding="utf-8")
    request = parse_story_file(story)
    context = DevelopmentChainContext(
        request=request,
        artifacts=(
            StageResult(
                stage="scene_writer",
                summary="Scenes drafted.",
                data={
                    "scenes": [
                        {"id": "scene-b1", "title": "One", "voiceover": "First."},
                        {"id": "scene-b2", "title": "Two", "voiceover": "Second."},
                    ]
                },
            ),
            StageResult(
                stage="visual_director",
                summary="Visuals drafted.",
                data={
                    "visuals": [
                        {
                            "scene_id": "scene-b1",
                            "clips": [
                                {
                                    "type": "still",
                                    "prompt": "First visual.",
                                    "anchor_text": "First.",
                                }
                            ],
                        },
                        {
                            "scene_id": "scene-b2",
                            "clips": [
                                {
                                    "type": "still",
                                    "prompt": "Second visual one.",
                                    "anchor_text": "Second.",
                                },
                                {
                                    "type": "still",
                                    "prompt": "Second visual two.",
                                    "anchor_text": "Second.",
                                },
                            ],
                        },
                    ],
                    "characters": [],
                },
            ),
            StageResult(
                stage="sound_music_designer",
                summary="Audio drafted.",
                data={
                    "music_arcs": [
                        {
                            "id": "music_01",
                            "start_scene_id": "scene_01",
                            "end_scene_id": "scene_02",
                            "prompt": "Quiet bed.",
                        }
                    ],
                    "ambience": [
                        {
                            "id": "amb_01",
                            "start_scene_id": "scene_01",
                            "end_scene_id": "scene_02",
                            "prompt": "Room tone.",
                        }
                    ],
                    "sfx": [
                        {
                            "id": "sfx_01",
                            "start_clip_id": "scene_02_clip_02",
                            "end_clip_id": "scene_02_clip_02",
                            "prompt": "Soft step.",
                        }
                    ],
                },
            ),
        ),
    )

    script = assemble_developed_script(context)

    assert [scene.id for scene in script.scenes] == ["scene_01", "scene_02"]
    assert script.music_arcs[0].start_scene_id == "scene_01"
    assert script.music_arcs[0].end_scene_id == "scene_02"
    assert script.ambience_cues[0].start_scene_id == "scene_01"
    assert script.ambience_cues[0].end_scene_id == "scene_02"
    assert script.sfx_cues[0].start_clip_id == "scene_02_clip_02"
    assert script.sfx_cues[0].end_clip_id == "scene_02_clip_02"
    assert validate_developed_script(script) == []


def test_role_agent_assembly_matches_visual_timing_by_anchor(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: Duplicate Beats\n---\n\nA short source.", encoding="utf-8")
    request = parse_story_file(story)

    developed = run_development_chain(
        request,
        settings=PlanningSettings(),
        stage_provider=_AnchorTimingProvider(),
        agentic_stages={"producer", "story_editor", "scene_writer", "visual_director", "sound_music_designer"},
    )

    assert [clip.anchor for clip in developed.scenes[0].visual_clips] == ["first", "second"]
    assert [clip.duration for clip in developed.scenes[0].visual_clips] == [None, None]
    assert [clip.anchor for clip in developed.scenes[1].visual_clips] == ["water", "bread"]
    assert [clip.duration for clip in developed.scenes[1].visual_clips] == [None, None]

    rendered = render_developed_script(developed)
    document = parse_script(rendered, path=tmp_path / "script.md")
    assert not [issue for issue in validate_script(document) if issue.level == "error"]


def test_development_chain_qa_reports_missing_role_artifacts(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text(
        """---
title: Doctor Failure
---

The lamp was lit at the door. A tired courier stopped beside it.
""",
        encoding="utf-8",
    )
    request = parse_story_file(story)

    context = DevelopmentChainContext(
        request=request,
        artifacts=(StageResult("producer", "ok", {}),),
        developed_script=DevelopedScript(
            title="Missing Roles",
            scenes=(DevelopedScene(id="S01", title="One", voiceover="One.", visual="Visual one."),),
        ),
    )

    report = run_chain_qa(context, PlanningSettings())

    assert report.ok is False
    assert any("missing development artifact" in error for error in report.errors)


def test_development_chain_qa_warns_on_generic_title_and_runtime_mismatch(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: Story\n---\n\nA short source.", encoding="utf-8")
    request = parse_story_file(story)
    script = DevelopedScript(
        title="Story",
        frontmatter={"target_duration": "8-12 minutes"},
        development_brief={"producer": {"target_word_count": 1300}},
        scenes=(
            DevelopedScene(
                id="S01",
                title="One",
                voiceover="A short narrated beat.",
                visual="A restrained visual.",
                audio_intent="voiceover_led",
            ),
        ),
    )
    context = DevelopmentChainContext(
        request=request,
        artifacts=(
            StageResult("producer", "ok", {}),
            StageResult("story_editor", "ok", {}),
            StageResult("scene_writer", "ok", {}),
            StageResult("visual_director", "ok", {}),
            StageResult("sound_music_designer", "ok", {}),
            StageResult("script_assembly", "ok", {}),
        ),
        developed_script=script,
    )

    report = run_chain_qa(context, PlanningSettings())

    assert report.ok is True
    assert any("script title is generic" in warning for warning in report.warnings)
    assert any("voiceover word count" in warning for warning in report.warnings)
    assert any("Expand scene voiceover" in recommendation for recommendation in report.recommendations)


def test_role_artifacts_do_not_block_chain_qa(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: Standards\n---\n\nA short source.", encoding="utf-8")
    request = parse_story_file(story)
    script = DevelopedScript(
        title="Standards",
        scenes=(
                DevelopedScene(
                    id="S01",
                    title="One",
                    voiceover="A framed interpretive sentence.",
                    visual="A restrained visual.",
                    audio_intent="voiceover_led",
                    duration="6s",
                ),
        ),
    )
    context = DevelopmentChainContext(
        request=request,
        artifacts=(
            StageResult("producer", "ok", {}),
            StageResult("story_editor", "ok", {}),
            StageResult("scene_writer", "ok", {}),
            StageResult("visual_director", "ok", {}),
            StageResult("sound_music_designer", "ok", {}),
            StageResult("script_assembly", "ok", {}),
        ),
        developed_script=script,
    )

    report = run_chain_qa(context, PlanningSettings())

    assert report.ok is True
    assert not report.errors
    assert not report.warnings


def test_validate_developed_script_rejects_motion_visual_clip_type():
    script = DevelopedScript(
        title="Motion Budget",
        scenes=(
            DevelopedScene(
                id="scene-01",
                title="Clip Motion",
                voiceover="The light moved.",
                visual="Fallback visual.",
                visual_clips=(
                    VisualClip(
                        type="motion",
                        prompt="Source still.",
                        motion="Slow push toward the window.",
                        anchor="The light moved",
                    ),
                ),
            ),
            DevelopedScene(
                id="scene-02",
                title="Still Scene",
                voiceover="Everything else held.",
                visual="Still image.",
            ),
        ),
    )
    settings = PlanningSettings(
        development=DevelopmentSettings(
            budgets=DevelopmentBudgetsSettings(
                motion_scenes=DevelopmentBudgetSettings(mode="exact", count=1),
            )
        )
    )

    errors = validate_developed_script(script, settings=settings)

    assert "scene-01 visual clip 1 has unsupported type 'motion'" in errors


def test_developed_script_output_schema_preserves_video_priority_and_remaining_media_decision_fields(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: Schema Video\n---\n\nA short source.", encoding="utf-8")
    request = parse_story_file(story)

    script = developed_script_from_output(
        {
            "title": "Schema Video",
            "scenes": [
                {
                    "id": "scene-01",
                    "title": "Market",
                    "voiceover": "The market opened before dawn.",
                    "visual_clips": [
                            {
                                "type": "video",
                                "prompt": "Market keyframe.",
                                "motion": "Slow handheld move through the market.",
                                "selection_reason": "The scene needs environmental motion.",
                                "fallback_media_type": "still",
                                "cost_priority": "high",
                            }
                    ],
                    "production_priority": {
                        "motion": 2,
                        "video": 8,
                        "music": 1,
                        "sfx": 0,
                        "reason": "Video carries the scene.",
                    },
                }
            ],
        },
        request=request,
        provider="test",
        model="unit",
    )

    scene = script.scenes[0]
    clip = scene.visual_clips[0]
    assert scene.production_priority.motion == 2
    assert scene.production_priority.video == 8
    assert clip.selection_reason == "The scene needs environmental motion."
    assert clip.fallback_media_type == "still"
    assert clip.cost_priority == "high"


def test_validate_developed_script_requires_motion_prompt_for_generated_video_clip():
    script = DevelopedScript(
        title="Video Prompt",
        scenes=(
            DevelopedScene(
                id="scene-01",
                title="Clip Video",
                voiceover="The market opened.",
                visual_clips=(
                    VisualClip(
                        type="video",
                        prompt="Cinematic dawn market street.",
                        anchor="market opened",
                    ),
                ),
            ),
        ),
    )

    errors = validate_developed_script(script)

    assert (
        "scene-01 visual clip 1 type 'video' requires a motion prompt for generated video"
        in errors
    )


def test_validate_developed_script_allows_source_video_without_motion_prompt():
    script = DevelopedScript(
        title="Source Video",
        scenes=(
            DevelopedScene(
                id="scene-01",
                title="Interview",
                voiceover="The witness spoke.",
                visual_clips=(
                    VisualClip(
                        type="video",
                        prompt="Interview footage.",
                        source_path="assets/video/interview.mp4",
                        anchor="witness spoke",
                    ),
                ),
            ),
        ),
    )

    errors = validate_developed_script(script)

    assert not [error for error in errors if "type 'video' requires a motion prompt" in error]


def test_assemble_developed_script_preserves_video_visual_clip(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: Video Assembly\n---\n\nA source story.", encoding="utf-8")
    request = parse_story_file(story)
    context = DevelopmentChainContext(request=request)
    for stage in ("producer", "story_editor", "scene_writer", "visual_director", "sound_music_designer"):
        payload = _default_stage_payload(stage)
        if stage == "scene_writer":
            payload["data"]["scenes"][0]["production_priority"] = {
                "motion": 1,
                "video": 9,
                "music": 2,
                "sfx": 3,
                "reason": "Video carries this beat.",
            }
        if stage == "visual_director":
            payload["data"]["visuals"][0]["clips"][0] = {
                "type": "video",
                "prompt": "A cinematic dawn market keyframe.",
                "motion": "Slow handheld movement through the market as shutters open.",
                "anchor_text": "The lamp was lit",
                "visual_intent": "Use generated video for the most kinetic beat.",
                "fit": "trim",
                "priority": "high",
                "selection_reason": "The beat needs environmental motion and is worth generated video.",
                "fallback_media_type": "still",
                "cost_priority": "high",
            }
        context = context.add(StageResult(payload["stage"], payload["summary"], payload["data"]))

    script = assemble_developed_script(context)
    rendered = render_developed_script(script)

    clip = script.scenes[0].visual_clips[0]
    assert clip.type == "video"
    assert clip.fit == "trim"
    assert clip.selection_reason == "The beat needs environmental motion and is worth generated video."
    assert clip.fallback_media_type == "still"
    assert clip.cost_priority == "high"
    assert script.scenes[0].production_priority.video == 9
    assert script.scenes[0].production_priority.motion == 1
    assert "type: video" in rendered
    assert "ideal_media_type" not in rendered
    assert "fallback_media_type: still" in rendered
    assert "motion: Slow handheld movement through the market as shutters open." in rendered


def test_validate_developed_script_counts_video_visual_clip_budget():
    script = DevelopedScript(
        title="Video Budget",
        scenes=(
            DevelopedScene(
                id="scene-01",
                title="Clip Video",
                voiceover="The market opened.",
                visual_clips=(
                    VisualClip(
                        type="video",
                        prompt="Cinematic dawn market street.",
                        motion="Slow handheld movement through the street.",
                        anchor="market opened",
                    ),
                ),
            ),
        ),
    )
    settings = PlanningSettings(
        development=DevelopmentSettings(
            visual_strategy=DevelopmentVisualStrategySettings(
                video=DevelopmentMediaStrategySettings(mode="selective", target_per_episode=0),
            )
        )
    )

    errors = validate_developed_script(script, settings=settings)

    assert "budget exceeded for video_clips: expected at most 0, got 1" in errors


def test_normalize_developed_script_budgets_prunes_low_priority_video_clip():
    script = DevelopedScript(
        title="Video Pruning",
        scenes=(
            DevelopedScene(
                id="scene-01",
                title="Low Video",
                voiceover="The hallway stayed quiet.",
                production_priority=ProductionPriority(video=2),
                visual_clips=(
                    VisualClip(
                        type="video",
                        prompt="Quiet hallway keyframe.",
                        motion="Subtle drift down the hallway.",
                        anchor="hallway stayed quiet",
                        priority="low",
                        fit="trim",
                    ),
                ),
            ),
            DevelopedScene(
                id="scene-02",
                title="High Video",
                voiceover="The doors opened into the market.",
                production_priority=ProductionPriority(video=9),
                visual_clips=(
                    VisualClip(
                        type="video",
                        prompt="Market doors keyframe.",
                        motion="The camera moves through opening doors into morning market activity.",
                        anchor="doors opened",
                        priority="low",
                        fit="trim",
                    ),
                ),
            ),
        ),
    )
    settings = PlanningSettings(
        development=DevelopmentSettings(
            visual_strategy=DevelopmentVisualStrategySettings(
                video=DevelopmentMediaStrategySettings(mode="selective", target_per_episode=1),
            )
        )
    )

    normalized = normalize_developed_script_budgets(script, settings=settings)

    assert normalized.scenes[0].visual_clips[0].type == "still"
    assert normalized.scenes[0].visual_clips[0].motion is None
    assert normalized.scenes[0].visual_clips[0].fit == "cover"
    assert normalized.scenes[0].visual_clips[0].fallback_media_type == "still"
    assert (
        normalized.scenes[0].visual_clips[0].selection_reason
        == "Downgraded to still by media budget normalization."
    )
    assert normalized.scenes[1].visual_clips[0].type == "video"


def test_validate_developed_script_accepts_underscore_sfx_clip_refs():
    script = DevelopedScript(
        title="Widow",
        scenes=(
            DevelopedScene(
                id="scene_01",
                title="Gate",
                voiceover="She gathered sticks.",
                visual_clips=(
                    VisualClip(
                        type="still",
                        prompt="Widow gathering sticks near the gate.",
                        id="scene-01-clip-01",
                        anchor="gathered sticks",
                    ),
                ),
            ),
        ),
        sfx_cues=(
            SfxCue(
                id="sfx_01_sticks",
                prompt="Brittle sticks lifted from dust.",
                start_clip_id="scene_01_clip_01",
                end_clip_id="scene_01_clip_01",
            ),
        ),
    )

    errors = validate_developed_script(script)

    assert not [error for error in errors if "sfx cue" in error]


def test_validate_developed_script_rejects_unknown_ambience_scene():
    script = DevelopedScript(
        title="Widow",
        scenes=(
            DevelopedScene(
                id="scene_01",
                title="Gate",
                voiceover="She gathered sticks.",
                visual="Widow gathering sticks near the gate.",
            ),
        ),
        ambience_cues=(
            AmbienceCue(
                id="missing-bed",
                prompt="Distant wind.",
                start_scene_id="scene_02",
            ),
        ),
    )

    errors = validate_developed_script(script)

    assert "ambience cue 'missing-bed' references unknown start scene 'scene_02'" in errors


def test_agentic_script_assembly_renders_sfx_clip_refs_with_underscores(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("A widow gathers sticks.", encoding="utf-8")
    request = parse_story_file(story)
    context = DevelopmentChainContext(request=request)
    for stage in ("producer", "story_editor", "scene_writer", "visual_director"):
        context = context.add(StageResult(stage, "ok", _default_stage_payload(stage)["data"]))
    context = context.add(
        StageResult(
            "sound_music_designer",
            "ok",
            {
                "sfx": [
                    {
                        "id": "sfx_01",
                        "prompt": "Dry wind.",
                        "start_clip_id": "scene-01-clip-01",
                        "end_clip_id": "scene-01-clip-03",
                    }
                ],
                "music_arcs": [],
            },
        )
    )

    script = assemble_developed_script(context)

    assert script.sfx_cues[0].start_clip_id == "scene_01_clip_01"
    assert script.sfx_cues[0].end_clip_id == "scene_01_clip_03"


def test_agentic_script_assembly_repairs_mojibake_unicode(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("A widow's story.", encoding="utf-8")
    request = parse_story_file(story)
    context = DevelopmentChainContext(request=request)
    context = context.add(StageResult("producer", "ok", _default_stage_payload("producer")["data"]))
    context = context.add(StageResult("story_editor", "ok", _default_stage_payload("story_editor")["data"]))
    context = context.add(
        StageResult(
            "scene_writer",
            "ok",
            {
                "scenes": [
                    {
                        "id": "scene-01",
                        "title": "Widow\u00e2\u20ac\u2122s Choice",
                        "duration_target": "12s",
                        "characters": ["Widow\u00e2\u20ac\u2122s Son"],
                        "voiceover": "The jar is nearly empty \u00e2\u20ac\u201d but it is not done.",
                        "voiceover_direction": "Pause after \u00e2\u20ac\u0153empty\u00e2\u20ac\u009d.",
                    }
                ]
            },
        )
    )
    context = context.add(
        StageResult(
            "visual_director",
            "ok",
            {
                "characters": [
                    {
                        "id": "widow-son",
                        "name": "Widow\u00e2\u20ac\u2122s Son",
                        "prompt": "Reference portrait of the widow\u00e2\u20ac\u2122s son.",
                    }
                ],
                "visuals": [
                    {
                        "scene_id": "scene-01",
                        "transition_in": "fade",
                        "clips": [
                            {
                                "type": "still",
                                "prompt": "A clay jar \u00e2\u20ac\u201d almost empty.",
                                "anchor": "jar is nearly empty",
                            }
                        ],
                    }
                ],
            },
        )
    )
    context = context.add(StageResult("sound_music_designer", "ok", {"sfx": [], "music_arcs": []}))

    script = assemble_developed_script(context)
    rendered = render_developed_script(script)

    assert script.scenes[0].title == "Widow\u2019s Choice"
    assert script.scenes[0].voiceover == "The jar is nearly empty \u2014 but it is not done."
    assert script.scenes[0].voiceover_direction == "Pause after \u201cempty\u201d."
    assert script.scenes[0].characters == ("Widow's Son",)
    assert script.characters[0].name == "Widow\u2019s Son"
    assert script.scenes[0].visual_clips[0].prompt == "A clay jar \u2014 almost empty."
    assert "\u2014" in rendered
    assert "\\u2014" not in rendered
    assert "\u00e2\u20ac" not in rendered


def test_agentic_script_assembly_normalizes_scene_level_sfx_clip_refs(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("A widow gathers sticks.", encoding="utf-8")
    request = parse_story_file(story)
    context = DevelopmentChainContext(request=request)
    for stage in ("producer", "story_editor", "scene_writer", "visual_director"):
        context = context.add(StageResult(stage, "ok", _default_stage_payload(stage)["data"]))
    context = context.add(
        StageResult(
            "sound_music_designer",
            "ok",
            {
                "sfx": [
                    {
                        "id": "sfx_01_dry_gate_wind_sticks",
                        "prompt": "Dry wind and sticks.",
                        "start_clip_id": "scene_01",
                        "end_clip_id": "scene_01",
                    }
                ],
                "music_arcs": [],
            },
        )
    )

    script = assemble_developed_script(context)
    errors = validate_developed_script(script)
    rendered = render_developed_script(script)
    document = parse_script(rendered, path=tmp_path / "script.md")
    rendered_errors = [issue.message for issue in validate_script(document) if issue.level == "error"]

    assert script.sfx_cues[0].start_clip_id == "scene_01_clip_01"
    assert script.sfx_cues[0].end_clip_id == "scene_01_clip_01"
    assert not [error for error in errors if "sfx cue" in error]
    assert not [error for error in rendered_errors if "sfx cue" in error]


def test_motion_budget_repair_preserves_visual_when_scene_only_has_motion_clips(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: Motion Repair\n---\n\nA short source.", encoding="utf-8")
    request = parse_story_file(story)

    developed = run_development_chain(
        request,
        settings=PlanningSettings(
            development=DevelopmentSettings(
                budgets=DevelopmentBudgetsSettings(
                    motion_scenes=DevelopmentBudgetSettings(mode="max", count=0),
                )
            )
        ),
        stage_provider=_UnsupportedVisualVocabularyProvider(),
        agentic_stages={"producer", "story_editor", "scene_writer", "visual_director", "sound_music_designer"},
    )

    assert developed.scenes[0].visual_clips[0].type == "still"
    assert developed.scenes[0].visual_clips[0].prompt == "The widow and Elijah at the gate."
    assert developed.quality_check["chain_qa"]["ok"] is True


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


def test_validate_developed_script_requires_top_level_character_designs():
    script = DevelopedScript(
        title="Characters",
        scenes=(
            DevelopedScene(
                id="scene-01",
                title="One",
                voiceover="One.",
                visual="Visual one.",
                characters=("widow",),
            ),
        ),
    )

    errors = validate_developed_script(script)

    assert "top-level characters missing for scene character ids: 'widow'" in errors


def test_rendered_script_allows_audio_intent_without_voiceover():
    script = DevelopedScript(
        title="Silent Beat",
        scenes=(
            DevelopedScene(
                id="scene-01",
                title="Hold",
                voiceover=None,
                audio_intent="music_only",
                visual="Still frame of a waiting doorway.",
                notes="Let the score carry the beat.",
            ),
        ),
    )

    rendered = render_developed_script(script)
    document = parse_script(rendered)
    issues = validate_script(document)

    assert "Audio Intent:" not in rendered
    assert document.scenes[0].voiceover is None
    assert not [issue for issue in issues if issue.level == "error"]


def test_rendered_script_preserves_visual_clips():
    script = DevelopedScript(
        title="Clip Scene",
        scenes=(
            DevelopedScene(
                id="scene-01",
                title="Sequence",
                voiceover="A short narrated beat.",
                visual_clips=(
                    VisualClip(
                        type="still",
                        prompt="Wide establishing still of the courtyard.",
                        duration="4s",
                        shot_type="establishing",
                        edit={
                            "emphasis": "medium",
                            "hold_after_sec": 0.0,
                            "silence_after_sec": 0.0,
                            "cut_style": "soft",
                        },
                        camera={
                            "move": "slow_push",
                            "intensity": "subtle",
                            "anchor": "horizon",
                        },
                        grade={
                            "temperature": "neutral",
                            "contrast": "normal",
                            "saturation": "restrained",
                            "vignette": "subtle",
                            "grain": "none",
                        },
                    ),
                    VisualClip(
                        type="still",
                        prompt="Close still of the waiting hands.",
                        duration="3s",
                    ),
                ),
            ),
        ),
    )

    rendered = render_developed_script(script)
    document = parse_script(rendered)

    assert "Visual Clips:" in rendered
    assert "Visual:\n" not in rendered
    assert len(document.scenes[0].visual_clips) == 2
    assert document.scenes[0].visual is None
    assert document.scenes[0].visual_clips[0].prompt.startswith("Wide establishing")
    assert document.scenes[0].visual_clips[0].shot_type == "establishing"
    assert document.scenes[0].visual_clips[0].camera["anchor"] == "horizon"
    assert document.scenes[0].visual_clips[0].grade["temperature"] == "neutral"
    assert document.scenes[0].visual_clips[0].edit["cut_style"] == "soft"


def test_rendered_script_preserves_motion_visual_clip():
    script = DevelopedScript(
        title="Motion Clip Scene",
        scenes=(
            DevelopedScene(
                id="scene-01",
                title="Lift",
                voiceover="The light opened over the room.",
                visual_clips=(
                    VisualClip(
                        type="motion",
                        prompt="Sunlit room seen from the doorway, cinematic still source.",
                        motion="Slow push toward the opening window light.",
                        duration="5s",
                        anchor="The light opened",
                    ),
                ),
            ),
        ),
    )

    rendered = render_developed_script(script)
    document = parse_script(rendered)

    clip = document.scenes[0].visual_clips[0]
    assert clip.type == "motion"
    assert clip.motion == "Slow push toward the opening window light."
    assert clip.anchor == "The light opened"


def test_rendered_script_preserves_visual_grammar():
    script = DevelopedScript(
        title="Visual Grammar",
        scenes=(
            DevelopedScene(
                id="scene-01",
                title="Hold",
                voiceover="The room waited.",
                visual="A still room with a single shaft of light.",
                visual_ken_burns="subtle_zoom_in",
                visual_fit="contain",
                transition_in="fade",
            ),
            DevelopedScene(
                id="scene-02",
                title="Sequence",
                voiceover="First he waited. Then the door opened.",
                visual_clips=(
                    VisualClip(
                        type="still",
                        prompt="A quiet doorway.",
                        anchor="First he waited",
                        ken_burns="pan_right",
                        fit="cover",
                    ),
                    VisualClip(
                        type="still",
                        prompt="The open doorway.",
                        anchor="door opened",
                        ken_burns="hold",
                        fit="contain",
                    ),
                ),
                transition_in="dissolve",
            ),
        ),
    )

    rendered = render_developed_script(script)
    document = parse_script(rendered)
    issues = validate_script(document)

    assert document.scenes[0].visual_ken_burns == "subtle_zoom_in"
    assert document.scenes[0].visual_fit == "contain"
    assert document.scenes[0].transition_in == "fade"
    assert document.scenes[1].transition_in == "dissolve"
    assert document.scenes[1].visual_clips[0].ken_burns == "pan_right"
    assert document.scenes[1].visual_clips[0].fit == "cover"
    assert not [issue for issue in issues if issue.level == "error"]


def test_rendered_script_preserves_voice_timing_metadata():
    script = DevelopedScript(
        title="Voice Timing",
        scenes=(
            DevelopedScene(
                id="scene-01",
                title="Timed",
                voiceover="The room waited. Then the door opened.",
                estimated_voiceover_duration="4s",
                voice_profile="configured_voice",
                timing_risk="long_scene_may_need_additional_visual_beats",
                visual_clips=(
                    VisualClip(
                        type="still",
                        prompt="A quiet room.",
                        anchor="A quiet room",
                    ),
                    VisualClip(
                        type="still",
                        prompt="An open door.",
                        anchor="An open door",
                    ),
                ),
            ),
        ),
    )

    rendered = render_developed_script(script)
    document = parse_script(rendered)
    issues = validate_script(document)

    assert "Estimated Voiceover Duration:" not in rendered
    assert "Voice Profile:" not in rendered
    assert "Timing Risk:" not in rendered
    assert document.scenes[0].visual_clips[1].anchor == "An open door"
    assert not [issue for issue in issues if issue.level == "error"]

def test_validate_developed_script_rejects_voiceover_mismatch_for_audio_intent():
    script = DevelopedScript(
        title="Audio Intent",
        scenes=(
            DevelopedScene(
                id="scene-01",
                title="Silent Hold",
                voiceover="This should not be here.",
                audio_intent="silence",
                visual="A held empty room.",
            ),
        ),
    )

    errors = validate_developed_script(script)

    assert "scene-01 audio_intent silence should not include voiceover" in errors


def test_validate_developed_script_requires_timing_metadata_for_multi_clip_voiceover_scene():
    script = DevelopedScript(
        title="Timing",
        scenes=(
            DevelopedScene(
                id="scene-01",
                title="Narrated Beat",
                voiceover="He waited for years. Then everything changed.",
                visual="Fallback visual.",
                visual_clips=(
                    VisualClip(type="still", prompt="First image."),
                    VisualClip(type="still", prompt="Second image.", anchor="everything changed"),
                ),
            ),
        ),
    )

    errors = validate_developed_script(script)

    assert "scene-01 visual clip 1 needs duration or anchor for timing alignment" in errors


def test_rendered_script_rejects_multi_clip_silent_scene_without_durations():
    script = DevelopedScript(
        title="Silent Clips",
        scenes=(
            DevelopedScene(
                id="scene-01",
                title="Silent Passage",
                voiceover=None,
                audio_intent="music_only",
                visual="Fallback visual.",
                visual_clips=(
                    VisualClip(type="still", prompt="First image."),
                    VisualClip(type="still", prompt="Second image.", duration="3s"),
                ),
            ),
        ),
    )

    rendered = render_developed_script(script)
    document = parse_script(rendered)
    issues = validate_script(document)

    assert any(
        "visual clip 1 needs explicit duration when the scene has no Voiceover" in issue.message
        for issue in issues
    )


def test_rendered_script_allows_multiple_motion_clips_per_scene():
    script = DevelopedScript(
        title="Too Much Motion",
        scenes=(
            DevelopedScene(
                id="scene-01",
                title="Overdirected",
                voiceover="The room changed twice.",
                visual="Fallback visual.",
                visual_clips=(
                    VisualClip(
                        type="motion",
                        prompt="First source still.",
                        motion="Slow drift left.",
                        anchor="The room",
                    ),
                    VisualClip(
                        type="motion",
                        prompt="Second source still.",
                        motion="Slow drift right.",
                        anchor="changed twice",
                    ),
                ),
            ),
        ),
    )

    rendered = render_developed_script(script)
    document = parse_script(rendered)
    issues = validate_script(document)

    assert not any("motion clips; keep at most one motion clip per scene" in issue.message for issue in issues)


def test_rendered_script_uses_unlimited_visual_clip_budget(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: Unlimited Clips\n---\n\nSource story.", encoding="utf-8")
    request = parse_story_file(story)
    settings = PlanningSettings(
        development=DevelopmentSettings(
            budgets=DevelopmentBudgetsSettings(
                still_clips_per_scene=DevelopmentBudgetSettings(mode="max", count=-1),
            )
        )
    )
    script = DevelopedScript(
        title="Unlimited Clips",
        scenes=(
            DevelopedScene(
                id="scene_07",
                title="Dense Scene",
                voiceover=" ".join(f"beat {index}" for index in range(1, 9)),
                visual_clips=tuple(
                    VisualClip(
                        id=f"scene_07_clip_{index:02d}",
                        type="still",
                        prompt=f"Visual beat {index}.",
                        anchor=f"beat {index}",
                    )
                    for index in range(1, 9)
                ),
            ),
        ),
    )

    errors = validate_rendered_script(script, request=request, settings=settings)

    assert not any("Visual Clips" in error and "or fewer" in error for error in errors)


def test_normalize_developed_script_trims_visual_clips_to_configured_max():
    settings = PlanningSettings(
        development=DevelopmentSettings(
            budgets=DevelopmentBudgetsSettings(
                still_clips_per_scene=DevelopmentBudgetSettings(mode="max", count=6),
            )
        )
    )
    script = DevelopedScript(
        title="Trim Clips",
        scenes=(
            DevelopedScene(
                id="scene_07",
                title="Dense Scene",
                voiceover=" ".join(f"beat {index}" for index in range(1, 9)),
                visual_clips=tuple(
                    VisualClip(
                        id=f"scene_07_clip_{index:02d}",
                        type="still",
                        prompt=f"Visual beat {index}.",
                        anchor=f"beat {index}",
                    )
                    for index in range(1, 9)
                ),
                sfx_start_clip_id="scene_07_clip_08",
                sfx_end_clip_id="scene_07_clip_07",
            ),
        ),
        sfx_cues=(
            SfxCue(
                id="sfx_01",
                prompt="A small accent.",
                start_clip_id="scene_07_clip_08",
                end_clip_id="scene_07_clip_07",
            ),
        ),
    )

    normalized = normalize_developed_script_budgets(script, settings=settings)

    assert len(normalized.scenes[0].visual_clips) == 6
    assert normalized.scenes[0].sfx_start_clip_id == "scene_07_clip_06"
    assert normalized.scenes[0].sfx_end_clip_id == "scene_07_clip_06"
    assert normalized.sfx_cues[0].start_clip_id == "scene_07_clip_06"
    assert normalized.sfx_cues[0].end_clip_id == "scene_07_clip_06"
    assert not any("visual clips" in error and "or fewer" in error for error in validate_developed_script(normalized, settings=settings))
