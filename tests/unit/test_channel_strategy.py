from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from obify.app.cli.commands import _v2_project_settings
from obify.domain import ChannelStrategy, EpisodeStrategyBrief, TopicOpportunity
from obify.intelligence import ChannelStrategyValidationError, load_channel_memory
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.production.presets import ProductionPipelineOptions, build_production_stages
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages import ChannelStrategyStage
from obify.storage import ChannelPathError, ChannelRef


def test_channel_ref_resolves_supported_episode_layout(tmp_path: Path) -> None:
    episode = tmp_path / "channels" / "demo" / "videos" / "episode-001"

    channel = ChannelRef.from_episode_root(episode)

    assert channel is not None
    assert channel.root == tmp_path / "channels" / "demo"
    assert channel.channel_id == "demo"
    assert channel.default_strategy_path == channel.root / "strategy" / "channel-strategy.yaml"


def test_channel_ref_rejects_strategy_path_outside_channel(tmp_path: Path) -> None:
    channel = ChannelRef(root=tmp_path / "demo", channel_id="demo")

    with pytest.raises(ChannelPathError, match="inside the channel directory"):
        channel.strategy_path("../another-channel/strategy.yaml")


def test_load_channel_memory_returns_none_when_strategy_is_absent(tmp_path: Path) -> None:
    channel = ChannelRef(root=tmp_path / "demo", channel_id="demo")

    assert load_channel_memory(channel) is None


def test_load_channel_memory_validates_contract_and_provenance(tmp_path: Path) -> None:
    channel, _ = _write_strategy(
        tmp_path,
        {
            "schema_version": 1,
            "channel_promise": "Explain hidden household costs.",
            "target_audience": "Working adults",
            "content_pillars": ["Hidden fees"],
            "duration_bands_sec": [[300, 480]],
            "opportunities": [
                {
                    "opportunity_id": "fees-001",
                    "topic": "The real cost of one late payment",
                    "status": "candidate",
                    "scores": {"strategic_fit": 0.9},
                }
            ],
        },
    )

    memory = load_channel_memory(channel)

    assert memory is not None
    assert isinstance(memory.strategy, ChannelStrategy)
    assert memory.strategy.channel_id == "demo"
    assert memory.strategy.duration_bands_sec == ((300, 480),)
    assert isinstance(memory.opportunities[0], TopicOpportunity)
    assert memory.opportunities[0].scores == {"strategic_fit": 0.9}
    assert memory.provenance.source_path == "strategy/channel-strategy.yaml"
    assert len(memory.provenance.source_sha256) == 64


def test_load_channel_memory_rejects_invalid_selected_opportunity(tmp_path: Path) -> None:
    channel, _ = _write_strategy(
        tmp_path,
        {
            "schema_version": 1,
            "channel_promise": "Explain hidden household costs.",
            "selected_opportunity_id": "missing",
            "opportunities": [{"opportunity_id": "fees-001", "topic": "A real topic"}],
        },
    )

    with pytest.raises(ChannelStrategyValidationError, match="unknown opportunity"):
        load_channel_memory(channel)


def test_load_channel_memory_explains_yaml_colon_in_text_list(tmp_path: Path) -> None:
    channel, _ = _write_strategy(
        tmp_path,
        {
            "schema_version": 1,
            "channel_promise": "Explain hidden household costs.",
            "packaging_principles": [{"Lead with a concrete money moment": "payday or rent"}],
        },
    )

    with pytest.raises(
        ChannelStrategyValidationError,
        match="Quote YAML list values that contain a colon",
    ):
        load_channel_memory(channel)


def test_channel_strategy_stage_is_noop_without_supported_channel_layout(
    tmp_path: Path,
) -> None:
    state = PipelineState()
    context = PipelineContext(project_root=tmp_path / "standalone-episode", episode_id="ep")

    result = ChannelStrategyStage().run(context, state)

    assert result is state
    assert result.artifacts == {}


def test_channel_strategy_stage_loads_explicit_selection_and_builds_brief(
    tmp_path: Path,
) -> None:
    _, episode = _write_strategy(
        tmp_path,
        {
            "schema_version": 1,
            "channel_promise": "Explain hidden household costs.",
            "target_audience": "Working adults",
            "exclusions": ["No guaranteed outcomes"],
            "selected_opportunity_id": "fees-001",
            "opportunities": [
                {
                    "opportunity_id": "fees-001",
                    "topic": "The real cost of one late payment",
                    "viewer_promise": "Trace every added cost.",
                    "audience_question": "Why does one late bill keep growing?",
                    "rationale": "Concrete stakes and strong channel fit.",
                    "constraints": ["Use current fee examples"],
                    "status": "selected",
                }
            ],
        },
    )
    context = PipelineContext(project_root=episode, episode_id=episode.name)

    result = ChannelStrategyStage().run(context, PipelineState())

    assert set(result.artifacts) == {
        "channel_memory",
        "channel_memory_projection",
        "channel_strategy",
        "episode_strategy_brief",
        "selected_topic_opportunity",
        "strategy_provenance",
        "strategy_quality_report",
        "topic_opportunities",
    }
    brief = result.artifacts["episode_strategy_brief"]
    assert isinstance(brief, EpisodeStrategyBrief)
    assert brief.target_viewer == "Working adults"
    assert brief.viewer_tension == "Why does one late bill keep growing?"
    assert brief.constraints == ("No guaranteed outcomes", "Use current fee examples")
    assert brief.metadata["selection_policy"] == "explicit"


