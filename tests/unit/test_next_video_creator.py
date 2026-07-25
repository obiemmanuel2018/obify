from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from click.testing import CliRunner

from obify.app import next_video as next_video_module
from obify.app.cli import creator_commands
from obify.app.cli.main import cli
from obify.app.next_video import (
    CreatorRecommendation,
    NextVideoOptions,
    NextVideoOrchestrator,
    NextVideoRunResult,
    NextVideoSetupRequired,
)
from obify.app.owner_analytics import OwnerAutoSyncResult
from obify.app.next_video_setup import (
    NextVideoSetupAnswers,
    apply_guided_next_video_setup,
    guided_setup_required,
)
from obify.intelligence.channel.channel_memory import (
    ChannelStrategyValidationError,
    load_channel_memory,
)
from obify.app.settings import Settings
from obify.intelligence.market import load_market_profile
from obify.storage import ChannelRef


def test_guided_setup_configures_untouched_scaffold(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        cli,
        ["--content-root", str(tmp_path), "init", "channel", "demo"],
    )
    assert result.exit_code == 0, result.output
    channel = ChannelRef(root=tmp_path / "channels" / "demo", channel_id="demo")
    assert guided_setup_required(channel) is True

    apply_guided_next_video_setup(
        channel,
        NextVideoSetupAnswers(
            niche="hidden household costs",
            audience="working families",
            viewer_gain="avoid expensive financial traps",
        ),
    )

    profile = load_market_profile(channel)
    memory = load_channel_memory(channel)
    assert profile is not None
    assert profile.profile.niche == "hidden household costs"
    assert profile.profile.seed_topics == ("hidden household costs",)
    assert memory is not None
    assert memory.strategy.target_audience == "working families"
    assert memory.strategy.channel_promise == "avoid expensive financial traps"
    raw = yaml.safe_load(channel.default_strategy_path.read_text(encoding="utf-8"))
    assert raw["metadata"]["setup_state"] == "configured"


def test_guided_setup_preserves_custom_strategy_byte_for_byte(tmp_path: Path) -> None:
    _create_channel(tmp_path)
    channel = ChannelRef(root=tmp_path / "channels" / "demo", channel_id="demo")
    strategy_path = channel.strategy_path("strategy/channel-strategy.yaml")
    strategy = yaml.safe_load(strategy_path.read_text(encoding="utf-8"))
    strategy["channel_promise"] = "Keep this custom promise"
    strategy["target_audience"] = "careful creators"
    strategy["content_pillars"] = ["custom pillar"]
    strategy["metadata"] = {"setup_state": "configured", "owner_note": "preserve me"}
    strategy_path.write_text(yaml.safe_dump(strategy, sort_keys=False), encoding="utf-8")
    original = strategy_path.read_bytes()

    assert guided_setup_required(channel) is True
    apply_guided_next_video_setup(
        channel,
        NextVideoSetupAnswers(
            niche="public niche",
            audience="new audience",
            viewer_gain="new gain",
        ),
    )

    assert strategy_path.read_bytes() == original
    profile = load_market_profile(channel)
    assert profile is not None
    assert profile.profile.niche == "public niche"


def test_next_video_missing_youtube_key_has_one_corrective_action(tmp_path: Path) -> None:
    _create_channel(tmp_path)
    channel = ChannelRef(root=tmp_path / "channels" / "demo", channel_id="demo")
    apply_guided_next_video_setup(
        channel,
        NextVideoSetupAnswers(
            niche="public niche",
            audience="working adults",
            viewer_gain="make better decisions",
        ),
    )
    orchestrator = NextVideoOrchestrator(
        channel,
        Settings(content_root=tmp_path),
        market_researcher=object(),
        opportunity_strategist=object(),
        channel_config={},
    )

    with pytest.raises(NextVideoSetupRequired, match="OBIFY_YOUTUBE_PUBLIC_API_KEY"):
        orchestrator.run()


