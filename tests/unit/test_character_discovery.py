from __future__ import annotations

import pytest

from obify.agents import AgentRegistry, AgentResult
from obify.domain import ResearchClaim, ResearchDossier, ScriptPlan, ScriptSegment
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages.prepare.characters.discovery import CharacterDiscoveryStage


def _state(*, character_ids=("joseph-lockard",), source_ids=("src-001",)) -> PipelineState:
    return PipelineState(
        script=ScriptPlan(
            title="Warning",
            segments=(
                ScriptSegment(
                    "segment-001", "scene-001", "Joseph Lockard reported the signal.",
                    estimated_duration_sec=3.0,
                    metadata={
                        "character_ids": character_ids,
                        "source_ids": source_ids,
                        "claim_ids": ("claim-001",),
                    },
                ),
            ),
        ),
        research=ResearchDossier(
            topic="Pearl Harbor",
            claims=(
                ResearchClaim(
                    "claim-001", "Joseph Lockard reported the signal.",
                    source_ids=("src-001",),
                ),
            ),
        ),
    )


def test_discovers_source_linked_named_character_with_conservative_fallback(tmp_path) -> None:
    context = PipelineContext(project_root=tmp_path, episode_id="episode-001")

    result = CharacterDiscoveryStage().run(context, _state())

    assert result.characters is not None
    profile = result.characters.get("joseph-lockard")
    assert profile is not None
    assert profile.source == "discovered"
    assert profile.source_ids == ("src-001",)
    assert profile.claim_ids == ("claim-001",)
    assert profile.depiction_policy == "conservative_illustrated"
    assert "no claimed likeness" in profile.visual_description
    assert context.cache.plan_artifact("character-discovery").exists()


def test_excludes_named_character_without_source_backed_evidence(tmp_path) -> None:
    context = PipelineContext(project_root=tmp_path, episode_id="episode-001")

    result = CharacterDiscoveryStage().run(
        context, _state(character_ids=("unsupported-person",), source_ids=())
    )

    assert result.characters is not None
    assert result.characters.profiles == ()


def test_configured_profile_wins_over_discovery(tmp_path) -> None:
    context = PipelineContext(
        project_root=tmp_path,
        episode_id="episode-001",
        settings={
            "characters": {
                "episode": {
                    "joseph-lockard": {
                        "name": "Configured Lockard",
                        "visual_description": "creator-approved period appearance",
                    }
                }
            }
        },
    )

    result = CharacterDiscoveryStage().run(context, _state())

    assert result.characters is not None
    profile = result.characters.get("joseph-lockard")
    assert profile is not None
    assert profile.source == "configured"
    assert profile.name == "Configured Lockard"


def test_auto_discovery_can_be_disabled(tmp_path) -> None:
    context = PipelineContext(
        project_root=tmp_path,
        episode_id="episode-001",
        settings={"characters": {"auto_discovery": {"enabled": False}}},
    )

    result = CharacterDiscoveryStage().run(context, _state())

    assert result.characters is not None
    assert result.characters.profiles == ()


def test_discovery_catalog_is_reused_when_script_and_evidence_are_unchanged(tmp_path) -> None:
    context = PipelineContext(project_root=tmp_path, episode_id="episode-001")
    first = CharacterDiscoveryStage().run(context, _state())

    second = CharacterDiscoveryStage().run(context, first)

    assert second is first


def test_auto_discovery_configuration_is_validated(tmp_path) -> None:
    context = PipelineContext(
        project_root=tmp_path,
        episode_id="episode-001",
        settings={"characters": {"auto_discovery": {"enabled": "yes"}}},
    )

    with pytest.raises(ValueError, match="auto_discovery.enabled"):
        CharacterDiscoveryStage().run(context, _state())

def test_pearl_harbor_people_are_discovered_from_source_linked_script(tmp_path) -> None:
    people = ("joseph-lockard", "george-elliott", "kermit-tyler")
    state = PipelineState(
        script=ScriptPlan(
            title="Warning",
            segments=tuple(
                ScriptSegment(
                    f"segment-{index}",
                    "scene-001",
                    f"{person.replace('-', ' ').title()} is documented in the warning story.",
                    estimated_duration_sec=3.0,
                    metadata={
                        "character_ids": (person,),
                        "source_ids": (f"src-{index}",),
                        "claim_ids": (f"claim-{index}",),
                    },
                )
                for index, person in enumerate(people, start=1)
            ),
        ),
        research=ResearchDossier(
            topic="Pearl Harbor",
            claims=tuple(
                ResearchClaim(
                    f"claim-{index}",
                    f"{person.replace('-', ' ').title()} is documented in the warning story.",
                    source_ids=(f"src-{index}",),
                )
                for index, person in enumerate(people, start=1)
            ),
        ),
    )
    context = PipelineContext(project_root=tmp_path, episode_id="pearl-harbor-warning")

    result = CharacterDiscoveryStage().run(context, state)

    assert result.characters is not None
    assert {profile.character_id for profile in result.characters.profiles} == set(people)


class _MalformedDiscoveryAgent:
    name = "malformed-discovery-agent"
    role = "visual_director"

    def run(self, _inputs):
        return AgentResult(intent={"not_characters": []})


def test_malformed_discovery_output_uses_conservative_fallback(tmp_path) -> None:
    context = PipelineContext(project_root=tmp_path, episode_id="episode-001")
    agents = AgentRegistry(agents={}).with_agent(_MalformedDiscoveryAgent())

    result = CharacterDiscoveryStage(agents=agents).run(context, _state())

    assert result.characters is not None
    assert result.characters.get("joseph-lockard") is not None
    report = context.cache.plan_artifact("character-discovery").read_text(encoding="utf-8")
    assert "deterministic conservative profiles" in report

