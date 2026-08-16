from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from dataclasses import replace

import yaml
from click.testing import CliRunner

from obify.app.cli import new_channel_commands
from obify.app.cli.main import cli
from obify.app.niche_channel import (
    NicheDiscoveryOrchestrator,
    NicheRunOptions,
    NicheRunResult,
)
from obify.app.settings import Settings
from obify.domain.niche_discovery import (
    NicheAngle,
    NicheDiscoveryBrief,
    NicheDiscoveryReport,
)

from obify.intelligence.niche import write_niche_discovery_report


def test_new_channel_guides_selection_and_creates_complete_scaffold(
    tmp_path: Path,
    monkeypatch,
) -> None:
    _stub_discovery(monkeypatch, tmp_path)

    result = CliRunner().invoke(
        cli,
        [
            "--content-root",
            str(tmp_path),
            "new-channel",
            "personal finance",
            "--audience",
            "working adults",
        ],
        input="1\n\n\n\n\ny\n",
    )

    assert result.exit_code == 0, result.output
    assert "OK Developing distinct channel directions" in result.output
    assert "OK Checking YouTube query 2/2" in result.output
    assert result.output.count("OK Checking YouTube query") == 1
    assert "OK Loading details for 12 videos" in result.output
    assert "OK Loading 4 source channels" in result.output
    assert "OK YouTube scan complete: 2 searches, 12 videos, 4 channels" in result.output
    assert "READY Three channel directions prepared" in result.output
    assert "Which channel should you build?" in result.output
    assert "Money Recovery Lab [Recommended]" in result.output
    assert "Channel created: Money Recovery Lab" in result.output
    channel = tmp_path / "channels" / "money-recovery-lab"
    config = yaml.safe_load((channel / "channel.yaml").read_text(encoding="utf-8"))
    strategy = yaml.safe_load(
        (channel / "strategy" / "channel-strategy.yaml").read_text(encoding="utf-8")
    )
    profile = yaml.safe_load(
        (channel / "strategy" / "market-profile.yaml").read_text(encoding="utf-8")
    )
    origin = json.loads(
        (channel / "cache" / "intelligence" / "niche-origin.json").read_text(encoding="utf-8")
    )
    assert config["audience"] == "workers recovering from costly money mistakes"
    assert config["agents"]["roles"]["niche_strategist"] is True
    assert config["visual_identity"]["preset"] == "stick_figure_lecture"
    assert config["visual_identity"]["strength"] == "balanced"
    assert strategy["channel_promise"].startswith("Help workers recover")
    assert profile["niche"] == "financial recovery after common money mistakes"
    assert origin["angle_id"] == "money-recovery"
    assert "next: obify next-video money-recovery-lab" in result.output


def test_new_channel_cancellation_creates_no_channel(
    tmp_path: Path,
    monkeypatch,
) -> None:
    _stub_discovery(monkeypatch, tmp_path)

    result = CliRunner().invoke(
        cli,
        [
            "--content-root",
            str(tmp_path),
            "new-channel",
            "personal finance",
            "--audience",
            "working adults",
        ],
        input="\n",
    )

    assert result.exit_code == 0, result.output
    assert "No channel was created" in result.output
    assert not (tmp_path / "channels").exists()