def test_channel_strategy_stage_does_not_auto_select_candidate(tmp_path: Path) -> None:
    _, episode = _write_strategy(
        tmp_path,
        {
            "schema_version": 1,
            "channel_promise": "Explain hidden household costs.",
            "opportunities": [{"opportunity_id": "fees-001", "topic": "A candidate topic"}],
        },
    )
    context = PipelineContext(project_root=episode, episode_id=episode.name)

    result = ChannelStrategyStage().run(context, PipelineState())

    assert "channel_strategy" in result.artifacts
    assert "episode_strategy_brief" not in result.artifacts
    assert "selected_topic_opportunity" not in result.artifacts


def test_channel_strategy_stage_accepts_episode_selection_override(tmp_path: Path) -> None:
    _, episode = _write_strategy(
        tmp_path,
        {
            "schema_version": 1,
            "channel_promise": "Explain hidden household costs.",
            "opportunities": [
                {"opportunity_id": "fees-001", "topic": "First topic"},
                {"opportunity_id": "fees-002", "topic": "Second topic"},
            ],
        },
    )
    context = PipelineContext(
        project_root=episode,
        episode_id=episode.name,
        settings={"intelligence": {"selected_opportunity_id": "fees-002"}},
    )

    result = ChannelStrategyStage().run(context, PipelineState())

    assert result.artifacts["selected_topic_opportunity"].opportunity_id == "fees-002"
    assert result.artifacts["episode_strategy_brief"].topic == "Second topic"


def test_production_pipeline_places_channel_strategy_before_creative_planning() -> None:
    stages = build_production_stages(ProductionPipelineOptions())
    names = tuple(stage.name for stage in stages)
    foundation = next(stage for stage in stages if stage.name == "plan_foundation")
    internal_names = tuple(step.name for step in foundation.steps)

    assert names.index("plan_foundation") < names.index("story")
    assert internal_names.index("channel_strategy") < internal_names.index("production_brief")
    assert internal_names.index("production_brief") < internal_names.index("brief_research")


def test_v2_project_settings_passes_intelligence_without_scaffold_requirement(
    tmp_path: Path,
) -> None:
    channel = tmp_path / "demo"
    episode = channel / "videos" / "episode-001"
    episode.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        "intelligence:\n  enabled: true\n  selected_opportunity_id: fees-001\n",
        encoding="utf-8",
    )
    (episode / "obify.yaml").write_text("title: Example\n", encoding="utf-8")

    settings = _v2_project_settings(episode)

    assert settings["intelligence"] == {
        "enabled": True,
        "selected_opportunity_id": "fees-001",
    }


def test_v2_project_settings_merges_episode_render_preset_overrides(tmp_path: Path) -> None:
    channel = tmp_path / "channels" / "demo"
    episode = channel / "videos" / "episode-001"
    episode.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        "render:\n  color_preset: archive\n  transition_preset: story\n",
        encoding="utf-8",
    )
    (episode / "obify.yaml").write_text(
        "render:\n  transition_preset: cut\n",
        encoding="utf-8",
    )

    settings = _v2_project_settings(episode)

    assert settings["render"] == {"color_preset": "archive", "transition_preset": "cut"}


def test_documented_channel_strategy_example_is_valid(tmp_path: Path) -> None:
    source = Path(__file__).parents[2] / "docs" / "45-channel-strategy-example.yaml"
    channel = ChannelRef(root=tmp_path / "the-currency-gap", channel_id="the-currency-gap")
    channel.strategy_dir.mkdir(parents=True)
    channel.default_strategy_path.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")

    memory = load_channel_memory(channel)

    assert memory is not None
    assert memory.selected_opportunity_id == "currency-gap-001"
    assert memory.strategy.packaging_principles


def _write_strategy(
    tmp_path: Path,
    payload: dict,
) -> tuple[ChannelRef, Path]:
    channel_root = tmp_path / "channels" / "demo"
    episode = channel_root / "videos" / "episode-001"
    episode.mkdir(parents=True)
    channel = ChannelRef(root=channel_root, channel_id="demo")
    channel.strategy_dir.mkdir(parents=True)
    channel.default_strategy_path.write_text(
        yaml.safe_dump(payload, sort_keys=False),
        encoding="utf-8",
    )
    return channel, episode