def test_guided_setup_never_replaces_custom_invalid_profile(tmp_path: Path) -> None:
    channel = ChannelRef(root=tmp_path / "channels" / "demo", channel_id="demo")
    channel.strategy_dir.mkdir(parents=True)
    profile_path = channel.strategy_path("strategy/market-profile.yaml")
    profile_path.write_text(
        "schema_version: 1\nchannel_id: demo\nniche: custom\naudience: ''\n",
        encoding="utf-8",
    )

    with pytest.raises(Exception, match="provide seed_topics"):
        guided_setup_required(channel)

    assert "niche: custom" in profile_path.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("trace", "expected"),
    [
        ({"status": "accepted"}, True),
        ({"status": "partial", "fallback": "deterministic_batch_clustering"}, False),
        ({"status": "rejected", "fallback": "deterministic_clustering"}, False),
        ({}, False),
    ],
)
def test_creator_ready_evidence_requires_fully_accepted_agent_map(
    trace: dict,
    expected: bool,
) -> None:
    evidence_map = SimpleNamespace(agent_trace=trace)
    assert next_video_module._creator_ready_evidence_map(evidence_map) is expected


def test_orchestrator_reuses_complete_inputs_without_agents_or_network(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _create_channel(tmp_path)
    channel = ChannelRef(root=tmp_path / "channels" / "demo", channel_id="demo")
    preview = SimpleNamespace(
        opportunity_id="opportunity-1",
        topic="Hidden fee",
        title_directions=("The Fee Hiding in Plain Sight",),
        thumbnail_concepts=(SimpleNamespace(overlay_text="HIDDEN FEE"),),
        viewer_promise="Find the fee before paying it.",
        selection_case="Specific and useful for this audience.",
        channel_fit="Direct fit",
        confidence=0.81,
        selection_risk="Needs a current primary source.",
        opening_hook="Open with the final receipt.",
        status="ready",
    )
    plan = SimpleNamespace(
        profile_source_sha256="profile-sha",
        analysis_mode="catalog",
        youtube_derived_metrics_approval_id=None,
        youtube_api_project_id=None,
        youtube_policy_version=None,
        approved_metric_families=(),
        public_record_ttl_days=30,
        warnings=("plan warning",),
    )
    evidence_map = SimpleNamespace(
        scan_id="scan-1",
        evidence_map_id="map-1",
        expires_at="2026-08-15T00:00:00Z",
        warnings=("map warning",),
        agent_trace={"status": "accepted"},
    )
    previews = SimpleNamespace(
        queue_document_version=2,
        evidence_map_id="map-1",
        document_version=4,
        previews=(preview,),
        warnings=("preview warning",),
        analysis_version="opportunity-preview-v2",
        queue_input_fingerprint="queue-fingerprint",
    )
    queue_opportunity = SimpleNamespace(
        opportunity_id="opportunity-1",
        status="shortlisted",
        metadata={"candidate_source": "market_evidence", "quality_gate_status": "accepted"},
    )
    progress: list[tuple[str, str]] = []
    owner_sync_calls: list[bool] = []

    def owner_sync(_channel, _settings, *, refresh, progress):
        owner_sync_calls.append(refresh)
        progress("Reusing current owner analytics")
        return OwnerAutoSyncResult(
            status="reused",
            sync_id="owner-sync-1",
            video_count=6,
            country_count=2,
        )
    monkeypatch.setattr(
        next_video_module,
        "load_market_profile",
        lambda _channel: SimpleNamespace(
            profile=SimpleNamespace(tracked_channel_ids=(), own_channel_id=None),
            source_path=Path("market-profile.yaml"),
            source_sha256="profile-sha",
        ),
    )
    monkeypatch.setattr(next_video_module, "load_channel_memory", lambda _channel: object())
    monkeypatch.setattr(
        next_video_module,
        "resolve_market_analysis_access",
        lambda _path: SimpleNamespace(mode="catalog"),
    )
    monkeypatch.setattr(next_video_module, "build_market_research_plan", lambda *_a, **_k: plan)
    monkeypatch.setattr(
        next_video_module,
        "scan_public_youtube_market",
        lambda *_a, **_k: SimpleNamespace(
            catalog=SimpleNamespace(
                scan_id="scan-1",
                videos=(object(), object(), object()),
                channels=(object(), object()),
            ),
            manifest=None,
            reused=True,
        ),
    )
    monkeypatch.setattr(
        next_video_module, "load_market_evidence_map", lambda _channel: evidence_map
    )
    monkeypatch.setattr(next_video_module, "load_performance_snapshots", lambda _channel: ())
    monkeypatch.setattr(
        next_video_module,
        "build_channel_recommendations",
        lambda *_a, **_k: SimpleNamespace(
            queue=SimpleNamespace(
                document_version=2,
                opportunities=(queue_opportunity,),
                metadata={"input_fingerprint": "queue-fingerprint"},
            ),
            mode="catalog_qualitative",
            reused=True,
        ),
    )
    monkeypatch.setattr(next_video_module, "load_opportunity_previews", lambda _channel: previews)
    monkeypatch.setattr(
        next_video_module,
        "build_market_evidence_map",
        lambda *_a, **_k: pytest.fail("fresh evidence map should be reused"),
    )
    monkeypatch.setattr(
        next_video_module,
        "build_opportunity_previews",
        lambda *_a, **_k: pytest.fail("ready previews should be reused"),
    )

    result = NextVideoOrchestrator(
        channel,
        Settings(content_root=tmp_path),
        market_researcher=object(),
        opportunity_strategist=object(),
        channel_config={},
        public_api=object(),
        owner_sync_service=owner_sync,
        progress=lambda stage, message: progress.append((stage, message)),
    ).run(
        NextVideoOptions(
            generated_at="2026-07-20T00:00:00Z",
            limit=1,
            refresh=True,
        )
    )

    assert result.scan_reused is True
    assert result.evidence_map_reused is True
    assert result.queue_reused is True
    assert result.preview_reused is True
    assert result.owner_sync_status == "reused"
    assert result.owner_sync_id == "owner-sync-1"
    assert owner_sync_calls == [True]
    assert result.warnings == ("plan warning", "map warning", "preview warning")
    assert result.recommendations[0].confidence_label == "High"

    assert ("market-summary", "Reused YouTube evidence: 3 videos, 2 channels") in progress
    assert ("owner", "Reused owner analytics: 6 videos") in progress


def test_next_video_reports_invalid_strategy_without_traceback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _create_channel(tmp_path)

    def invalid_strategy(_channel):
        raise ChannelStrategyValidationError(
            "channel-strategy.yaml: packaging_principles[0] must be text."
        )

    monkeypatch.setattr(creator_commands, "guided_setup_required", invalid_strategy)

    result = CliRunner().invoke(
        cli,
        ["--content-root", str(tmp_path), "next-video", "demo"],
    )

    assert result.exit_code != 0
    assert "Error: channel-strategy.yaml" in result.output
    assert "Traceback" not in result.output


def test_next_video_interactive_selects_and_offers_episode(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _create_channel(tmp_path)
    result_model = _result()
    selected: dict[str, str] = {}

    monkeypatch.setattr(creator_commands, "guided_setup_required", lambda _channel: False)
    monkeypatch.setattr(
        creator_commands, "_configured_agents", lambda _ctx, _config: (object(), object())
    )
    monkeypatch.setattr(
        creator_commands,
        "NextVideoOrchestrator",
        lambda *_args, **_kwargs: SimpleNamespace(run=lambda _options: result_model),
    )
    monkeypatch.setattr(
        creator_commands,
        "save_creator_video_choices",
        lambda *_args, **_kwargs: SimpleNamespace(),
    )
    monkeypatch.setattr(creator_commands, "mark_creator_video_episode", lambda *_a: None)

    def select(channel, opportunity_id, *, current_evidence_map_id):
        selected["id"] = opportunity_id
        selected["map"] = current_evidence_map_id
        return SimpleNamespace(selected_opportunity_id=opportunity_id)

    episode = tmp_path / "channels" / "demo" / "videos" / "chosen-video"
    episode.mkdir(parents=True)
    monkeypatch.setattr(creator_commands, "select_previewed_opportunity", select)
    monkeypatch.setattr(creator_commands, "_create_selected_episode", lambda *_a, **_k: episode)

    result = CliRunner().invoke(
        cli,
        ["--content-root", str(tmp_path), "next-video", "demo"],
        input="1\ny\nn\n",
    )

    assert result.exit_code == 0, result.output
    assert "What should demo create next?" in result.output
    assert "Priority follows the overall opportunity score" in result.output
    assert "Decision snapshot" in result.output
    assert "Priority rank: #1" in result.output
    assert "Opportunity score: 81/100" in result.output
    assert "Recommendation confidence: High (75%)" in result.output
    assert "Why it fits" in result.output
    assert "Owner history" in result.output
    assert "channel-relative fit" in result.output
    assert selected == {"id": "opportunity-1", "map": "map-1"}
    assert "Episode created: chosen-video" in result.output
    assert f'next: obify plan "{episode.resolve()}"' in result.output


def test_owner_history_summary_explains_when_uploads_do_not_influence_rank() -> None:
    recommendation = replace(
        _result().recommendations[0],
        owner_evidence_status="insufficient",
        owner_history_video_count=2,
        owner_history_required_count=3,
    )

    assert creator_commands._owner_history_summary(recommendation) == (
        "Insufficient: 2/3 comparable uploads. "
        "Owner performance is not used in this ranking yet."
    )

def test_next_video_progress_shows_stages_elapsed_time_and_cache_reuse(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _create_channel(tmp_path)
    result_model = replace(
        _result(),
        scan_reused=True,
        evidence_map_reused=True,
        queue_reused=True,
        preview_reused=True,
    )

    monkeypatch.setattr(creator_commands, "guided_setup_required", lambda _channel: False)
    monkeypatch.setattr(
        creator_commands, "_configured_agents", lambda _ctx, _config: (object(), object())
    )

    class FakeOrchestrator:
        def __init__(self, *_args, progress=None, **_kwargs) -> None:
            self.progress = progress

        def run(self, _options):
            for stage, message in (
                ("strategy", "Studying your channel"),
                ("market", "Checking YouTube"),
                ("market", "Checking YouTube query 1/2"),
                ("market", "Checking YouTube query 2/2"),
                ("market-videos", "Loading details for 12 videos"),
                ("market-channels", "Loading 4 source channels"),
                ("analysis", "Finding useful patterns"),
                ("analysis", "Analyzing evidence batch 1/2"),
                ("analysis", "Analyzing evidence batch 2/2"),
                ("market-summary", "YouTube scan complete: 2 searches, 12 videos, 4 channels"),
                ("recommend", "Ranking the strongest opportunities"),
                ("preview", "Preparing your choices"),
            ):
                self.progress(stage, message)
            return result_model

    monkeypatch.setattr(creator_commands, "NextVideoOrchestrator", FakeOrchestrator)

    result = CliRunner().invoke(
        cli,
        ["--content-root", str(tmp_path), "next-video", "demo"],
        input="\n",
    )

    assert result.exit_code == 0, result.output
    assert "OK Studying your channel" in result.output
    assert "OK Preparing your choices" in result.output
    assert "OK Checking YouTube query 2/2" in result.output
    assert result.output.count("OK Checking YouTube query") == 1
    assert "OK Loading details for 12 videos" in result.output
    assert "OK Loading 4 source channels" in result.output
    assert "OK Analyzing evidence batch 2/2" in result.output
    assert result.output.count("OK Analyzing evidence batch") == 1
    assert "READY Three recommendations prepared in" in result.output
    assert "OK YouTube scan complete: 2 searches, 12 videos, 4 channels" in result.output
    assert "Reused recent YouTube evidence" in result.output
    assert "Reused completed market analysis" in result.output
    assert "Reused creator-ready recommendations" in result.output
    assert result.output.count("TIP Private channel analytics are not connected.") == 1
    assert "Recommendations are using public YouTube evidence" in result.output
    assert "obify youtube connect demo" in result.output


def test_next_video_plan_flag_explicitly_starts_shared_planning_entrypoint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from obify.app.cli import commands

    _create_channel(tmp_path)
    monkeypatch.setattr(creator_commands, "guided_setup_required", lambda _channel: False)
    monkeypatch.setattr(
        creator_commands, "_configured_agents", lambda _ctx, _config: (object(), object())
    )
    monkeypatch.setattr(
        creator_commands,
        "NextVideoOrchestrator",
        lambda *_args, **_kwargs: SimpleNamespace(run=lambda _options: _result()),
    )
    monkeypatch.setattr(
        creator_commands,
        "save_creator_video_choices",
        lambda *_args, **_kwargs: SimpleNamespace(),
    )
    monkeypatch.setattr(creator_commands, "mark_creator_video_episode", lambda *_a: None)
    monkeypatch.setattr(
        creator_commands,
        "select_previewed_opportunity",
        lambda _channel, opportunity_id, **_kwargs: SimpleNamespace(
            selected_opportunity_id=opportunity_id
        ),
    )
    episode = tmp_path / "channels" / "demo" / "videos" / "planned-video"
    episode.mkdir(parents=True)
    monkeypatch.setattr(creator_commands, "_create_selected_episode", lambda *_a, **_k: episode)
    planned: dict[str, Path] = {}

    def plan_callback(_ctx, episode: Path, **_kwargs) -> None:
        planned["episode"] = episode

    monkeypatch.setattr(commands, "run_guided_plan_entrypoint", plan_callback)

    result = CliRunner().invoke(
        cli,
        [
            "--content-root",
            str(tmp_path),
            "next-video",
            "demo",
            "--choose",
            "opportunity-2",
            "--episode-id",
            "planned-video",
            "--plan",
        ],
    )

    assert result.exit_code == 0, result.output
    assert planned == {"episode": episode}


def test_next_video_json_is_prompt_free_and_supports_noninteractive_creation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _create_channel(tmp_path)
    monkeypatch.setattr(creator_commands, "guided_setup_required", lambda _channel: False)
    monkeypatch.setattr(
        creator_commands, "_configured_agents", lambda _ctx, _config: (object(), object())
    )
    monkeypatch.setattr(
        creator_commands,
        "NextVideoOrchestrator",
        lambda *_args, **_kwargs: SimpleNamespace(run=lambda _options: _result()),
    )
    monkeypatch.setattr(
        creator_commands,
        "save_creator_video_choices",
        lambda *_args, **_kwargs: SimpleNamespace(),
    )
    monkeypatch.setattr(creator_commands, "mark_creator_video_episode", lambda *_a: None)
    monkeypatch.setattr(
        creator_commands,
        "select_previewed_opportunity",
        lambda _channel, opportunity_id, **_kwargs: SimpleNamespace(
            selected_opportunity_id=opportunity_id
        ),
    )
    episode = tmp_path / "channels" / "demo" / "videos" / "episode-two"
    episode.mkdir(parents=True)
    monkeypatch.setattr(creator_commands, "_create_selected_episode", lambda *_a, **_k: episode)

    result = CliRunner().invoke(
        cli,
        [
            "--content-root",
            str(tmp_path),
            "next-video",
            "demo",
            "--json",
            "--choose",
            "2",
            "--episode-id",
            "episode-two",
        ],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["selected_opportunity_id"] == "opportunity-2"
    assert payload["episode_path"].endswith("episode-two")
    assert payload["planned"] is False
    assert payload["owner_sync_status"] == "not_connected"
    assert payload["owner_sync_reused"] is False
    assert "Studying your channel" not in result.output
    assert "recommendations prepared" not in result.output
    assert "Private channel analytics are not connected" not in result.output
    assert "obify youtube connect" not in result.output


def test_selected_episode_is_seeded_and_never_overwritten(tmp_path: Path) -> None:
    _create_channel(tmp_path)
    channel = ChannelRef(root=tmp_path / "channels" / "demo", channel_id="demo")
    selected = _result().recommendations[0]

    episode = creator_commands._create_selected_episode(
        None,
        channel,
        selected,
        episode_id="hidden-cost",
        interactive=False,
    )

    source = (episode / "input.md").read_text(encoding="utf-8")
    assert selected.opportunity_id in source
    assert selected.viewer_promise in source
    assert selected.opening_hook in source
    episode_config = yaml.safe_load((episode / "obify.yaml").read_text(encoding="utf-8"))
    assert episode_config["intelligence"]["selected_opportunity_id"] == selected.opportunity_id
    with pytest.raises(Exception, match="already exists"):
        creator_commands._create_selected_episode(
            None,
            channel,
            selected,
            episode_id="hidden-cost",
            interactive=False,
        )


def test_next_video_show_more_saves_multiple_choices_without_rerunning_market_work(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _create_channel(tmp_path)
    limits: list[tuple[int, bool]] = []
    saved: list[tuple[str, ...]] = []

    monkeypatch.setattr(creator_commands, "guided_setup_required", lambda _channel: False)
    monkeypatch.setattr(
        creator_commands, "_configured_agents", lambda _ctx, _config: (object(), object())
    )

    class FakeOrchestrator:
        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def run(self, options):
            limits.append((options.limit, options.refresh))
            count = options.limit
            return replace(
                _result(count),
                opportunity_count=6,
                has_more=count < 6,
                scan_reused=len(limits) > 1,
                evidence_map_reused=len(limits) > 1,
                queue_reused=len(limits) > 1,
                preview_reused=False,
            )

    monkeypatch.setattr(creator_commands, "NextVideoOrchestrator", FakeOrchestrator)
    monkeypatch.setattr(
        creator_commands,
        "save_creator_video_choices",
        lambda _channel, ids, **_kwargs: saved.append(ids),
    )
    monkeypatch.setattr(
        creator_commands,
        "select_previewed_opportunity",
        lambda *_args, **_kwargs: pytest.fail("saving choices must not change queue selection"),
    )

    result = CliRunner().invoke(
        cli,
        ["--content-root", str(tmp_path), "next-video", "demo"],
        input="more\n1,4\nn\n",
    )

    assert result.exit_code == 0, result.output
    assert limits == [(3, False), (6, False)]
    assert saved == [("opportunity-1", "opportunity-4")]
    assert "4. Hidden cost 4" in result.output
    assert "Saved 2 video ideas to the content backlog." in result.output
    assert "Choices saved." in result.output


def test_next_video_option_dependencies_fail_before_work(tmp_path: Path) -> None:
    _create_channel(tmp_path)
    result = CliRunner().invoke(
        cli,
        ["--content-root", str(tmp_path), "next-video", "demo", "--episode-id", "episode"],
    )
    assert result.exit_code == 2
    assert "--episode-id requires --choose" in result.output


def _create_channel(content_root: Path) -> None:
    result = CliRunner().invoke(
        cli,
        ["--content-root", str(content_root), "init", "channel", "demo"],
    )
    assert result.exit_code == 0, result.output


def _result(count: int = 3) -> NextVideoRunResult:
    recommendations = tuple(
        CreatorRecommendation(
            number=index,
            opportunity_id=f"opportunity-{index}",
            topic=f"Hidden cost {index}",
            starting_title=f"The Hidden Cost Number {index}",
            thumbnail_text=f"COST {index}",
            viewer_promise=f"Understand hidden cost {index}",
            why_it_fits="It matches the channel promise and audience.",
            channel_fit="Strong fit",
            confidence=0.8 - index / 20,
            confidence_label="High" if index == 1 else "Medium",
            selection_risk="The evidence must distinguish fees from estimates.",
            opening_hook="Start with one ordinary bill and reveal the hidden charge.",
            ready=True,
            opportunity_score=0.82 - index / 100,
            owner_evidence_status="applied",
            owner_evidence_score=0.64,
            owner_evidence_confidence=0.71,
            owner_evidence_explanation="Similar uploads performed above this channel's typical level.",
            owner_supporting_videos=("A related upload",),
            owner_history_video_count=6,
        )
        for index in range(1, count + 1)
    )
    return NextVideoRunResult(
        channel_id="demo",
        analysis_mode="catalog_qualitative",
        scan_id="scan-1",
        evidence_map_id="map-1",
        queue_version=1,
        preview_version=1,
        scan_reused=False,
        evidence_map_reused=False,
        signal_set_reused=False,
        queue_reused=False,
        preview_reused=False,
        recommendations=recommendations,
        opportunity_count=count,
        has_more=False,
    )
