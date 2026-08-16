from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from obify.agents import AgentInput, AgentRegistry, AgentResult
from obify.app.projects import load_project_config
from obify.app.cli.main import cli
from obify.characters import load_character_registry
from obify.domain import (
    AssetPlan,
    AssetRequest,
    Clip,
    ClipPlan,
    EpisodePlan,
    ScenePlan,
    TimingPlan,
)
from obify.pipeline import PipelineContext, PipelineState
from obify.pipeline.stages import CharacterPlanningStage, VisualStage
from obify.pipeline.stages.prepare.visual_stage import VisualStageError


def _clip_state(*clips: Clip) -> PipelineState:
    scene_ids = tuple(dict.fromkeys(clip.scene_id for clip in clips))
    return PipelineState(
        episode=EpisodePlan(episode_id="episode-001", title="Currency Gap Test"),
        scenes=tuple(
            ScenePlan(scene_id=scene_id, title=scene_id, narration="Scene narration.")
            for scene_id in scene_ids
        ),
        timing=TimingPlan(duration_sec=max(clip.end_sec for clip in clips)),
        clips=ClipPlan(clips=clips),
    )


def test_explicit_empty_cast_overrides_named_episode_candidate(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={"characters": {"episode": {"elijah": {"description": "A prophet."}}}},
    )
    state = _clip_state(
        Clip(
            clip_id="clip-001",
            scene_id="scene-001",
            start_sec=0.0,
            end_sec=4.0,
            narration="Elijah waits beside the brook.",
            visual_brief="Elijah in a rocky wilderness.",
            metadata={
                "candidate_character_ids": ("elijah",),
                "visible_character_ids": (),
            },
        )
    )

    result = VisualStage().run(context, state)

    request = result.assets.requests[0]  # type: ignore[union-attr]
    assert request.metadata["candidate_character_ids"] == ("elijah",)
    assert request.metadata["visible_character_ids"] == ()
    assert request.metadata["character_ids"] == ()


def test_channel_character_is_not_cast_from_viewer_language(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={
            "characters": {
                "channel": {
                    "viewer": {
                        "description": "Recurring audience stand-in.",
                        "aliases": ["you", "the viewer"],
                    }
                }
            }
        },
    )
    state = _clip_state(
        Clip(
            clip_id="clip-001",
            scene_id="scene-001",
            start_sec=0.0,
            end_sec=4.0,
            narration="You can see why the viewer loses money here.",
            visual_brief="A clean exchange-rate diagram with two currencies.",
            metadata={"candidate_character_ids": ("viewer",)},
        )
    )

    request = VisualStage().run(context, state).assets.requests[0]  # type: ignore[union-attr]

    assert request.metadata["visible_character_ids"] == ()


def test_named_episode_character_can_be_inferred_without_visual_director(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={"characters": {"episode": {"elijah": {"description": "A prophet."}}}},
    )
    state = _clip_state(
        Clip(
            clip_id="clip-001",
            scene_id="scene-001",
            start_sec=0.0,
            end_sec=4.0,
            narration="Elijah waits beside the brook.",
            visual_brief="Elijah in a rocky wilderness.",
        )
    )

    request = VisualStage().run(context, state).assets.requests[0]  # type: ignore[union-attr]

    assert request.metadata["visible_character_ids"] == ("elijah",)


class _CurrencyGapVisualAgent:
    name = "currency_gap_visual_director"
    role = "visual_director"

    def run(self, inputs: AgentInput) -> AgentResult:
        directions = []
        for clip in inputs.context["clips"]:
            cast = ["viewer"] if clip["clip_id"] == "clip-hook" else []
            directions.append(
                {
                    "clip_id": clip["clip_id"],
                    "prompt": clip["visual_brief"],
                    "visible_character_ids": cast,
                    "asset_action": "generate",
                }
            )
        return AgentResult(intent={"clip_directions": directions}, confidence=0.95)


def _currency_gap_settings() -> dict:
    return {
        "characters": {
            "channel": {
                "viewer": {
                    "description": "Recurring audience stand-in for cross-border money stories.",
                    "traits": ["ordinary", "thoughtful"],
                    "wardrobe": "plain everyday clothes",
                }
            }
        },
        "visual_identity": {
            "preset": "illustrated_documentary",
            "variant": "psychological_explainer",
            "art_direction": {
                "medium": "mature editorial documentary illustration",
                "character_style": "stylized semi-realistic people only when a human is cast",
                "linework": "crisp black ink outlines",
                "lighting": "cinematic contrast with soft shadow depth",
                "palette": "white, charcoal, muted blue, and currency green",
                "composition": "concept-first editorial frames with clean negative space",
            },
            "channel_rules": {
                "no_readable_text": True,
                "use_symbolic_props": True,
                "avoid": ["childish cartoon", "cluttered text"],
            },
        },
    }


