from __future__ import annotations

from pathlib import Path

from obify.agents import AgentInput, AgentRegistry, AgentResult
from obify.agents.compliance import _scene_writer_violations
from obify.domain import EpisodePlan, ScriptPlan, ScriptSegment
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages.plan.story.script_quality_stage import (
    ScriptQualityStage,
    _merge_narrative_review,
    _repair_segment_ids,
)
from obify.quality.script_quality import build_script_quality_report, script_narrative_policy


def _context(
    tmp_path: Path,
    *,
    policy: bool,
    enforcement: str = "rewrite_then_block",
    narrative_settings: dict[str, object] | None = None,
    progress: object | None = None,
) -> PipelineContext:
    settings = (
        {
            "quality": {
                "script_narrative": narrative_settings
                or {
                    "mode": "immersive_third_person",
                    "enforcement": enforcement,
                }
            }
        }
        if policy
        else {}
    )
    return PipelineContext(
        project_root=tmp_path / "episode",
        episode_id="episode",
        settings=settings,
        progress=progress,  # type: ignore[arg-type]
    )


def _state(text: str) -> PipelineState:
    return PipelineState(
        episode=EpisodePlan(episode_id="episode", title="A Buried Record", target_duration_sec=12),
        script=ScriptPlan(
            title="A Buried Record",
            segments=(
                ScriptSegment(
                    segment_id="seg-001",
                    scene_id="scene-001",
                    text=text,
                    metadata={"visual_anchor": "Hands close a metal archive container."},
                ),
            ),
            metadata={"source": "scene_writer_agent"},
        ),
    )


def test_immersive_policy_blocks_research_process_language(tmp_path: Path) -> None:
    report = build_script_quality_report(
        _context(tmp_path, policy=True),
        _state("The supplied research packet does not establish every hand that carried the container."),
    )

    finding = next(item for item in report["findings"] if item["code"] == "report_process_language")

    assert report["status"] == "blocked"
    assert finding["severity"] == "error"
    assert finding["segment_id"] == "seg-001"


def test_immersive_policy_blocks_production_facing_storytelling_language(tmp_path: Path) -> None:
    report = build_script_quality_report(
        _context(tmp_path, policy=True),
        _state("Historical storytelling can turn a burial into a scene the record does not preserve."),
    )

    finding = next(item for item in report["findings"] if item["code"] == "report_process_language")

    assert finding["severity"] == "error"
    assert "historical storytelling" in finding["message"].casefold()


def test_standard_policy_preserves_legacy_script_quality_behavior(tmp_path: Path) -> None:
    report = build_script_quality_report(
        _context(tmp_path, policy=False),
        _state("The supplied research packet does not establish every hand that carried the container."),
    )

    assert "report_process_language" not in {item["code"] for item in report["findings"]}


def test_explicit_narrative_controls_replace_mode_and_enforcement(tmp_path: Path) -> None:
    policy = script_narrative_policy(
        _context(
            tmp_path,
            policy=True,
            narrative_settings={
                "enabled": True,
                "rewrite_attempts": 2,
                "block_on_unresolved": False,
            },
        ).settings
    )

    assert policy.enabled is True
    assert policy.rewrite_attempts == 2
    assert policy.block_on_unresolved is False


def test_enabled_narrative_policy_defaults_to_three_rewrites(tmp_path: Path) -> None:
    policy = script_narrative_policy(
        _context(
            tmp_path,
            policy=True,
            narrative_settings={"enabled": True},
        ).settings
    )

    assert policy.rewrite_attempts == 3