def test_new_channel_json_is_prompt_free_and_can_create_by_angle_id(
    tmp_path: Path,
    monkeypatch,
) -> None:
    _stub_discovery(monkeypatch, tmp_path)

    result = CliRunner().invoke(
        cli,
        [
            "--content-root",
            str(tmp_path),
            "new-channel",
            "personal finance",
            "--audience",
            "working adults",
            "--json",
            "--choose",
            "hidden-costs",
            "--channel-id",
            "hidden-cost-desk",
        ],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["choices"] == ["money-recovery", "hidden-costs", "money-systems"]
    assert payload["selected_angle_id"] == "hidden-costs"
    assert payload["channel_path"].endswith("hidden-cost-desk")
    assert "Developing distinct channel directions" not in result.output
    channel_config = yaml.safe_load(
        (tmp_path / "channels" / "hidden-cost-desk" / "channel.yaml").read_text(encoding="utf-8")
    )
    assert channel_config["visual_identity"]["preset"] == "stick_figure_lecture"

def test_new_channel_refuses_existing_channel(
    tmp_path: Path,
    monkeypatch,
) -> None:
    _stub_discovery(monkeypatch, tmp_path)
    existing = tmp_path / "channels" / "existing-channel"
    existing.mkdir(parents=True)

    result = CliRunner().invoke(
        cli,
        [
            "--content-root",
            str(tmp_path),
            "new-channel",
            "personal finance",
            "--audience",
            "working adults",
            "--json",
            "--choose",
            "1",
            "--channel-id",
            "existing-channel",
        ],
    )

    assert result.exit_code == 1
    assert "Channel already exists" in result.output


def test_new_channel_json_requires_all_noninteractive_inputs(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        cli,
        ["--content-root", str(tmp_path), "new-channel", "--json"],
    )

    assert result.exit_code == 2
    assert "--json requires INTEREST and --audience" in result.output


def test_matching_fresh_channel_discovery_is_reused_without_agent_or_youtube(
    tmp_path: Path,
) -> None:
    report = _report()
    write_niche_discovery_report(tmp_path, report)
    progress = []

    result = NicheDiscoveryOrchestrator(
        Settings(content_root=tmp_path),
        agent=object(),
        progress=lambda stage, message: progress.append((stage, message)),
    ).run(
        report.brief,
        NicheRunOptions(candidate_count=3),
    )

    assert result.report == report
    assert result.report_reused is True
    assert result.scan_reused is True
    assert progress == [("choices", "Reusing saved channel directions")]


def test_new_channel_show_more_can_create_multiple_selected_scaffolds(
    tmp_path: Path,
    monkeypatch,
) -> None:
    base = _report()
    report = replace(
        base,
        angles=(
            *base.angles,
            _angle(
                "debt-decoder",
                "Debt Decoder",
                "understanding everyday debt products",
                "workers comparing borrowing choices",
                "Decode debt products before they become expensive mistakes.",
            ),
            _angle(
                "benefits-desk",
                "Benefits Desk",
                "workplace financial benefits",
                "employees overlooking valuable benefits",
                "Help workers understand and use overlooked workplace benefits.",
            ),
            _angle(
                "tax-basics",
                "Tax Basics Lab",
                "plain-language tax fundamentals",
                "first-time taxpayers",
                "Make common tax obligations understandable and actionable.",
            ),
        ),
    )
    _stub_discovery(monkeypatch, tmp_path, report=report)

    result = CliRunner().invoke(
        cli,
        [
            "--content-root",
            str(tmp_path),
            "new-channel",
            "personal finance",
            "--audience",
            "working adults",
        ],
        input="more\n1,4\n\n\n\n\ny\n\n\ny\n",
    )

    assert result.exit_code == 0, result.output
    assert "4. Debt Decoder" in result.output
    assert (tmp_path / "channels" / "money-recovery-lab").exists()
    assert (tmp_path / "channels" / "debt-decoder").exists()


def _stub_discovery(
    monkeypatch,
    tmp_path: Path,
    *,
    report: NicheDiscoveryReport | None = None,
) -> None:
    report = report or _report()
    monkeypatch.setattr(
        new_channel_commands,
        "_configured_niche_strategist",
        lambda _ctx, **_kwargs: object(),
    )

    class FakeOrchestrator:
        def __init__(self, *_args, progress=None, **_kwargs) -> None:
            self.progress = progress

        def run(self, _brief, _options):
            for stage, message in (
                ("ideas", "Developing distinct channel directions"),
                ("youtube", "Checking public YouTube evidence"),
                ("youtube", "Checking YouTube query 1/2"),
                ("youtube", "Checking YouTube query 2/2"),
                ("youtube-videos", "Loading details for 12 videos"),
                ("youtube-channels", "Loading 4 source channels"),
                ("youtube-summary", "YouTube scan complete: 2 searches, 12 videos, 4 channels"),
                ("review", "Comparing the strongest channel directions"),
                ("choices", "Preparing your channel choices"),
            ):
                if self.progress is not None:
                    self.progress(stage, message)
            return NicheRunResult(
                report=report,
                research_plan=SimpleNamespace(),
                report_path=tmp_path / "niche-discovery" / "current.json",
                scan_reused=False,
            )

    monkeypatch.setattr(
        new_channel_commands,
        "NicheDiscoveryOrchestrator",
        FakeOrchestrator,
    )


def _report() -> NicheDiscoveryReport:
    angles = (
        _angle(
            "money-recovery",
            "Money Recovery Lab",
            "financial recovery after common money mistakes",
            "workers recovering from costly money mistakes",
            "Help workers recover from expensive mistakes with practical, shame-free plans.",
        ),
        _angle(
            "hidden-costs",
            "The Hidden Cost Desk",
            "hidden costs in ordinary financial decisions",
            "working adults who feel their money disappears",
            "Expose the overlooked costs inside ordinary money decisions.",
        ),
        _angle(
            "money-systems",
            "Money Systems Studio",
            "simple financial systems for inconsistent earners",
            "freelancers and variable-income workers",
            "Build resilient money systems for income that changes every month.",
        ),
    )
    return NicheDiscoveryReport(
        run_id="niche-run-1234567890abcdef",
        status="recommended",
        brief=NicheDiscoveryBrief(
            interest="personal finance",
            audience="working adults",
        ),
        angles=angles,
        generated_at="2026-07-21T00:00:00Z",
        expires_at="2099-08-20T00:00:00Z",
        analysis_mode="catalog",
        recommendation_basis="Source-linked qualitative YouTube evidence.",
        recommended_angle_id="money-recovery",
        alternative_angle_ids=("hidden-costs", "money-systems"),
        rationale="The audience problem and repeatable promise are the clearest fit.",
    )


def _angle(
    angle_id: str,
    name: str,
    niche: str,
    audience: str,
    promise: str,
) -> NicheAngle:
    return NicheAngle(
        angle_id=angle_id,
        name=name,
        niche=niche,
        target_audience=audience,
        channel_promise=promise,
        differentiation="A precise viewer situation and repeatable practical lens.",
        seed_queries=(f"{niche} youtube",),
        content_pillars=("diagnosis", "practical plans", "prevention"),
        first_video_ideas=(
            f"A practical starting point for {name}",
            f"The first decision to fix in {name}",
            f"A seven-day reset for {name}",
            f"What most advice misses about {name}",
            f"A realistic case study for {name}",
        ),
        suggested_channel_names=(name,),
        production_fit="Strong fit for Obify's sourced explainer workflow.",
        risks=("The promise must remain specific.",),
        evidence_record_ids=("youtube-video-1", "youtube-video-2"),
        evidence_summary="Two independent sources support repeatable editorial territory.",
    )