def test_currency_gap_casts_only_hook_and_keeps_one_visual_language(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings=_currency_gap_settings(),
    )
    state = _clip_state(
        Clip(
            clip_id="clip-hook",
            scene_id="scene-001",
            start_sec=0.0,
            end_sec=4.0,
            narration="You check the transfer before rent is due.",
            visual_brief="The viewer checks a banking app at a kitchen table.",
            metadata={"candidate_character_ids": ("viewer",)},
        ),
        Clip(
            clip_id="clip-diagram",
            scene_id="scene-001",
            start_sec=4.0,
            end_sec=8.0,
            narration="The fee changes the effective exchange rate.",
            visual_brief="A character-free exchange-rate diagram using coins and arrows.",
            metadata={"candidate_character_ids": ("viewer",)},
        ),
        Clip(
            clip_id="clip-map",
            scene_id="scene-001",
            start_sec=8.0,
            end_sec=12.0,
            narration="The money crosses two banking systems.",
            visual_brief="A character-free map and transfer receipt object shot.",
            metadata={"candidate_character_ids": ("viewer",)},
        ),
    )

    result = VisualStage(agents=AgentRegistry(agents={}).with_agent(_CurrencyGapVisualAgent())).run(
        context, state
    )
    requests = result.assets.requests  # type: ignore[union-attr]

    assert [request.metadata["visible_character_ids"] for request in requests] == [
        ("viewer",),
        (),
        (),
    ]
    contracts = [request.metadata["visual_language"] for request in requests]
    assert contracts[0] == contracts[1] == contracts[2]
    assert "mature editorial documentary illustration" in contracts[0]["style_anchor"]
    assert "childish cartoon" in contracts[0]["negative_constraints"]
    assert (
        "readable text, labels, captions, logos, and watermarks"
        in contracts[0]["negative_constraints"]
    )
    assert "human rendering:" in requests[0].prompt
    assert "human rendering:" not in requests[1].prompt
    assert "human rendering:" not in requests[2].prompt


def test_character_planning_cannot_reintroduce_upstream_candidate(tmp_path: Path) -> None:
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    scene_id="scene-001",
                    prompt="Viewer hook.",
                    metadata={
                        "stage": "visual",
                        "clip_id": "clip-hook",
                        "candidate_character_ids": ("viewer",),
                        "visible_character_ids": ("viewer",),
                        "character_ids": ("viewer",),
                    },
                ),
                AssetRequest(
                    request_id="visual-002",
                    kind="image",
                    scene_id="scene-001",
                    prompt="Character-free diagram.",
                    metadata={
                        "stage": "visual",
                        "clip_id": "clip-diagram",
                        "candidate_character_ids": ("viewer",),
                        "visible_character_ids": (),
                        "character_ids": (),
                    },
                ),
            )
        )
    )
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
    )

    result = CharacterPlanningStage().run(context, state)

    appearances = result.artifacts["character_appearances"]["appearances"]
    assert [(item.character_id, item.request_id) for item in appearances] == [
        ("viewer", "visual-001")
    ]
    assert result.assets.requests[1].metadata["visible_character_ids"] == ()  # type: ignore[union-attr]
    assert result.artifacts["character_appearances"]["metadata"]["clip_counts"] == {"viewer": 1}


def test_unknown_visual_director_character_id_becomes_generic_extra(
    tmp_path: Path,
) -> None:
    class _UnknownCastAgent(_CurrencyGapVisualAgent):
        def run(self, inputs: AgentInput) -> AgentResult:
            clip = inputs.context["clips"][0]
            return AgentResult(
                intent={
                    "clip_directions": [
                        {
                            "clip_id": clip["clip_id"],
                            "prompt": clip["visual_brief"],
                            "visible_character_ids": ["unknown_person"],
                        }
                    ]
                },
                confidence=0.9,
            )

    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={**_currency_gap_settings(), "agents": {"fallback_policy": "block"}},
    )
    state = _clip_state(
        Clip(
            clip_id="clip-001",
            scene_id="scene-001",
            start_sec=0.0,
            end_sec=4.0,
            visual_brief="A clean object shot.",
        )
    )

    request = VisualStage(agents=AgentRegistry(agents={}).with_agent(_UnknownCastAgent())).run(
        context, state
    ).assets.requests[0]  # type: ignore[union-attr]

    assert request.metadata["visible_character_ids"] == ("unknown_person",)
    assert request.metadata["cast"] == (
        {
            "entity_id": "unknown_person",
            "entity_type": "generic_extra",
            "prominence": "primary",
            "face_visibility": "unknown",
            "continuity_mode": "off",
            "look_id": None,
            "moment_id": None,
            "state_tags": (),
            "held_props": (),
        },
    )