def test_immersive_policy_repairs_once_and_persists_narrative_review(tmp_path: Path) -> None:
    class _Reviewer:
        name = "narrative-review"
        role = "quality_reviewer"

        def __init__(self) -> None:
            self.calls = 0

        def run(self, inputs: AgentInput) -> AgentResult:
            assert inputs.context["review_scope"] == "script_narrative"
            self.calls += 1
            status = "revise" if self.calls == 1 else "approved"
            return AgentResult(
                intent={
                    "status": status,
                    "reason": "Research-process wording interrupts the story."
                    if status == "revise"
                    else "Narration now stays inside the documented event.",
                    "findings": [
                        {
                            "severity": "warning",
                            "category": "editorial",
                            "message": "Research-process wording interrupts the story.",
                            "fix_hint": "Return to the container and the choice around it.",
                            "scene_id": "scene-001",
                        }
                    ]
                    if status == "revise"
                    else [],
                }
            )

    class _Writer:
        name = "story-rewriter"
        role = "scene_writer"

        def run(self, inputs: AgentInput) -> AgentResult:
            assert inputs.context["target_segment_ids"] == ("seg-001",)
            return AgentResult(
                intent={
                    "segments": [
                        {
                            "text": "At the cellar floor, hands lower the pages into a metal container. It closes on a record meant to outlast the people protecting it, while the world above grows more dangerous.",
                            "visual_anchor": "Hands lower papers into a metal archive container.",
                        }
                    ]
                }
            )

    reviewer = _Reviewer()
    result = ScriptQualityStage(
        agents=AgentRegistry(agents={"quality_reviewer": reviewer, "scene_writer": _Writer()})
    ).run(
        _context(tmp_path, policy=True),
        _state("The supplied research packet does not establish every hand that carried the container."),
    )

    assert reviewer.calls == 2
    assert result.artifacts["script_quality"]["rewrite"]["accepted"] is True
    assert result.artifacts["script_quality"]["narrative_review"]["status"] == "approved"
    assert result.artifacts["script_narrative_review"]["final"]["status"] == "approved"
    assert (tmp_path / "episode" / "cache" / "plans" / "script-narrative-review.json").exists()


def test_immersive_policy_blocks_when_reviewer_is_unavailable(tmp_path: Path) -> None:
    result = ScriptQualityStage().run(
        _context(tmp_path, policy=True),
        _state("The container closes over records carried through a threatened city."),
    )

    assert result.artifacts["script_quality"]["status"] == "blocked"
    assert result.artifacts["script_quality"]["narrative_review"]["reason"] == (
        "quality_reviewer_not_configured"
    )


def test_immersive_policy_blocks_after_one_unapproved_rewrite(tmp_path: Path) -> None:
    class _Reviewer:
        name = "narrative-review"
        role = "quality_reviewer"

        def run(self, inputs: AgentInput) -> AgentResult:
            del inputs
            return AgentResult(
                intent={
                    "status": "revise",
                    "reason": "The narration still explains the event from outside it.",
                    "findings": [],
                }
            )

    class _Writer:
        name = "story-rewriter"
        role = "scene_writer"

        def run(self, inputs: AgentInput) -> AgentResult:
            del inputs
            return AgentResult(
                intent={
                    "segments": [
                        {
                            "text": "The metal container closes while the people protecting it wait for danger to pass.",
                            "visual_anchor": "Hands close a metal archive container.",
                        }
                    ]
                }
            )

    result = ScriptQualityStage(
        agents=AgentRegistry(agents={"quality_reviewer": _Reviewer(), "scene_writer": _Writer()})
    ).run(
        _context(tmp_path, policy=True),
        _state("The supplied research packet does not establish every hand that carried the container."),
    )

    codes = {item["code"] for item in result.artifacts["script_quality"]["findings"]}

    assert result.artifacts["script_quality"]["status"] == "blocked"
    assert "narrative_rewrite_failed" in codes


def test_immersive_policy_blocks_when_narrative_reviewer_fails(tmp_path: Path) -> None:
    class _BrokenReviewer:
        name = "broken-narrative-review"
        role = "quality_reviewer"

        def run(self, inputs: AgentInput) -> AgentResult:
            del inputs
            raise ValueError("review transport failed")

    result = ScriptQualityStage(
        agents=AgentRegistry(agents={"quality_reviewer": _BrokenReviewer()})
    ).run(
        _context(tmp_path, policy=True),
        _state("The container closes over records carried through a threatened city."),
    )

    assert result.artifacts["script_quality"]["status"] == "blocked"
    assert result.artifacts["script_quality"]["narrative_review"]["reason"] == (
        "quality_reviewer_failure"
    )


def test_immersive_policy_repairs_twice_then_releases_narrative_advisory(tmp_path: Path) -> None:
    class _Progress:
        def __init__(self) -> None:
            self.events = []

        def emit(self, event: object) -> None:
            self.events.append(event)

    class _Reviewer:
        name = "narrative-review"
        role = "quality_reviewer"

        def __init__(self) -> None:
            self.calls = 0

        def run(self, inputs: AgentInput) -> AgentResult:
            del inputs
            self.calls += 1
            return AgentResult(
                intent={
                    "status": "revise",
                    "reason": "The ending can still become more immediate.",
                    "findings": [
                        {
                            "scene_id": "scene-001",
                            "message": "Keep the ending closer to the container.",
                        }
                    ],
                }
            )

    class _Writer:
        name = "story-rewriter"
        role = "scene_writer"

        def __init__(self) -> None:
            self.calls = 0

        def run(self, inputs: AgentInput) -> AgentResult:
            assert inputs.context["target_segment_ids"] == ("seg-001",)
            self.calls += 1
            return AgentResult(
                intent={
                    "segments": [
                        {
                            "text": (
                                "At the cellar floor, hands lower pages into a metal container. "
                                "It closes on a record meant to outlast the danger gathering above."
                            ),
                            "visual_anchor": "Hands lower papers into a metal archive container.",
                        }
                    ]
                }
            )

    reviewer = _Reviewer()
    writer = _Writer()
    progress = _Progress()
    result = ScriptQualityStage(
        agents=AgentRegistry(agents={"quality_reviewer": reviewer, "scene_writer": writer})
    ).run(
        _context(
            tmp_path,
            policy=True,
            narrative_settings={
                "enabled": True,
                "rewrite_attempts": 2,
                "block_on_unresolved": False,
            },
            progress=progress,
        ),
        _state("The supplied research packet does not establish every hand that carried the container."),
    )

    report = result.artifacts["script_quality"]

    assert reviewer.calls == 3
    assert writer.calls == 2
    assert report["status"] == "approved"
    assert report["narrative_advisory"]["status"] == "warn"
    assert len(report["rewrite"]["attempts"]) == 2
    messages = [event.message for event in progress.events]
    assert any(message.startswith("Narrative issue 1/1") for message in messages)
    assert any(message.startswith("Narrative repair 2/2") for message in messages)


def test_narrative_policy_changes_script_quality_cache_fingerprint(tmp_path: Path) -> None:
    state = _state("A container closes over records carried through a threatened city.")
    stage = ScriptQualityStage()

    standard = stage.cache_fingerprint(_context(tmp_path, policy=False), state)
    immersive = stage.cache_fingerprint(_context(tmp_path, policy=True), state)

    assert standard != immersive


def test_narrative_review_artifact_id_targets_its_script_segment() -> None:
    script = ScriptPlan(
        title="A Buried Record",
        segments=(
            ScriptSegment(segment_id="seg-001", scene_id="scene-001", text="Opening."),
            ScriptSegment(segment_id="seg-004", scene_id="scene-004", text="Burial."),
        ),
    )
    report = _merge_narrative_review(
        {"findings": [], "status": "approved"},
        {
            "status": "revise",
            "findings": (
                {
                    "artifact_id": "seg-004",
                    "scene_id": "scene-004",
                    "message": "Remove process language.",
                },
            ),
        },
        script=script,
    )

    assert _repair_segment_ids(report, script) == ("seg-004",)


def test_targeted_later_segment_repair_does_not_require_opening_hook() -> None:
    violations = _scene_writer_violations(
        AgentInput(
            role="scene_writer",
            task="Repair the nominated script segment.",
            context={
                "retention": {"opening_hook": "A metal container disappears below a cellar floor."},
                "script_repair_scope": "targeted_segments",
                "first_segment_id": "seg-001",
                "target_segment_ids": ("seg-004",),
            },
        ),
        {"segments": [{"text": "The container stays underground while the danger closes in."}]},
    )

    assert not any(item.requirement_id == "ROLE-001" and item.severity == "error" for item in violations)