def test_visual_director_dynamic_anonymous_and_generic_ids_become_typed_cast(
    tmp_path: Path,
) -> None:
    class _DynamicExtrasAgent(_CurrencyGapVisualAgent):
        def run(self, inputs: AgentInput) -> AgentResult:
            clip = inputs.context["clips"][0]
            return AgentResult(
                intent={
                    "clip_directions": [
                        {
                            "clip_id": clip["clip_id"],
                            "prompt": clip["visual_brief"],
                            "visible_character_ids": [
                                "anon-adult-first-taster",
                                "anon-camp-watchers",
                                "prehistoric_processor_01",
                                "generic_sick_forager_01",
                                "community_observers",
                                "prehistoric_child_observer",
                                "prehistoric_adult_forager",
                                "trusted_adult_ancient",
                                "child_observer_ancient",
                            ],
                        }
                    ]
                },
                confidence=0.9,
            )

    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={**_currency_gap_settings(), "agents": {"fallback_policy": "block"}},
    )
    state = _clip_state(
        Clip(
            clip_id="clip-001",
            scene_id="scene-001",
            start_sec=0.0,
            end_sec=4.0,
            visual_brief="A prehistoric camp watches a poison root test.",
        )
    )

    request = VisualStage(agents=AgentRegistry(agents={}).with_agent(_DynamicExtrasAgent())).run(
        context, state
    ).assets.requests[0]  # type: ignore[union-attr]

    assert request.metadata["visible_character_ids"] == (
        "anon-adult-first-taster",
        "anon-camp-watchers",
        "prehistoric_processor_01",
        "generic_sick_forager_01",
        "community_observers",
        "prehistoric_child_observer",
        "prehistoric_adult_forager",
        "trusted_adult_ancient",
        "child_observer_ancient",
    )
    cast_by_id = {item["entity_id"]: item for item in request.metadata["cast"]}
    assert cast_by_id["anon-adult-first-taster"]["entity_type"] == "generic_extra"
    assert cast_by_id["anon-adult-first-taster"]["continuity_mode"] == "off"
    assert cast_by_id["anon-camp-watchers"]["entity_type"] == "anonymous_ensemble"
    assert cast_by_id["prehistoric_processor_01"]["entity_type"] == "generic_extra"
    assert cast_by_id["generic_sick_forager_01"]["entity_type"] == "generic_extra"
    assert cast_by_id["community_observers"]["entity_type"] == "anonymous_ensemble"
    assert cast_by_id["prehistoric_child_observer"]["entity_type"] == "generic_extra"
    assert cast_by_id["prehistoric_adult_forager"]["entity_type"] == "generic_extra"
    assert cast_by_id["trusted_adult_ancient"]["entity_type"] == "generic_extra"
    assert cast_by_id["child_observer_ancient"]["entity_type"] == "generic_extra"


def test_minimal_channel_registry_infers_continuity_and_reference_identity(
    tmp_path: Path,
) -> None:
    channel = tmp_path / "channels" / "currency-gap"
    episode = channel / "videos" / "episode-001"
    reference = channel / "assets" / "characters" / "viewer" / "character.png"
    reference.parent.mkdir(parents=True)
    reference.write_bytes(b"reference")

    registry = load_character_registry(
        episode,
        {
            "channel": {
                "viewer": {
                    "description": "Recurring audience stand-in.",
                    "reference_images": ["assets/characters/viewer/character.png"],
                }
            }
        },
    )

    viewer = registry.characters[0]
    assert viewer.scope == "channel"
    assert viewer.lock == "high"
    assert viewer.status == "ready"
    assert viewer.reference_set_id == "viewer-v1"


def test_init_scaffold_omits_treatment_and_uses_minimal_character_registry(
    tmp_path: Path,
) -> None:
    runner = CliRunner()
    channel_result = runner.invoke(
        cli,
        ["--content-root", str(tmp_path), "init", "channel", "continuity-test"],
    )
    assert channel_result.exit_code == 0, channel_result.output
    episode_result = runner.invoke(
        cli,
        [
            "--content-root",
            str(tmp_path),
            "init",
            "episode",
            "continuity-test",
            "episode-001",
        ],
    )
    assert episode_result.exit_code == 0, episode_result.output

    channel = tmp_path / "channels" / "continuity-test"
    channel_config = yaml.safe_load((channel / "channel.yaml").read_text(encoding="utf-8"))
    episode_config = yaml.safe_load(
        (channel / "videos" / "episode-001" / "obify.yaml").read_text(encoding="utf-8")
    )
    assert "format" not in channel_config
    assert "format" not in episode_config
    assert channel_config["characters"] == {"channel": {}}
    assert "recurring_characters" not in channel_config["visual_identity"]["channel_rules"]


def test_legacy_treatment_keys_are_ignored_and_reported_once(tmp_path: Path) -> None:

    channel = tmp_path / "channels" / "legacy"
    episode = channel / "videos" / "episode-001"
    episode.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        "format: documentary explainer\n"
        "visual_identity:\n"
        "  channel_rules:\n"
        "    recurring_characters: true\n",
        encoding="utf-8",
    )
    (episode / "obify.yaml").write_text(
        "v2:\n"
        "  format: story documentary\n"
        "  visual_identity:\n"
        "    channel_rules:\n"
        "      recurring_characters: false\n",
        encoding="utf-8",
    )

    project = load_project_config(episode)

    assert "format" not in project.effective_config
    assert "format" not in project.effective_config["v2"]
    assert (
        "recurring_characters" not in project.effective_config["visual_identity"]["channel_rules"]
    )
    assert (
        "recurring_characters"
        not in project.effective_config["v2"]["visual_identity"]["channel_rules"]
    )
    assert len(project.migration_warnings) == 4
    assert len(set(project.migration_warnings)) == 4
